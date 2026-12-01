import {describe, expect, it} from 'vitest';
import {durationSummary, flowSteps, nextAction, progressEntry, shotScenes, stageItems, stepOfProgress} from './flow';

const statuses = (input: Parameters<typeof flowSteps>[0]) => flowSteps(input).map((step) => `${step.key}:${step.status}`).join(' ');

describe('flowSteps', () => {
  it('starts at creating a project', () => {
    expect(statuses({hasProject: false, mode: '', hasConversation: false, artifactPaths: []}))
      .toBe('project:current mode:todo create:todo design:todo storyboard:todo video:todo');
  });

  it('asks for a mode, then for the creative conversation', () => {
    expect(statuses({hasProject: true, mode: '', hasConversation: false, artifactPaths: []}))
      .toBe('project:done mode:current create:todo design:todo storyboard:todo video:todo');
    expect(statuses({hasProject: true, mode: 'idea2video', hasConversation: true, artifactPaths: []}))
      .toBe('project:done mode:done create:current design:todo storyboard:todo video:todo');
  });

  it('follows the artifacts through design, storyboard and video', () => {
    const story = ['idea2video/story.txt', 'idea2video/script.json'];
    expect(statuses({hasProject: true, mode: 'idea2video', hasConversation: true, artifactPaths: story}))
      .toBe('project:done mode:done create:done design:current storyboard:todo video:todo');
    expect(statuses({hasProject: true, mode: 'idea2video', hasConversation: true, artifactPaths: [...story, 'idea2video/characters.json']}))
      .toBe('project:done mode:done create:done design:current storyboard:todo video:todo');
    const characters = [...story, 'idea2video/characters.json', 'idea2video/scene_0/environment_design.json'];
    expect(statuses({hasProject: true, mode: 'idea2video', hasConversation: true, artifactPaths: characters}))
      .toBe('project:done mode:done create:done design:done storyboard:current video:todo');
    const planned = [...characters, 'idea2video/scene_0/storyboard.json', 'idea2video/scene_0/shots/0/shot_description.json'];
    expect(statuses({hasProject: true, mode: 'idea2video', hasConversation: true, artifactPaths: planned}))
      .toBe('project:done mode:done create:done design:done storyboard:done video:current');
    expect(statuses({hasProject: true, mode: 'idea2video', hasConversation: true, artifactPaths: [...planned, 'idea2video/final_video.mp4']}))
      .toBe('project:done mode:done create:done design:done storyboard:done video:done');
  });

  it('treats a project that already has artifacts as past mode selection', () => {
    expect(statuses({hasProject: true, mode: '', hasConversation: true, artifactPaths: ['script2video/script.txt']}))
      .toBe('project:done mode:done create:done design:current storyboard:todo video:todo');
  });
});

describe('nextAction', () => {
  it('offers the mode starter, then planning, then rendering', () => {
    const at = (artifactPaths: string[]) => nextAction(flowSteps({hasProject: true, mode: 'script2video', hasConversation: false, artifactPaths}), 'script2video');
    expect(at([])?.prompt).toContain('script2video workflow');
    expect(at(['script2video/script.txt'])?.label).toBe('Plan characters and storyboard');
    expect(at(['script2video/storyboard.json', 'script2video/shots/0/shot_description.json'])?.label).toBe('Generate the video');
    expect(at(['script2video/final_video.mp4'])).toBeNull();
  });
});

describe('durationSummary', () => {
  it('counts five-second shots', () => {
    expect(durationSummary(0)).toEqual({shots: 0, renderMinutes: 0});
    expect(durationSummary(95)).toEqual({shots: 19, renderMinutes: 76});
    expect(durationSummary(600).shots).toBe(120);
  });
});

describe('resuming', () => {
  it('offers to continue rather than start over once there is a conversation', () => {
    const steps = flowSteps({hasProject: true, mode: 'idea2video', hasConversation: true, artifactPaths: []});
    expect(nextAction(steps, 'idea2video', false)?.label).toBe('Start creating');
    expect(nextAction(steps, 'idea2video', true)?.label).toBe('Continue creating');
  });
});

