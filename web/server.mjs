import {createReadStream, existsSync} from 'node:fs';
import {readFile, stat} from 'node:fs/promises';
import {createServer} from 'node:http';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {createAgentPool} from './agents.mjs';
import {readAgentConfig, saveAgentConfig} from './config-store.mjs';
import {
  EXPORT_SCOPES,
  artifactContentType,
  deleteSession,
  listExportFiles,
  listSessionArtifacts,
  readGenerationSettings,
  readSessionHistory,
  readSessionState,
  resolveArtifactPath,
  saveGenerationSettings,
  storeWorkspaceUpload,
} from './server-lib.mjs';
import {writeZip} from './zip.mjs';

const webRoot = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(process.env.AIMAX_WORKSPACE_ROOT || path.resolve(webRoot, '..'));
const isDev = process.argv.includes('--dev');
const host = process.env.AIMAX_WEB_HOST || '127.0.0.1';
const port = Number(process.env.AIMAX_WEB_PORT || 4173);
const configuredUploadLimit = Number(process.env.AIMAX_WEB_UPLOAD_MAX_BYTES || 100 * 1024 * 1024);
const uploadMaxBytes = Number.isFinite(configuredUploadLimit) && configuredUploadLimit > 0
  ? configuredUploadLimit
  : 100 * 1024 * 1024;
// How many project tasks may run at once; the rest queue. They share one GPU and one text model.
const configuredMaxRunning = Number(process.env.AIMAX_WEB_MAX_RUNNING || 2);
const maxRunningTasks = Number.isInteger(configuredMaxRunning) && configuredMaxRunning > 0 ? configuredMaxRunning : 2;
const subscribers = new Set();
const agents = createAgentPool({
  repoRoot,
  agentCommand,
  agentEntry: process.env.AIMAX_AGENT_ENTRY || 'main_agent.py',
  send,
  maxRunning: maxRunningTasks,
  // AIMAX_WEB_QUIET=1 keeps the agents' progress out of this console; it is still in .aimax/logs.
  log: process.env.AIMAX_WEB_QUIET === '1' ? () => {} : (line) => console.log(`${new Date().toLocaleTimeString('en-GB')} ${line}`),
  onSessionsChanged: async () => send({type: 'sessions_changed', ...(await readSessionState(repoRoot))}),
});

let vite = null;

