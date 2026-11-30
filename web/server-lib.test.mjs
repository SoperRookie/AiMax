import assert from 'node:assert/strict';
import {mkdir, mkdtemp, rm, writeFile} from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import {isSessionId, listFiles, listProjects, projectRoot, projectStats, resolveInside} from './server-lib.mjs';

async function workspace(t) {
  const root = await mkdtemp(path.join(os.tmpdir(), 'aimax-web-'));
  t.after(() => rm(root, {recursive: true, force: true}));
  return root;
}

test('project ids cannot carry path syntax', () => {
  assert.equal(isSessionId('20261201-023014-avdm'), true);
  for (const bad of ['', '..', '../x', 'a/b', 'a\b', '-lead', 'x'.repeat(97)]) assert.equal(isSessionId(bad), false, bad);
  assert.throws(() => projectRoot('/repo', '../secrets'), /Invalid project id/);
});

test('resolveInside rejects paths that leave the root', () => {
  const root = path.resolve('/repo/.working_dir/demo');
  assert.equal(resolveInside(root, 'idea2video/story.txt'), path.join(root, 'idea2video', 'story.txt'));
  for (const bad of ['', '.', '..', '../other/file', 'a/../../b', path.resolve('/etc/passwd')]) {
    assert.throws(() => resolveInside(root, bad), /escapes its root/, bad);
  }
});

test('lists files with forward-slash paths and skips dot entries', async (t) => {
  const root = await workspace(t);
  await mkdir(path.join(root, 'scene_0', 'shots', '0'), {recursive: true});
  await mkdir(path.join(root, '.cache'));
  await writeFile(path.join(root, 'story.txt'), 'once');
  await writeFile(path.join(root, 'scene_0', 'shots', '0', 'video.mp4'), 'vv');
  await writeFile(path.join(root, '.cache', 'x'), 'hidden');
  const files = await listFiles(root);
  assert.deepEqual(files.map((file) => file.path).sort(), ['scene_0/shots/0/video.mp4', 'story.txt']);
  assert.equal(files.find((file) => file.name === 'story.txt').size, 4);
  assert.deepEqual(await listFiles(path.join(root, 'missing')), []);
});

test('stats count scenes and shots from the folder layout', () => {
  const file = (filePath, size = 1) => ({name: path.posix.basename(filePath), path: filePath, size, modified: '2026-12-01T00:00:00.000Z'});
  const stats = projectStats([
    file('idea2video/story.txt', 10),
    file('idea2video/scene_0/shots/0/first_frame.png', 20),
    file('idea2video/scene_0/shots/1/video.mp4', 30),
    file('idea2video/scene_1/shots/0/video.mp4', 40),
  ]);
  assert.deepEqual(
    {files: stats.total_files, size: stats.total_size, scenes: stats.scenes, shots: stats.shots, images: stats.images, videos: stats.videos},
    {files: 4, size: 100, scenes: 2, shots: 3, images: 1, videos: 2},
  );
});

test('lists projects newest first and reports finished videos', async (t) => {
  const root = await workspace(t);
  await mkdir(path.join(root, '.aimax'));
  await mkdir(path.join(root, '.working_dir', 'old-one', 'idea2video'), {recursive: true});
  await writeFile(path.join(root, '.working_dir', 'old-one', 'idea2video', 'final_video.mp4'), 'v');
  await writeFile(
    path.join(root, '.aimax', 'sessions.json'),
    JSON.stringify({
      sessions: {
        'old-one': {session_id: 'old-one', project_name: 'Old', idea: 'a fox', updated_at: '2026-11-30T10:00:00'},
        'new-one': {session_id: 'new-one', updated_at: '2026-12-01T10:00:00'},
        '../evil': {session_id: '../evil'},
      },
    }),
  );
  const projects = await listProjects(root);
  assert.deepEqual(projects.map((project) => [project.id, project.name, project.has_video]), [
    ['new-one', 'new-one', false],
    ['old-one', 'Old', true],
  ]);
  assert.deepEqual(await listProjects(path.join(root, 'nowhere')), []);
});

test('chat history shows a project\'s turns and hides upload markers', async (t) => {
  const {readHistory} = await import('./chat.mjs');
  const root = await workspace(t);
  await mkdir(path.join(root, '.aimax', 'logs'), {recursive: true});
  const records = [
    {session_id: 'mine', raw_user_input: 'plan it <workspace_uploads>["a.txt"]</workspace_uploads>', tool_rounds: [{tool_results: [{name: 'aimax_narrative_planning', ok: true}, {name: 'view_image', ok: false, content: 'no  such\nfile'}]}], final_assistant_text: 'Done.'},
    {session_id: 'other', raw_user_input: 'not mine', final_assistant_text: 'x'},
    {session_id: 'mine', raw_user_input: 'again', status: 'failed', final_assistant_text: 'LLM timed out'},
  ];
  await writeFile(path.join(root, '.aimax', 'logs', 'loop_history.jsonl'), `${records.map((record) => JSON.stringify(record)).join('\n')}\nnot json\n`);
  assert.deepEqual(await readHistory(root, 'mine'), [
    {role: 'user', text: 'plan it'},
    {role: 'activity', tool: 'aimax_narrative_planning', status: 'done', text: '完成'},
    {role: 'activity', tool: 'view_image', status: 'error', text: 'no such file'},
    {role: 'assistant', text: 'Done.'},
    {role: 'user', text: 'again'},
    {role: 'error', text: 'LLM timed out'},
  ]);
  assert.deepEqual(await readHistory(root, 'nobody'), []);
  await assert.rejects(() => readHistory(root, '../x'), /Invalid project id/);
});
