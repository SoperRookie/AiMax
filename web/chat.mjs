// The conversational agent: one `main_agent.py --jsonl --stdin-repl` process whose
// JSON-line events are relayed to the page as server-sent events.

import {spawn} from 'node:child_process';
import {readFile} from 'node:fs/promises';
import path from 'node:path';
import {isSessionId} from './server-lib.mjs';

const HISTORY_LIMIT = 120;

export function createChat({repoRoot, agentEntry, pythonCommand, killTree}) {
  const subscribers = new Set();
  let agent = null; // {process, project}

  function broadcast(event) {
    const payload = `data: ${JSON.stringify(event)}\n\n`;
    for (const subscriber of subscribers) subscriber.write(payload);
  }

  function status() {
    return {running: Boolean(agent), project: agent?.project ?? ''};
  }

  function stop() {
    if (!agent) return;
    const {process: child} = agent;
    agent = null;
    killTree(child);
    broadcast({type: 'bridge_status', status: 'stopped', message: '智能体已停止'});
  }

  /** Start the agent on *project*, or on a new project when it is empty. */
  function start({project = '', projectName = ''}) {
    if (project && !isSessionId(project)) throw new Error('Invalid project id');
    stop();
    const sessionArgs = project ? ['--session', project] : ['--new-session', ...(projectName ? ['--new-session-name', projectName] : [])];
    const {command, args} = pythonCommand();
    const child = spawn(command, [...args, agentEntry, '--jsonl', '--stdin-repl', ...sessionArgs], {
      cwd: repoRoot,
      env: {...process.env, PYTHONUTF8: '1', PYTHONUNBUFFERED: '1'},
      stdio: ['pipe', 'pipe', 'pipe'],
      windowsHide: true,
    });
    const current = {process: child, project};
    agent = current;
    child.stdin.on('error', () => {});

    let buffer = '';
    child.stdout.setEncoding('utf8');
    child.stdout.on('data', (chunk) => {
      if (agent !== current) return;
      buffer += chunk;
      const lines = buffer.split(/\r?\n/);
      buffer = lines.pop() ?? '';
      for (const line of lines) {
        if (!line.trim()) continue;
        let event;
        try {
          event = JSON.parse(line);
        } catch {
          continue; // stray output that is not part of the protocol
        }
        if (event.type === 'session' && event.session?.active_session_id) current.project = String(event.session.active_session_id);
        broadcast(event.type === 'session' ? {...event, project: current.project} : event);
      }
    });
    let stderrTail = '';
    child.stderr.setEncoding('utf8');
    child.stderr.on('data', (chunk) => {
      stderrTail = `${stderrTail}${chunk}`.slice(-1500);
    });
    child.on('error', (error) => {
      if (agent !== current) return;
      agent = null;
      broadcast({type: 'error', message: `无法启动智能体：${error.message}`});
    });
    child.on('exit', (code) => {
      if (agent !== current) return;
      agent = null;
      if (code) broadcast({type: 'error', message: `智能体异常退出（代码 ${code}）：${stderrTail.trim().split(/\r?\n/).slice(-3).join(' ')}`});
      broadcast({type: 'bridge_status', status: code ? 'error' : 'stopped', message: '智能体已退出'});
    });
  }

  function send(text) {
    if (!agent?.process.stdin.writable) throw new Error('智能体没有运行');
    // The agent reads one message per line.
    agent.process.stdin.write(`${text.replace(/\s*\r?\n\s*/g, ' ').trim()}\n`);
  }

  function openEvents(request, response) {
    response.writeHead(200, {
      'Content-Type': 'text/event-stream; charset=utf-8',
      'Cache-Control': 'no-cache, no-transform',
      Connection: 'keep-alive',
      'X-Accel-Buffering': 'no',
    });
    response.write(`data: ${JSON.stringify({type: 'bridge_status', status: agent ? 'ready' : 'idle', project: agent?.project ?? ''})}\n\n`);
    subscribers.add(response);
    const heartbeat = setInterval(() => response.write(': keep-alive\n\n'), 15_000);
    request.on('close', () => {
      clearInterval(heartbeat);
      subscribers.delete(response);
    });
  }

  function close() {
    stop();
    for (const subscriber of subscribers) subscriber.end();
  }

  return {start, stop, send, status, openEvents, close};
}

/** Past turns of a project, as the chat pane shows them: user, tool activity, assistant. */
export async function readHistory(repoRoot, project) {
  if (!isSessionId(project)) throw new Error('Invalid project id');
  let lines;
  try {
    lines = (await readFile(path.join(repoRoot, '.aimax', 'logs', 'loop_history.jsonl'), 'utf8')).split(/\r?\n/);
  } catch {
    return [];
  }
  const messages = [];
  for (const line of lines) {
    let record;
    try {
      record = JSON.parse(line);
    } catch {
      continue;
    }
    if (record.session_id !== project || !record.raw_user_input) continue;
    messages.push({role: 'user', text: String(record.raw_user_input).replace(/\s*<workspace_uploads>.*<\/workspace_uploads>\s*$/s, '').trim()});
    for (const round of Array.isArray(record.tool_rounds) ? record.tool_rounds : []) {
      for (const result of Array.isArray(round.tool_results) ? round.tool_results : []) {
        const failed = result.ok === false;
        messages.push({
          role: 'activity',
          tool: String(result.name || 'tool'),
          status: failed ? 'error' : 'done',
          text: failed ? String(result.content || '失败').replace(/\s+/g, ' ').trim().slice(0, 280) : '完成',
        });
      }
    }
    if (record.final_assistant_text) {
      messages.push({role: record.status === 'failed' ? 'error' : 'assistant', text: String(record.final_assistant_text)});
    }
  }
  return messages.slice(-HISTORY_LIMIT);
}
