import {spawn} from 'node:child_process';
import {mkdtemp, mkdir, rm, writeFile} from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {afterEach, describe, expect, it} from 'vitest';

const webRoot = path.dirname(fileURLToPath(import.meta.url));
const cleanups = [];

afterEach(async () => {
  for (const cleanup of cleanups.splice(0).reverse()) await cleanup();
});

async function startServer() {
  const root = await mkdtemp(path.join(os.tmpdir(), 'aimax-server-'));
  await mkdir(path.join(root, '.aimax'), {recursive: true});
  await mkdir(path.join(root, '.working_dir', 'session-1'), {recursive: true});
  await mkdir(path.join(root, '.working_dir', 'session-2'), {recursive: true});
  await writeFile(path.join(root, '.aimax', 'sessions.json'), JSON.stringify({
    active_session_id: 'session-1',
    sessions: {
      'session-1': {session_id: 'session-1', project_name: 'Ocean', stage: 'narrative_planning', updated_at: '2026-07-17T10:00:00'},
      'session-2': {session_id: 'session-2', project_name: 'Desert', stage: 'created', updated_at: '2026-07-17T09:00:00'},
    },
  }));
  const port = 20000 + Math.floor(Math.random() * 20000);
  const server = spawn(process.execPath, [path.join(webRoot, 'server.mjs')], {
    env: {
      ...process.env,
      AIMAX_WORKSPACE_ROOT: root,
      AIMAX_WEB_PORT: String(port),
      AIMAX_AGENT_COMMAND: process.execPath,
      AIMAX_AGENT_ARGS: '',
      AIMAX_WEB_MAX_RUNNING: '1',
      AIMAX_AGENT_ENTRY: path.join(webRoot, 'test', 'slow-agent.mjs'),
    },
    stdio: ['ignore', 'pipe', 'inherit'],
  });
  cleanups.push(async () => {
    server.kill();
    await new Promise((resolve) => server.once('exit', resolve));
    await rm(root, {recursive: true, force: true});
  });
  await new Promise((resolve) => server.stdout.once('data', resolve));
  const base = `http://127.0.0.1:${port}`;
  const call = async (method, route, body) => {
    const response = await fetch(`${base}${route}`, {method, headers: {'Content-Type': 'application/json'}, body: body ? JSON.stringify(body) : undefined});
    return response.json();
  };
  return {call};
}

const settle = () => new Promise((resolve) => setTimeout(resolve, 500));

describe('work in progress', () => {
  it('keeps running in the background, queues past the limit, and records what was cut short', async () => {
    const {call} = await startServer();
    await call('POST', '/api/agent/start', {sessionId: 'session-1'});
    expect((await call('POST', '/api/messages', {sessionId: 'session-1', text: 'Plan the ocean film'})).state).toBe('running');
    await settle();

    // A page that loads now can rebuild the turn in flight.
    const live = await call('GET', '/api/agent/turn?session=session-1');
    expect(live).toMatchObject({state: 'running', sessionId: 'session-1', text: 'Plan the ocean film'});
    expect(live.events.map((event) => event.type)).toEqual(['turn', 'tool_start', 'tool_progress', 'token']);
    expect(live.events.at(-1).delta).toBe('Working…');
    expect(live.events.every((event) => event.sessionId === 'session-1')).toBe(true);

    // Reopening the project, or opening another one, leaves the running agent alone.
    await call('POST', '/api/agent/start', {sessionId: 'session-1'});
    await call('POST', '/api/agent/start', {sessionId: 'session-2'});
    await settle();
    expect((await call('GET', '/api/agent/turn?session=session-1')).state).toBe('running');

    // The limit here is one running task, so the second project's message waits in line.
    expect((await call('POST', '/api/messages', {sessionId: 'session-2', text: 'Plan the desert film'})).state).toBe('queued');
    expect((await call('POST', '/api/messages', {sessionId: 'session-2', text: 'again'})).error).toMatch(/busy/);
    let status = await call('GET', '/api/agent/status');
    expect(status.maxRunning).toBe(1);
    expect(status.tasks.map((task) => [task.sessionId, task.state, task.tool, task.progress])).toEqual([
      ['session-1', 'running', 'aimax_narrative_planning', 'Designing storyboard'],
      ['session-2', 'queued', '', ''],
    ]);

    // Stopping the first one starts the queued one and leaves a trace in the first project's history.
    await call('POST', '/api/agent/stop', {sessionId: 'session-1'});
    await settle();
    status = await call('GET', '/api/agent/status');
    expect(status.tasks.map((task) => [task.sessionId, task.state])).toEqual([['session-2', 'running']]);
    const {messages} = await call('GET', '/api/history?session=session-1');
    expect(messages.map((message) => [message.role, message.text, message.stage])).toEqual([
      ['user', 'Plan the ocean film', undefined],
      ['activity', 'Designing storyboard', 'interrupted'],
    ]);
    expect((await call('GET', '/api/history?session=session-2')).messages).toEqual([]);

    await call('POST', '/api/agent/stop', {sessionId: 'session-2'});
    await settle();
    expect((await call('GET', '/api/agent/status')).tasks).toEqual([]);
  }, 30_000);
});
