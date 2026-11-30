import {createReadStream, existsSync} from 'node:fs';
import {readFile, stat, statfs} from 'node:fs/promises';
import {createServer} from 'node:http';
import {spawn} from 'node:child_process';
import os from 'node:os';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {createChat, readHistory} from './chat.mjs';
import {
  MAX_TEXT_BYTES,
  contentType,
  isSessionId,
  isTextFile,
  listFiles,
  listProjects,
  projectRoot,
  projectStats,
  resolveInside,
} from './server-lib.mjs';

const webRoot = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(process.env.AIMAX_WORKSPACE_ROOT || path.resolve(webRoot, '..'));
const host = process.env.AIMAX_WEB_HOST || '127.0.0.1';
const port = Number(process.env.AIMAX_WEB_PORT || 4173);
const appRoot = path.dirname(process.env.AIMAX_AGENT_ENTRY || path.join(webRoot, '..', 'main_agent.py'));
const jobEntry = process.env.AIMAX_WEBJOB_ENTRY || path.join(appRoot, 'main_webjob.py');
const agentEntry = process.env.AIMAX_AGENT_ENTRY || path.join(appRoot, 'main_agent.py');

const MAX_LOG_LINES = 5000;
const PHASES = ['故事创作', '角色设计', '分镜规划', '视频生成', '语音合成'];
const BRAINS = {claude: 'Claude Code', cursor: 'Cursor', codex: 'Codex', hermes: 'Hermes', openclaw: 'OpenClaw'};
// Who writes the story and storyboard: a local agent CLI chosen at launch, or whatever agent.local.yaml says.
const brain = BRAINS[String(process.env.AIMAX_LLM_CLI || '').toLowerCase()] || process.env.AIMAX_LLM_CLI || '按配置文件';

/** The one job this server runs at a time, and what the page needs to know about it. */
const job = {
  process: null,
  running: false,
  status: 'idle', // idle | running | succeeded | failed | stopped
  sessionId: '',
  phase: 0,
  stage: '',
  error: '',
  startedAt: 0,
  finishedAt: 0,
  logs: [], // {id, level, text, time}
  nextLogId: 1,
};
const logSubscribers = new Set();
const chat = createChat({repoRoot, agentEntry, pythonCommand, killTree});
let lastCpuSample = cpuTimes();

const server = createServer(async (request, response) => {
  const url = new URL(request.url || '/', `http://${request.headers.host || `${host}:${port}`}`);
  const route = `${request.method} ${url.pathname}`;
  try {
    if (route === 'POST /api/generate') return await startJob(request, response);
    if (route === 'POST /api/stop') return stopJob(response);
    if (route === 'GET /api/logs') return openLogStream(request, response);
    if (route === 'GET /api/task_status') return sendJson(response, 200, taskStatus());
    if (route === 'GET /api/projects') return sendJson(response, 200, {projects: await listProjects(repoRoot)});
    if (route === 'GET /api/files') {
      const files = await listFiles(projectRoot(repoRoot, url.searchParams.get('project')));
      return sendJson(response, 200, {files, stats: projectStats(files)});
    }
    if (route === 'GET /api/text') return await sendText(response, url);
    if (route === 'GET /api/file') return await streamFile(request, response, url);
    if (route === 'GET /api/system') return sendJson(response, 200, await systemInfo());
    if (route === 'GET /api/chat/events') return chat.openEvents(request, response);
    if (route === 'GET /api/chat/status') return sendJson(response, 200, chat.status());
    if (route === 'GET /api/chat/history') {
      return sendJson(response, 200, {messages: await readHistory(repoRoot, url.searchParams.get('project'))});
    }
    if (route === 'POST /api/chat/start') {
      const body = await readJsonBody(request);
      const projectName = String(body.project_name || '').trim();
      if (projectName.length > 64) return sendJson(response, 400, {error: '项目名称不能超过 64 个字符'});
      chat.start({project: String(body.project || '').trim(), projectName});
      return sendJson(response, 200, chat.status());
    }
    if (route === 'POST /api/chat/message') {
      const text = String((await readJsonBody(request)).text || '').trim();
      if (!text) return sendJson(response, 400, {error: '消息不能为空'});
      if (!chat.status().running) return sendJson(response, 409, {error: '智能体没有运行'});
      chat.send(text);
      return sendJson(response, 202, {ok: true});
    }
    if (route === 'POST /api/chat/stop') {
      chat.stop();
      return sendJson(response, 200, chat.status());
    }
    if (request.method === 'GET') return await serveStatic(response, url.pathname);
    return sendJson(response, 405, {error: 'Method not allowed'});
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    const status = /Invalid project id|escapes its root/.test(message) ? 400 : 500;
    if (!response.headersSent) sendJson(response, status, {error: message});
    else response.end();
  }
});

