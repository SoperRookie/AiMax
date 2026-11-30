import {describe, expect, it} from 'vitest';
import {durationSummary, flowSteps, nextAction} from './flow';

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
    const characters = [...story, 'idea2video/characters.json'];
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
