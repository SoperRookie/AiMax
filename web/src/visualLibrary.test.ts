import {describe, expect, it} from 'vitest';
import type {Artifact} from './types';
import {downloadUrl, exportUrl, finalVideo, visualLabel, visualLibrary} from './visualLibrary';

function artifact(path: string): Artifact {
  const name = path.split('/').pop() ?? path;
  const kind = /\.(png|jpg)$/.test(name) ? 'image' : /\.mp4$/.test(name) ? 'video' : 'document';
  return {path, name, kind, size: 1, updatedAt: '2026-12-01T00:00:00Z', url: `/api/artifact?session=s&path=${path}`};
}

const PROJECT = [
  'idea2video/scene_0/shots/1/video.mp4',
  'idea2video/scene_0/shots/1/transition_video_from_shot_0.mp4',
  'idea2video/scene_0/shots/1/new_camera_1.png',
  'idea2video/scene_0/shots/1/first_frame.png',
  'idea2video/scene_0/shots/0/last_frame.png',
  'idea2video/scene_0/shots/0/first_frame.png',
  'idea2video/scene_0/shots/0/video.mp4',
  'idea2video/scene_0/final_video.mp4',
  'idea2video/scene_10/shots/0/first_frame.png',
  'idea2video/scene_2/shots/0/first_frame.png',
  'idea2video/final_video_silent.mp4',
  'idea2video/final_video.mp4',
  'idea2video/character_portraits/1_小兔子/front.png',
  'idea2video/character_portraits/0_小狐狸/back.png',
  'idea2video/character_portraits/0_小狐狸/side.png',
  'idea2video/character_portraits/0_小狐狸/front.png',
  'idea2video/scene_0/storyboard.json',
  'uploads/reference.png',
].map(artifact);

describe('visual library', () => {
  const library = visualLibrary(PROJECT);
  const paths = (items: Artifact[]) => items.map((item) => item.path);

  it('puts the finished film first, with its sound before the silent copy', () => {
    expect(paths(library.finals)).toEqual(['idea2video/final_video.mp4', 'idea2video/final_video_silent.mp4']);
    expect(finalVideo(PROJECT)?.path).toBe('idea2video/final_video.mp4');
  });

  it('groups portraits by character', () => {
    expect(library.characters.map((character) => [character.name, paths(character.items)])).toEqual([
      ['小狐狸', ['idea2video/character_portraits/0_小狐狸/front.png', 'idea2video/character_portraits/0_小狐狸/side.png', 'idea2video/character_portraits/0_小狐狸/back.png']],
      ['小兔子', ['idea2video/character_portraits/1_小兔子/front.png']],
    ]);
  });

  it('groups shots by scene and keeps working files apart from results', () => {
    expect(library.scenes.map((scene) => [scene.scene, scene.shots.map((shot) => shot.shot)])).toEqual([[1, [1, 2]], [3, [1]], [11, [1]]]);
    const [first] = library.scenes;
    expect(first.video?.path).toBe('idea2video/scene_0/final_video.mp4');
    expect(paths(first.shots[0].keyframes)).toEqual(['idea2video/scene_0/shots/0/first_frame.png', 'idea2video/scene_0/shots/0/last_frame.png']);
    expect(first.shots[0].clip?.path).toBe('idea2video/scene_0/shots/0/video.mp4');
    expect(first.shots[0].working).toEqual([]);
    expect(paths(first.shots[1].working)).toEqual(['idea2video/scene_0/shots/1/new_camera_1.png', 'idea2video/scene_0/shots/1/transition_video_from_shot_0.mp4']);
    expect(paths(library.other)).toEqual(['uploads/reference.png']);
  });

  it('handles a script project, whose shots have no scene folder', () => {
    const script = visualLibrary(['script2video/shots/0/video.mp4', 'script2video/final_video.mp4'].map(artifact));
    expect(script.scenes.map((scene) => [scene.scene, scene.key])).toEqual([[null, 'script2video/']]);
    expect(paths(script.finals)).toEqual(['script2video/final_video.mp4']);
  });

  it('falls back to the only scene film, and has none before rendering', () => {
    expect(finalVideo([artifact('idea2video/scene_0/final_video.mp4')])?.path).toBe('idea2video/scene_0/final_video.mp4');
    expect(finalVideo(['idea2video/scene_0/final_video.mp4', 'idea2video/scene_1/final_video.mp4'].map(artifact))).toBeUndefined();
    expect(finalVideo([artifact('idea2video/scene_0/shots/0/video.mp4')])).toBeUndefined();
  });

  it('names files and builds download links', () => {
    expect(PROJECT.slice(0, 4).map(visualLabel)).toEqual(['Clip', 'Transition video from shot 0', 'New camera 1', 'First frame']);
    expect(visualLabel(artifact('a/final_video_silent.mp4'))).toBe('Final video (no voice)');
    expect(downloadUrl(PROJECT[0])).toBe('/api/artifact?session=s&path=idea2video/scene_0/shots/1/video.mp4&updated=2026-12-01T00%3A00%3A00Z&download=1');
    expect(exportUrl('20261201-aimax', 'visuals')).toBe('/api/export?session=20261201-aimax&scope=visuals');
  });
});