server.listen(port, host, () => {
  console.log(`AiMax Web: http://${host}:${port}`);
});

process.on('SIGINT', shutdown);
process.on('SIGTERM', shutdown);

// -- job control -----------------------------------------------------------

async function startJob(request, response) {
  if (job.running) return sendJson(response, 409, {error: '已有任务正在运行'});
  const body = await readJsonBody(request);
  const idea = String(body.idea || '').trim();
  if (!idea) return sendJson(response, 400, {error: '请输入创意描述'});
  const project = String(body.project || '').trim();
  if (project && !isSessionId(project)) return sendJson(response, 400, {error: '项目标识无效'});
  const projectName = String(body.project_name || '').trim();
  if (projectName.length > 64) return sendJson(response, 400, {error: '项目名称不能超过 64 个字符'});

  Object.assign(job, {
    running: true,
    status: 'running',
    sessionId: project,
    phase: 0,
    stage: '',
    error: '',
    startedAt: Date.now(),
    finishedAt: 0,
    logs: [],
  });
  addLog('info', project ? `继续项目 ${project}` : '开始新项目');

  const {command, args} = pythonCommand();
  const child = spawn(command, [...args, jobEntry], {
    cwd: repoRoot,
    env: {...process.env, PYTHONUTF8: '1', PYTHONUNBUFFERED: '1'},
    stdio: ['pipe', 'pipe', 'pipe'],
    windowsHide: true,
  });
  job.process = child;

  // The page needs the project id, which a new project only gets from the job itself.
  let announce;
  const announced = new Promise((resolve) => {
    announce = resolve;
  });

  child.stdin.on('error', () => {});
  child.stdin.end(
    JSON.stringify({
      idea,
      user_requirement: String(body.user_requirement || ''),
      style: String(body.style || ''),
      session_id: project,
      project_name: projectName,
      duration_seconds: Number(body.duration_seconds) || 0,
      enhance_images: body.enhance_images === true,
      voice: body.voice === true,
    }),
  );

  forEachLine(child.stdout, (line) => {
    let event;
    try {
      event = JSON.parse(line);
    } catch {
      return addLog('info', line);
    }
    if (event.type === 'session') {
      job.sessionId = String(event.session_id || '');
      announce();
    } else if (event.type === 'progress') {
      job.phase = Number(event.phase) || 0;
      job.stage = String(event.stage || '');
      addLog(/fail/i.test(job.stage) ? 'warning' : 'info', `[${PHASES[job.phase]}] ${event.message || job.stage}`);
    } else if (event.type === 'done') {
      if (event.session_id) job.sessionId = String(event.session_id);
      job.status = event.ok ? 'succeeded' : 'failed';
      job.error = event.ok ? '' : String(event.error || '未知错误');
    }
  });
  let stderrTail = '';
  forEachLine(child.stderr, (line) => {
    stderrTail = `${stderrTail}\n${line}`.slice(-2000);
  });
  child.on('error', (error) => {
    job.status = 'failed';
    job.error = `无法启动 Python：${error.message}`;
    finishJob();
    announce();
  });
  child.on('close', (code) => {
    if (job.status === 'running') {
      job.status = 'failed';
      job.error = stderrTail.trim() || `任务进程异常退出（代码 ${code}）`;
    }
    finishJob();
    announce();
  });

  await Promise.race([announced, new Promise((resolve) => setTimeout(resolve, 60_000))]);
  if (job.status === 'failed') return sendJson(response, 500, {error: job.error});
  return sendJson(response, 200, {project: job.sessionId});
}

