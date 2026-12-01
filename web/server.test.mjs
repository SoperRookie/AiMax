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
  return {call, base, root};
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

describe('downloads', () => {
  it('exports a project as a ZIP archive, by scope', async () => {
    const {call, base, root} = await startServer();
    const scene = path.join(root, '.working_dir', 'session-1', 'idea2video', 'scene_0');
    await mkdir(path.join(scene, 'shots', '0'), {recursive: true});
    await writeFile(path.join(scene, 'storyboard.json'), '[{"idx": 0}]');
    await writeFile(path.join(scene, 'shots', '0', '首帧.png'), Buffer.from([1, 2, 3, 4, 5]));
    await writeFile(path.join(scene, 'shots', '0', 'voice.wav'), 'RIFF');
    await writeFile(path.join(root, '.working_dir', 'session-1', '.generation_settings.json'), '{}');

    const entries = async (scope) => {
      const response = await fetch(`${base}/api/export?session=session-1&scope=${scope}`);
      expect(response.headers.get('content-type')).toBe('application/zip');
      expect(response.headers.get('content-disposition')).toContain(`filename="Ocean-${scope}.zip"`);
      const archive = Buffer.from(await response.arrayBuffer());
      const end = archive.length - 22;
      expect(archive.readUInt32LE(end)).toBe(0x06054b50);
      const names = [];
      let offset = archive.readUInt32LE(end + 16);
      for (let index = 0; index < archive.readUInt16LE(end + 10); index += 1) {
        expect(archive.readUInt32LE(offset)).toBe(0x02014b50);
        const length = archive.readUInt16LE(offset + 28);
        const name = archive.subarray(offset + 46, offset + 46 + length).toString('utf8');
        // Each directory record points at a local header followed by the file's bytes.
        const local = archive.readUInt32LE(offset + 42);
        const size = archive.readUInt32LE(offset + 24);
        expect(archive.readUInt32LE(local)).toBe(0x04034b50);
        names.push([name, archive.subarray(local + 30 + length, local + 30 + length + size).toString('latin1')]);
        offset += 46 + length;
      }
      return names.sort(([left], [right]) => (left < right ? -1 : 1));
    };
    expect(await entries('all')).toEqual([
      ['idea2video/scene_0/shots/0/voice.wav', 'RIFF'],
      ['idea2video/scene_0/shots/0/首帧.png', ''],
      ['idea2video/scene_0/storyboard.json', '[{"idx": 0}]'],
    ]);
    expect((await entries('visuals')).map(([name]) => name)).toEqual(['idea2video/scene_0/shots/0/voice.wav', 'idea2video/scene_0/shots/0/首帧.png']);
    expect((await entries('documents')).map(([name]) => name)).toEqual(['idea2video/scene_0/storyboard.json']);

    expect((await call('GET', '/api/export?session=session-2')).error).toMatch(/Nothing to export/);
    expect((await call('GET', '/api/export?session=session-1&scope=secrets')).error).toMatch(/scope/);
  }, 30_000);

  it('serves byte ranges so videos can be seeked, and whole files as downloads', async () => {
    const {base, root} = await startServer();
    const folder = path.join(root, '.working_dir', 'session-1', 'idea2video');
    await mkdir(folder, {recursive: true});
    await writeFile(path.join(folder, 'final_video.mp4'), '0123456789');
    const url = `${base}/api/artifact?session=session-1&path=idea2video/final_video.mp4`;

    const part = await fetch(url, {headers: {Range: 'bytes=2-5'}});
    expect(part.status).toBe(206);
    expect(part.headers.get('content-range')).toBe('bytes 2-5/10');
    expect(await part.text()).toBe('2345');
    expect(await (await fetch(url, {headers: {Range: 'bytes=7-'}})).text()).toBe('789');
    expect(await (await fetch(url, {headers: {Range: 'bytes=-3'}})).text()).toBe('789');
    expect((await fetch(url, {headers: {Range: 'bytes=50-'}})).status).toBe(416);

    const whole = await fetch(`${url}&download=1`);
    expect(whole.status).toBe(200);
    expect(whole.headers.get('content-disposition')).toContain('attachment; filename="final_video.mp4"');
    expect(await whole.text()).toBe('0123456789');
  }, 30_000);
});