describe('stage details', () => {
  const paths = [
    'idea2video/story.txt',
    'idea2video/script.json',
    'idea2video/characters.json',
    'idea2video/scene_0/environment_design.json',
    'idea2video/scene_0/dialogue.json',
    'idea2video/scene_0/storyboard.json',
    'idea2video/scene_0/camera_tree.json',
    'idea2video/scene_0/shots/0/shot_description.json',
    'idea2video/scene_0/shots/1/shot_description.json',
    'idea2video/scene_0/shots/0/first_frame.png',
    'idea2video/scene_0/shots/0/video.mp4',
    'idea2video/scene_1/storyboard.json',
    'idea2video/character_portraits/0_Fox/front.png',
  ];

  it('lists what each step consists of and how far it got', () => {
    expect(stageItems('design', paths)).toEqual([
      {label: 'Characters', done: true},
      {label: 'Scene, lighting and atmosphere', done: false, count: 1, total: 2},
      {label: 'Dialogue by shot and character', done: false, count: 1, total: 2},
    ]);
    expect(stageItems('video', paths)).toEqual([
      {label: 'Character portraits', done: true},
      {label: 'Keyframes', done: false, count: 1, total: 2},
      {label: 'Video clips', done: false, count: 1, total: 2},
      {label: 'Final video', done: false},
    ]);
    expect(stageItems('storyboard', []).map((item) => item.done)).toEqual([false, false, false]);
    expect(stageItems('project', paths)).toEqual([]);
  });

  it('files progress reports under the step they belong to', () => {
    expect(stepOfProgress('aimax_narrative_planning', 'develop_story')).toBe('create');
    expect(stepOfProgress('aimax_narrative_planning', 'extract_characters')).toBe('design');
    expect(stepOfProgress('aimax_narrative_planning', 'design_environment')).toBe('design');
    expect(stepOfProgress('aimax_narrative_planning', 'plan_dialogue')).toBe('storyboard');
    expect(stepOfProgress('aimax_narrative_planning', 'decompose_shots')).toBe('storyboard');
    expect(stepOfProgress('aimax_render_video', 'character_portraits_start')).toBe('video');
  });

  it('turns agent events into log lines', () => {
    expect(progressEntry({type: 'tool_progress', at: 5, tool: {name: 'aimax_render_video'}, progress: {stage: 'video_clip_done', message: 'Generated video clip for shot 1'}}))
      .toEqual({at: 5, step: 'video', tool: 'aimax_render_video', stage: 'video_clip_done', message: 'Generated video clip for shot 1', failed: false});
    expect(progressEntry({type: 'tool_result', at: 6, tool_result: {name: 'aimax_render_video', ok: false, content: 'ComfyUI  is\nbusy'}}))
      .toMatchObject({step: 'video', failed: true, message: 'ComfyUI is busy'});
    expect(progressEntry({type: 'token'})).toBeNull();
    expect(progressEntry({type: 'tool_result', tool_result: {name: 'x', ok: true}})).toBeNull();
  });

  it('lays storyboards out as a shot list numbered through the film', () => {
    const scenes = shotScenes([
      {
        path: 'idea2video/scene_1/storyboard.json',
        storyboard: [{idx: 0, shot_type: '近景转白闪', summary: '林小枫抬头', sound: 'OS：“原来那狗是报丧”', visual_desc: 'long'}],
        environment: {location: '一条街。车来车往'},
      },
      {
        path: 'idea2video/scene_0/storyboard.json',
        storyboard: [
          {idx: 0, shot_type: '黑底字幕', summary: '“十分钟前”', sound: '狗叫声先入'},
          {idx: 1, visual_desc: '远景，<林小枫>走在街上。镜头跟拍', audio_desc: '[Sound Effect] 拉链声\n[Speaker] 林小枫：走了'},
        ],
        environment: {title: '现代街头（白天，写实暖色）', location: '一条街'},
      },
      {path: 'script2video/storyboard.json', storyboard: null},
    ]);
    expect(scenes).toEqual([
      {
        path: 'idea2video/scene_0/storyboard.json',
        scene: 1,
        title: '现代街头（白天，写实暖色）',
        rows: [
          {number: 1, shotType: '黑底字幕', summary: '“十分钟前”', sound: '狗叫声先入'},
          {number: 2, shotType: '', summary: '远景，林小枫走在街上', sound: '林小枫：走了'},
        ],
      },
      {path: 'idea2video/scene_1/storyboard.json', scene: 2, title: '一条街', rows: [{number: 3, shotType: '近景转白闪', summary: '林小枫抬头', sound: 'OS：“原来那狗是报丧”'}]},
    ]);
  });
});