const server = createServer(async (request, response) => {
  const url = new URL(request.url || '/', `http://${request.headers.host || `${host}:${port}`}`);
  try {
    if (url.pathname === '/api/events' && request.method === 'GET') {
      return openEventStream(request, response);
    }
    if (url.pathname === '/api/sessions' && request.method === 'GET') {
      return sendJson(response, 200, await readSessionState(repoRoot));
    }
    if (url.pathname === '/api/config' && request.method === 'GET') {
      return sendJson(response, 200, await readAgentConfig(repoRoot));
    }
    if (url.pathname === '/api/config' && request.method === 'PUT') {
      const config = await saveAgentConfig(repoRoot, await readJsonBody(request));
      agents.stopAll('Configuration updated');
      return sendJson(response, 200, config);
    }
    if (url.pathname === '/api/sessions' && request.method === 'DELETE') {
      const sessionId = url.searchParams.get('session') || '';
      const current = await readSessionState(repoRoot);
      if (!current.sessions.some((session) => session.sessionId === sessionId)) {
        return sendJson(response, 404, {error: 'Project not found'});
      }
      agents.stop(sessionId, 'Project deleted');
      const state = await deleteSession(repoRoot, sessionId);
      send({type: 'sessions_changed', ...state});
      return sendJson(response, 200, state);
    }
    if (url.pathname === '/api/generation-settings' && (request.method === 'GET' || request.method === 'PUT')) {
      const sessionId = url.searchParams.get('session') || '';
      const current = await readSessionState(repoRoot);
      if (!current.sessions.some((session) => session.sessionId === sessionId)) {
        return sendJson(response, 404, {error: 'Project not found'});
      }
      const settings = request.method === 'PUT'
        ? await saveGenerationSettings(repoRoot, sessionId, await readJsonBody(request))
        : await readGenerationSettings(repoRoot, sessionId);
      return sendJson(response, 200, {settings});
    }
    if (url.pathname === '/api/history' && request.method === 'GET') {
      return sendJson(response, 200, {messages: await readSessionHistory(repoRoot, url.searchParams.get('session') || '')});
    }
    if (url.pathname === '/api/artifacts' && request.method === 'GET') {
      return sendJson(response, 200, {artifacts: await listSessionArtifacts(repoRoot, url.searchParams.get('session') || '')});
    }
    if (url.pathname === '/api/artifact' && request.method === 'GET') {
      return streamArtifact(request, response, url.searchParams.get('session') || '', url.searchParams.get('path') || '', url.searchParams.has('download'));
    }
    if (url.pathname === '/api/export' && request.method === 'GET') {
      return exportProject(response, url.searchParams.get('session') || '', url.searchParams.get('scope') || 'all');
    }
    if (url.pathname === '/api/uploads' && request.method === 'POST') {
      const sessionId = url.searchParams.get('session') || '';
      const fileName = url.searchParams.get('name') || '';
      const current = await readSessionState(repoRoot);
      if (!current.sessions.some((session) => session.sessionId === sessionId)) {
        return sendJson(response, 404, {error: 'Project not found'});
      }
      const declaredSize = Number(request.headers['content-length'] || 0);
      if (declaredSize > uploadMaxBytes) {
        return sendJson(response, 413, {error: `File exceeds the ${formatByteLimit(uploadMaxBytes)} upload limit`});
      }
      const data = await readBinaryBody(request, uploadMaxBytes);
      const file = await storeWorkspaceUpload(repoRoot, sessionId, fileName, data);
      return sendJson(response, 201, {file});
    }
    if (url.pathname === '/api/agent/start' && request.method === 'POST') {
      const body = await readJsonBody(request);
      const sessionId = typeof body.sessionId === 'string' ? body.sessionId : '';
      const projectName = typeof body.projectName === 'string' ? body.projectName.trim() : '';
      if (projectName.length > 64) {
        return sendJson(response, 400, {error: 'Project name must be 64 characters or fewer'});
      }
      const started = await agents.start({newSession: body.newSession === true, sessionId, projectName});
      return sendJson(response, 200, {ok: true, sessionId: started});
    }
    if (url.pathname === '/api/messages' && request.method === 'POST') {
      const body = await readJsonBody(request);
      const text = String(body.text || '').trim();
      if (!text) return sendJson(response, 400, {error: 'Message text is required'});
      const state = agents.sendMessage(String(body.sessionId || ''), text);
      if (!state) return sendJson(response, 409, {error: 'Agent is not running or is still busy'});
      return sendJson(response, 202, {ok: true, state});
    }
    if (url.pathname === '/api/agent/turn' && request.method === 'GET') {
      return sendJson(response, 200, agents.turnSnapshot(url.searchParams.get('session') || ''));
    }
    if (url.pathname === '/api/agent/status' && request.method === 'GET') {
      return sendJson(response, 200, {agents: agents.status(), tasks: agents.tasks(), maxRunning: maxRunningTasks});
    }
    if (url.pathname === '/api/agent/stop' && request.method === 'POST') {
      const body = await readJsonBody(request);
      agents.stop(String(body.sessionId || ''));
      return sendJson(response, 200, {ok: true});
    }
    if (url.pathname === '/api/health' && request.method === 'GET') {
      return sendJson(response, 200, {ok: true, agents: agents.status(), planner: process.env.AIMAX_LLM_CLI || ''});
    }
    if (url.pathname === '/assets/aimax.png' && request.method === 'GET') {
      response.writeHead(200, {'Content-Type': 'image/png', 'Cache-Control': 'public, max-age=3600'});
      createReadStream(process.env.AIMAX_LOGO_PATH || path.join(repoRoot, 'assets', 'aimax.png')).pipe(response);
      return;
    }
    if (vite) {
      vite.middlewares(request, response, () => sendJson(response, 404, {error: 'Not found'}));
      return;
    }
    return serveProductionApp(response, url.pathname);
  } catch (error) {
    const status = Number(error?.statusCode) || 500;
    sendJson(response, status, {error: error instanceof Error ? error.message : String(error)});
  }
});

if (isDev) {
  vite = await (await import('vite')).createServer({
    root: webRoot,
    server: {middlewareMode: true, hmr: {server}},
    appType: 'spa',
  });
}

server.listen(port, host, () => {
  console.log(`AiMax Web: http://${host}:${port}`);
});

process.on('SIGINT', shutdown);
process.on('SIGTERM', shutdown);

function openEventStream(request, response) {
  response.writeHead(200, {
    'Content-Type': 'text/event-stream',
    'Cache-Control': 'no-cache, no-transform',
    Connection: 'keep-alive',
    'X-Accel-Buffering': 'no',
  });
  response.write(': connected\n\n');
  subscribers.add(response);
  const heartbeat = setInterval(() => response.write(': keepalive\n\n'), 15_000);
  request.on('close', () => {
    clearInterval(heartbeat);
    subscribers.delete(response);
  });
}

function send(event) {
  const payload = `data: ${JSON.stringify(event)}\n\n`;
  for (const subscriber of subscribers) subscriber.write(payload);
}

function agentCommand() {
  if (process.env.AIMAX_AGENT_COMMAND) {
    return {command: process.env.AIMAX_AGENT_COMMAND, args: splitArgs(process.env.AIMAX_AGENT_ARGS || '')};
  }
  const configuredPython = process.env.AIMAX_PYTHON_CMD;
  if (configuredPython) return {command: configuredPython, args: []};
  const bundledUv = process.env.AIMAX_UV_CMD || path.join(process.env.HOME || '', '.local', 'bin', 'uv');
  if (bundledUv && existsSync(bundledUv)) return {command: bundledUv, args: ['run', 'python']};
  for (const candidate of ['.venv/Scripts/python.exe', '.venv/bin/python3']) {
    const venvPython = path.join(repoRoot, candidate);
    if (existsSync(venvPython)) return {command: venvPython, args: []};
  }
  return {command: 'uv', args: ['run', 'python']};
}