function finishJob() {
  if (!job.running) return;
  job.running = false;
  job.process = null;
  job.finishedAt = Date.now();
  if (job.status === 'succeeded') addLog('success', '视频生成完成');
  else if (job.status === 'stopped') addLog('warning', '任务已停止，已生成的产物会保留，可以继续生成');
  else addLog('error', `生成失败：${job.error}`);
}

function stopJob(response) {
  if (!job.running || !job.process) return sendJson(response, 409, {error: '没有正在运行的任务'});
  job.status = 'stopped';
  killTree(job.process);
  return sendJson(response, 200, {ok: true});
}

function killTree(child) {
  if (process.platform === 'win32' && child.pid) {
    spawn('taskkill', ['/PID', String(child.pid), '/T', '/F'], {stdio: 'ignore', windowsHide: true});
  } else {
    child.kill('SIGTERM');
  }
}

function taskStatus() {
  const end = job.running ? Date.now() : job.finishedAt;
  return {
    running: job.running,
    status: job.status,
    project: job.sessionId,
    phase: job.phase,
    stage: job.stage,
    error: job.error,
    elapsed_seconds: job.startedAt ? Math.round((end - job.startedAt) / 1000) : 0,
  };
}

function addLog(level, text) {
  const entry = {id: job.nextLogId++, level, text, time: new Date().toISOString()};
  job.logs.push(entry);
  if (job.logs.length > MAX_LOG_LINES) job.logs.shift();
  for (const subscriber of logSubscribers) writeLog(subscriber, entry);
}

function writeLog(response, entry) {
  response.write(`id: ${entry.id}\ndata: ${JSON.stringify(entry)}\n\n`);
}

function openLogStream(request, response) {
  response.writeHead(200, {
    'Content-Type': 'text/event-stream; charset=utf-8',
    'Cache-Control': 'no-cache, no-transform',
    Connection: 'keep-alive',
    'X-Accel-Buffering': 'no',
  });
  // A reconnecting browser says what it already has; a fresh one gets the whole job.
  const after = Number(request.headers['last-event-id'] || 0);
  for (const entry of job.logs) if (entry.id > after) writeLog(response, entry);
  logSubscribers.add(response);
  const heartbeat = setInterval(() => response.write(': keep-alive\n\n'), 15_000);
  request.on('close', () => {
    clearInterval(heartbeat);
    logSubscribers.delete(response);
  });
}

function pythonCommand() {
  const configured = process.env.AIMAX_PYTHON_CMD;
  if (configured) return {command: configured, args: []};
  for (const candidate of ['.venv/Scripts/python.exe', '.venv/bin/python3']) {
    const venvPython = path.join(appRoot, candidate);
    if (existsSync(venvPython)) return {command: venvPython, args: []};
  }
  return {command: process.env.AIMAX_UV_CMD || 'uv', args: ['run', 'python']};
}

function forEachLine(stream, onLine) {
  let buffer = '';
  stream.setEncoding('utf8');
  stream.on('data', (chunk) => {
    buffer += chunk;
    const lines = buffer.split(/\r?\n/);
    buffer = lines.pop() ?? '';
    for (const line of lines) if (line.trim()) onLine(line);
  });
  stream.on('end', () => {
    if (buffer.trim()) onLine(buffer);
  });
}

// -- files -------------------------------------------------------------------

function projectFile(url) {
  const root = projectRoot(repoRoot, url.searchParams.get('project'));
  return resolveInside(root, url.searchParams.get('path'));
}

async function sendText(response, url) {
  const filePath = projectFile(url);
  if (!isTextFile(filePath)) return sendJson(response, 415, {error: '不支持预览这种文件'});
  let info;
  try {
    info = await stat(filePath);
  } catch {
    return sendJson(response, 404, {error: '文件不存在'});
  }
  if (info.size > MAX_TEXT_BYTES) return sendJson(response, 413, {error: '文件太大，请下载后查看'});
  return sendJson(response, 200, {content: await readFile(filePath, 'utf8'), size: info.size});
}

