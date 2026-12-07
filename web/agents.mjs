// One agent process per project, so work keeps running in the background when the
// page moves to another project. Each process is pinned to its own session
// (AIMAX_PIN_SESSION) and its JSON-line events are tagged with that session's id.
//
// A message sent to a project is a task. At most `maxRunning` tasks run at once;
// the rest wait in a queue and start, oldest first, as running ones finish.

import {spawn} from 'node:child_process';
import {appendFile, mkdir} from 'node:fs/promises';
import path from 'node:path';

const MAX_TURN_EVENTS = 2000;
const NEW_SESSION_TIMEOUT_MS = 30_000;
const TASK_PROGRESS_INTERVAL_MS = 1000;
const UNBUFFERED = new Set(['sessions_changed', 'prompt_trace', 'bridge_status', 'tasks']);

const idleTurn = () => ({state: 'idle', text: '', since: '', events: [], tool: '', progress: ''});

export function createAgentPool({repoRoot, agentCommand, agentEntry, send, onSessionsChanged, maxRunning = 2, log = () => {}}) {
  const agents = new Map(); // sessionId -> agent
  let eventSeq = 0;
  let queueOrder = 0;
  let lastTasksAt = 0;
  let tasksTimer = null;

  function emit(event) {
    send({...event, seq: ++eventSeq, at: Date.now()});
  }

  function broadcast(event, agent) {
    const tagged = {...event, seq: ++eventSeq, at: Date.now(), sessionId: agent.sessionId};
    const {turn} = agent;
    if (turn.state === 'running' && !UNBUFFERED.has(tagged.type)) {
      const last = turn.events[turn.events.length - 1];
      if (tagged.type === 'token' && last?.type === 'token' && last.turn_id === tagged.turn_id) {
        // Streamed text arrives in tiny pieces; keep one growing piece per run.
        turn.events[turn.events.length - 1] = {...last, delta: `${last.delta || ''}${tagged.delta || ''}`, seq: tagged.seq};
      } else if (turn.events.length < MAX_TURN_EVENTS) {
        turn.events.push(tagged);
      }
    }
    send(tagged);
  }

  function isAlive(agent) {
    return Boolean(agent.sessionId) && agents.get(agent.sessionId) === agent;
  }

  // What the server's own console shows of an agent's work: tools, progress and errors.
  function report(agent, event) {
    const tool = event.tool?.name || event.tool_result?.name || '';
    let text = '';
    if (event.type === 'tool_start') text = `${tool} started`;
    else if (event.type === 'tool_progress') text = `${tool}: ${event.progress?.message || ''}`;
    else if (event.type === 'tool_result') text = event.tool_result?.ok ? `${tool} done` : `${tool} FAILED: ${String(event.tool_result?.content || '').slice(0, 2000)}`;
    else if (event.type === 'error') text = `ERROR: ${event.message || ''}`;
    else if (event.type === 'terminal') text = `${event.stream || 'stdout'}: ${event.line || ''}`;
    else if (event.type === 'done') text = 'turn done';
    if (text) log(`[${agent.sessionId || 'new project'}] ${text}`);
  }

  // -- tasks -------------------------------------------------------------------

  function tasks() {
    const active = [...agents.values()].filter((agent) => agent.turn.state !== 'idle');
    const rank = (agent) => (agent.turn.state === 'running' ? 0 : 1);
    return active
      .sort((left, right) => rank(left) - rank(right) || left.turn.order - right.turn.order)
      .map((agent) => ({
        sessionId: agent.sessionId,
        state: agent.turn.state,
        text: agent.turn.text,
        since: agent.turn.since,
        tool: agent.turn.tool,
        progress: agent.turn.progress,
      }));
  }

  /** Tell the page the task list changed. Progress ticks are frequent, so those are spaced out. */
  function tasksChanged(throttle = false) {
    const wait = throttle ? TASK_PROGRESS_INTERVAL_MS - (Date.now() - lastTasksAt) : 0;
    if (wait > 0) {
      tasksTimer ??= setTimeout(() => tasksChanged(), wait);
      return;
    }
    if (tasksTimer) clearTimeout(tasksTimer);
    tasksTimer = null;
    lastTasksAt = Date.now();
    emit({type: 'tasks', tasks: tasks()});
  }

  function runningCount() {
    return [...agents.values()].filter((agent) => agent.turn.state === 'running').length;
  }

  function run(agent) {
    agent.turn.state = 'running';
    agent.turn.since = localTimestamp();
    agent.process.stdin.write(`${agent.turn.text}\n`);
  }

  /** Start queued tasks, oldest first, while there is room. */
  function promote() {
    const queued = [...agents.values()].filter((agent) => agent.turn.state === 'queued').sort((left, right) => left.turn.order - right.turn.order);
    for (const agent of queued) {
      if (runningCount() >= maxRunning) break;
      run(agent);
      broadcast({type: 'task_started'}, agent);
    }
  }

  function finishTurn(agent) {
    agent.turn = idleTurn();
    promote();
    tasksChanged();
  }

  /** A turn cut short never reaches the agent's own history, so note it for the page to show. */
  async function recordInterruptedTurn(agent, turn) {
    if (turn.state !== 'running' || !agent.sessionId || !turn.text) return;
    const record = {session_id: agent.sessionId, created_at: turn.since, raw_user_input: turn.text, tool: turn.tool, last_progress: turn.progress};
    try {
      const logsRoot = path.join(repoRoot, '.aimax', 'logs');
      await mkdir(logsRoot, {recursive: true});
      await appendFile(path.join(logsRoot, 'interrupted_turns.jsonl'), `${JSON.stringify(record)}\n`, 'utf8');
    } catch {
      // Losing this note only costs the reminder; the artifacts are untouched.
    }
  }

  // -- lifecycle ---------------------------------------------------------------

  function retire(agent, status, message) {
    agents.delete(agent.sessionId);
    const {turn} = agent;
    agent.turn = idleTurn();
    void recordInterruptedTurn(agent, turn);
    emit({type: 'bridge_status', status, message, sessionId: agent.sessionId});
    promote();
    tasksChanged();
  }

  function stop(sessionId, message = 'Generation stopped') {
    const agent = agents.get(sessionId);
    if (!agent) return false;
    retire(agent, 'stopped', message);
    kill(agent.process);
    return true;
  }

  function stopAll(message) {
    for (const sessionId of [...agents.keys()]) stop(sessionId, message);
  }

  /** Agents that are just waiting cost memory for nothing once the page has moved on. */
  function stopIdleExcept(sessionId) {
    for (const agent of [...agents.values()]) {
      if (agent.sessionId !== sessionId && agent.turn.state === 'idle') stop(agent.sessionId, 'Workspace closed');
    }
  }

  /**
   * Make sure an agent runs for the given project, or for a new one, and resolve to its session id.
   * Agents with a running or queued task are left alone.
   */
  function start({sessionId = '', newSession = false, projectName = ''}) {
    if (newSession && sessionId) throw new Error('Choose either a new or existing session');
    if (!newSession && !sessionId) throw new Error('A session is required');
    stopIdleExcept(sessionId);
    if (sessionId && agents.has(sessionId)) {
      // Reloading the page or reopening the project must not disturb the work in progress.
      emit({type: 'bridge_status', status: 'ready', message: 'Agent ready', sessionId});
      return Promise.resolve(sessionId);
    }

    const {command, args} = agentCommand();
    const sessionArgs = newSession ? ['--new-session', ...(projectName ? ['--new-session-name', projectName] : [])] : ['--session', sessionId];
    const child = spawn(command, [...args, agentEntry, '--jsonl', '--stdin-repl', ...sessionArgs], {
      cwd: repoRoot,
      env: {...process.env, AIMAX_PIN_SESSION: '1'},
      stdio: ['pipe', 'pipe', 'pipe'],
      windowsHide: true,
    });
    const agent = {process: child, sessionId, turn: idleTurn()};
    if (sessionId) agents.set(sessionId, agent);
    child.stdin.on('error', () => {});

    // A new project only learns its id from the agent's first event.
    let settle;
    const ready = new Promise((resolve, reject) => {
      settle = {resolve, reject};
    });
    const timer = newSession ? setTimeout(() => settle.reject(new Error('The agent did not report the new project in time')), NEW_SESSION_TIMEOUT_MS) : null;
    if (!newSession) settle.resolve(sessionId);
    ready.catch(() => {}).finally(() => timer && clearTimeout(timer));

    emit({type: 'bridge_status', status: 'starting', message: newSession ? 'Creating workspace' : 'Opening workspace', sessionId});

    let buffer = '';
    child.stdout.setEncoding('utf8');
    child.stdout.on('data', (chunk) => {
      buffer += chunk;
      const lines = buffer.split(/\r?\n/);
      buffer = lines.pop() || '';
      for (const line of lines) consume(agent, line, settle);
    });
    let stderrTail = '';
    child.stderr.setEncoding('utf8');
    child.stderr.on('data', (chunk) => {
      stderrTail = `${stderrTail}${chunk}`.slice(-2000);
      if (!isAlive(agent)) return;
      for (const line of String(chunk).split(/\r?\n/)) {
        if (!line.trim()) continue;
        report(agent, {type: 'terminal', stream: 'stderr', line});
        broadcast({type: 'terminal', stream: 'stderr', line}, agent);
      }
    });
    child.on('error', (error) => {
      settle.reject(new Error(`Agent process error: ${error.message}`));
      if (isAlive(agent)) broadcast({type: 'error', message: `Agent process error: ${error.message}`}, agent);
    });
    child.on('exit', (code, signal) => {
      settle.reject(new Error(stderrTail.trim().split(/\r?\n/).slice(-1)[0] || `Agent exited with code ${code ?? 0}`));
      if (!isAlive(agent)) return; // stopped on purpose; stop() already reported it
      const clean = code === 0 || signal === 'SIGTERM';
      retire(agent, clean ? 'stopped' : 'error', signal ? `Agent stopped by ${signal}` : `Agent exited with code ${code ?? 0}`);
    });
    return ready.then((id) => {
      emit({type: 'bridge_status', status: 'ready', message: 'Agent ready', sessionId: id});
      return id;
    });
  }

  function consume(agent, line, settle) {
    if (!line.trim()) return;
    let event;
    try {
      event = JSON.parse(line);
    } catch {
      if (isAlive(agent)) broadcast({type: 'terminal', stream: 'stdout', line}, agent);
      return;
    }
    if (event.type === 'session') {
      const reported = String(event.session?.active_session_id || '');
      if (reported && reported !== agent.sessionId) {
        // Either the first word from a new project, or the agent moved on to a new
        // session (a new idea in an old project). Tell the page under the old id first.
        const previous = agent.sessionId;
        if (previous) {
          broadcast(event, agent);
          agents.delete(previous);
        }
        agent.sessionId = reported;
        agents.set(reported, agent);
        settle.resolve(reported);
        if (!previous) broadcast(event, agent);
        void onSessionsChanged();
        tasksChanged();
        return;
      }
      settle.resolve(agent.sessionId);
    }
    if (!isAlive(agent)) return;
    if (event.type === 'tool_start' || event.type === 'tool_progress') {
      agent.turn.tool = event.tool?.name || event.tool?.requested_name || agent.turn.tool;
      agent.turn.progress = event.progress?.message || (event.type === 'tool_start' ? '' : agent.turn.progress);
      tasksChanged(true);
    }
    report(agent, event);
    broadcast(event, agent);
    if (event.type === 'session' || event.type === 'done') void onSessionsChanged();
    if (event.type === 'done' || event.type === 'error') finishTurn(agent);
  }

  /** Give a project's agent its next message. Returns 'running', 'queued', or null when it cannot take one. */
  function sendMessage(sessionId, text) {
    const agent = agents.get(sessionId);
    if (!agent?.process.stdin.writable || agent.turn.state !== 'idle') return null;
    agent.turn = {...idleTurn(), state: 'queued', text, since: localTimestamp(), order: ++queueOrder};
    if (runningCount() < maxRunning) run(agent);
    tasksChanged();
    return agent.turn.state;
  }

  function turnSnapshot(sessionId) {
    const turn = agents.get(sessionId)?.turn ?? idleTurn();
    return {sessionId, state: turn.state, text: turn.text, events: turn.events, seq: eventSeq};
  }

  function status() {
    return [...agents.values()].map((agent) => ({sessionId: agent.sessionId, state: agent.turn.state}));
  }

  return {start, stop, stopAll, sendMessage, turnSnapshot, status, tasks};
}

function kill(child) {
  if (process.platform === 'win32' && child.pid) {
    // Take the tools the agent started (a planning CLI, for one) down with it.
    spawn('taskkill', ['/PID', String(child.pid), '/T', '/F'], {stdio: 'ignore', windowsHide: true});
  } else {
    child.kill('SIGTERM');
  }
}

function localTimestamp() {
  const now = new Date();
  const pad = (value) => String(value).padStart(2, '0');
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}T${pad(now.getHours())}:${pad(now.getMinutes())}:${pad(now.getSeconds())}`;
}