function splitArgs(value) {
  return value.split(/\s+/).map((part) => part.trim()).filter(Boolean);
}

async function readJsonBody(request) {
  const chunks = [];
  for await (const chunk of request) chunks.push(chunk);
  if (!chunks.length) return {};
  const text = Buffer.concat(chunks).toString('utf8');
  if (text.length > 1_000_000) throw new Error('Request body is too large');
  return JSON.parse(text);
}

async function readBinaryBody(request, maxBytes) {
  const chunks = [];
  let size = 0;
  for await (const chunk of request) {
    size += chunk.length;
    if (size > maxBytes) {
      const error = new Error(`File exceeds the ${formatByteLimit(maxBytes)} upload limit`);
      error.statusCode = 413;
      throw error;
    }
    chunks.push(chunk);
  }
  return Buffer.concat(chunks, size);
}

function formatByteLimit(bytes) {
  return `${Math.max(1, Math.round(bytes / (1024 * 1024)))} MB`;
}

function sendJson(response, status, payload) {
  if (response.writableEnded) return;
  response.writeHead(status, {'Content-Type': 'application/json; charset=utf-8'});
  response.end(JSON.stringify(payload));
}

async function streamArtifact(request, response, sessionId, relativePath, download) {
  const filePath = resolveArtifactPath(repoRoot, sessionId, relativePath);
  if (!existsSync(filePath)) return sendJson(response, 404, {error: 'Artifact not found'});
  const {size} = await stat(filePath);
  const headers = {
    'Content-Type': artifactContentType(filePath),
    'Cache-Control': 'private, max-age=60',
    'Accept-Ranges': 'bytes',
  };
  if (download) headers['Content-Disposition'] = attachment(path.basename(filePath));
  // Byte ranges let the browser seek inside a video instead of downloading it from the start.
  const range = /^bytes=(\d*)-(\d*)$/.exec(request.headers.range || '');
  if (range && (range[1] || range[2]) && size > 0) {
    const start = range[1] ? Number(range[1]) : Math.max(0, size - Number(range[2]));
    const end = range[1] && range[2] ? Math.min(Number(range[2]), size - 1) : size - 1;
    if (start > end || start >= size) {
      response.writeHead(416, {'Content-Range': `bytes */${size}`});
      return response.end();
    }
    response.writeHead(206, {...headers, 'Content-Range': `bytes ${start}-${end}/${size}`, 'Content-Length': end - start + 1});
    return createReadStream(filePath, {start, end}).pipe(response);
  }
  response.writeHead(200, {...headers, 'Content-Length': size});
  createReadStream(filePath).pipe(response);
}

function attachment(name, asciiName = '') {
  // Old clients read the plain filename, which must be ASCII; current ones read the UTF-8 one.
  const safe = (text) => text.replace(/[^ -~]|["\\]/g, '_');
  const ascii = /^[ -~]+$/.test(name) ? safe(name) : asciiName || safe(name);
  return `attachment; filename="${ascii}"; filename*=UTF-8''${encodeURIComponent(name)}`;
}

/** Download a project's files as one ZIP archive: everything, only the visuals, or only the text plans. */
async function exportProject(response, sessionId, scope) {
  if (!EXPORT_SCOPES.includes(scope)) return sendJson(response, 400, {error: `scope must be one of ${EXPORT_SCOPES.join(', ')}`});
  const files = await listExportFiles(repoRoot, sessionId, scope);
  if (files.length === 0) return sendJson(response, 404, {error: 'Nothing to export yet'});
  const state = await readSessionState(repoRoot);
  const project = state.sessions.find((session) => session.sessionId === sessionId)?.projectName || sessionId;
  const name = `${String(project).replace(/[\\/:*?"<>|\s]+/g, '-').slice(0, 60) || sessionId}-${scope}.zip`;
  response.writeHead(200, {'Content-Type': 'application/zip', 'Content-Disposition': attachment(name, `${sessionId}-${scope}.zip`), 'Cache-Control': 'no-store'});
  try {
    await writeZip(response, files);
    response.end();
  } catch (error) {
    // The headers are gone already, so the only honest signal left is a broken download.
    console.error(`export failed: ${error instanceof Error ? error.message : error}`);
    response.destroy();
  }
}

async function serveProductionApp(response, pathname) {
  const requested = pathname === '/' ? 'index.html' : pathname.replace(/^\/+/, '');
  const candidate = path.resolve(webRoot, 'dist', requested);
  const distRoot = path.resolve(webRoot, 'dist');
  const safeCandidate = candidate.startsWith(`${distRoot}${path.sep}`) ? candidate : path.join(distRoot, 'index.html');
  const filePath = existsSync(safeCandidate) ? safeCandidate : path.join(distRoot, 'index.html');
  const body = await readFile(filePath);
  response.writeHead(200, {'Content-Type': artifactContentType(filePath)});
  response.end(body);
}

function shutdown() {
  agents.stopAll('Server stopped');
  server.close(() => process.exit(0));
  setTimeout(() => process.exit(0), 1_000).unref();
}