async function streamFile(request, response, url) {
  const filePath = projectFile(url);
  let info;
  try {
    info = await stat(filePath);
  } catch {
    return sendJson(response, 404, {error: '文件不存在'});
  }
  if (!info.isFile()) return sendJson(response, 404, {error: '文件不存在'});
  const headers = {
    'Content-Type': contentType(filePath),
    'Accept-Ranges': 'bytes',
    'Cache-Control': 'no-cache',
    'X-Content-Type-Options': 'nosniff',
  };
  if (url.searchParams.get('download') === '1') {
    headers['Content-Disposition'] = `attachment; filename*=UTF-8''${encodeURIComponent(path.basename(filePath))}`;
  }
  // Video seeking needs byte ranges.
  const range = /^bytes=(\d*)-(\d*)$/.exec(request.headers.range || '');
  if (range && (range[1] || range[2])) {
    const start = range[1] ? Number(range[1]) : Math.max(0, info.size - Number(range[2]));
    const end = range[1] && range[2] ? Math.min(Number(range[2]), info.size - 1) : info.size - 1;
    if (start > end || start >= info.size) {
      response.writeHead(416, {'Content-Range': `bytes */${info.size}`});
      return response.end();
    }
    response.writeHead(206, {...headers, 'Content-Range': `bytes ${start}-${end}/${info.size}`, 'Content-Length': end - start + 1});
    return createReadStream(filePath, {start, end}).pipe(response);
  }
  response.writeHead(200, {...headers, 'Content-Length': info.size});
  return createReadStream(filePath).pipe(response);
}

async function serveStatic(response, pathname) {
  const relative = pathname === '/' ? 'index.html' : decodeURIComponent(pathname).replace(/^\/+/, '');
  let filePath;
  try {
    filePath = relative === 'index.html' ? path.join(webRoot, 'index.html') : resolveInside(path.join(webRoot, 'static'), relative.replace(/^static\//, ''));
  } catch {
    return sendJson(response, 404, {error: 'Not found'});
  }
  if (relative !== 'index.html' && !relative.startsWith('static/')) return sendJson(response, 404, {error: 'Not found'});
  let body;
  try {
    body = await readFile(filePath);
  } catch {
    return sendJson(response, 404, {error: 'Not found'});
  }
  response.writeHead(200, {'Content-Type': contentType(filePath), 'Cache-Control': 'no-cache'});
  response.end(body);
}

// -- system ------------------------------------------------------------------

function cpuTimes() {
  let idle = 0;
  let total = 0;
  for (const cpu of os.cpus()) {
    idle += cpu.times.idle;
    total += Object.values(cpu.times).reduce((sum, value) => sum + value, 0);
  }
  return {idle, total};
}

async function systemInfo() {
  const sample = cpuTimes();
  const total = sample.total - lastCpuSample.total;
  const cpu = total > 0 ? Math.round(100 * (1 - (sample.idle - lastCpuSample.idle) / total)) : null;
  if (total > 0) lastCpuSample = sample;
  let disk = null;
  try {
    const info = await statfs(repoRoot);
    disk = Math.round(100 * (1 - info.bavail / info.blocks));
  } catch {
    // statfs is unavailable on some platforms; the page shows a dash.
  }
  return {cpu, memory: Math.round(100 * (1 - os.freemem() / os.totalmem())), disk, brain};
}

// -- helpers -------------------------------------------------------------------

async function readJsonBody(request) {
  const chunks = [];
  let size = 0;
  for await (const chunk of request) {
    size += chunk.length;
    if (size > 1024 * 1024) throw new Error('Request body is too large');
    chunks.push(chunk);
  }
  if (!chunks.length) return {};
  const parsed = JSON.parse(Buffer.concat(chunks).toString('utf8'));
  return parsed && typeof parsed === 'object' ? parsed : {};
}

function sendJson(response, status, payload) {
  response.writeHead(status, {'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store'});
  response.end(JSON.stringify(payload));
}

function shutdown() {
  if (job.process) killTree(job.process);
  chat.close();
  for (const subscriber of logSubscribers) subscriber.end();
  server.close(() => process.exit(0));
  setTimeout(() => process.exit(0), 1500).unref();
}
