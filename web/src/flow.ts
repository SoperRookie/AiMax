// The guided flow of a project: create it, pick a mode, talk the story through
// with the agent, then design, storyboard and render. Step status is read off
// the artifacts on disk, so it stays right however the work got done.

export type Mode = 'idea2video' | 'script2video' | 'novel2video';

export type GenerationSettings = {
  mode: Mode | '';
  duration_seconds: number;
  enhance_images: boolean;
  voice: boolean;
};

export const DEFAULT_GENERATION_SETTINGS: GenerationSettings = {mode: '', duration_seconds: 0, enhance_images: false, voice: false};

export const SECONDS_PER_SHOT = 5;
export const MAX_DURATION_SECONDS = 600;
export const DURATION_PRESETS = [0, 60, 180, 300, 480, 600];
// Measured on a local ComfyUI setup: one keyframe plus one five-second clip.
export const RENDER_MINUTES_PER_SHOT = 4;

export const MODES: Array<{key: Mode; title: string; detail: string; prompt: string}> = [
  {
    key: 'idea2video',
    title: 'Idea to video',
    detail: 'Start from one line. AiMax writes the story, script and storyboard.',
    prompt: 'Use the idea2video workflow. My idea: ',
  },
  {
    key: 'script2video',
    title: 'Script to video',
    detail: 'Bring a finished script and go straight to characters and shots.',
    prompt: 'Use the script2video workflow. Here is my script:\n',
  },
  {
    key: 'novel2video',
    title: 'Novel to video',
    detail: 'Upload a long text. AiMax extracts events and scenes to adapt.',
    prompt: 'Use the novel2video workflow with the novel I uploaded.',
  },
];

export type FlowStepKey = 'project' | 'mode' | 'create' | 'design' | 'storyboard' | 'video';
export type FlowStep = {key: FlowStepKey; label: string; status: 'done' | 'current' | 'todo'};

const STEP_LABELS: Record<FlowStepKey, string> = {
  project: 'Create project',
  mode: 'Choose mode',
  create: 'Create with the agent',
  design: 'Character design',
  storyboard: 'Storyboard planning',
  video: 'Video generation',
};

export function flowSteps(input: {hasProject: boolean; mode: string; hasConversation: boolean; artifactPaths: string[]}): FlowStep[] {
  const paths = input.artifactPaths;
  const has = (pattern: RegExp) => paths.some((path) => pattern.test(path));
  const video = has(/(^|\/)final_video\.mp4$/) || has(/^novel2video\/.*\.mp4$/);
  const storyboard = video || (has(/(^|\/)storyboard\.json$/) && has(/(^|\/)shot_description\.json$/)) || has(/^novel2video\/.*(storyboard|shot).*\.json$/);
  const design = storyboard || has(/(^|\/)characters\.json$/) || has(/character_portraits/);
  const create = design || has(/(^|\/)(story\.txt|script\.(json|txt))$/) || has(/^novel2video\//);
  const mode = create || Boolean(input.mode);
  const done: Record<FlowStepKey, boolean> = {project: input.hasProject, mode: input.hasProject && mode, create, design, storyboard, video};
  let currentAssigned = false;
  return (Object.keys(STEP_LABELS) as FlowStepKey[]).map((key) => {
    if (done[key]) return {key, label: STEP_LABELS[key], status: 'done'};
    if (!currentAssigned) {
      currentAssigned = true;
      return {key, label: STEP_LABELS[key], status: 'current'};
    }
    return {key, label: STEP_LABELS[key], status: 'todo'};
  });
}

/** What to offer as the next move: a label for the button and the message it puts in the composer. */
export const RENDER_PROMPT = 'The plan looks good. Render the video now.';
export const CONTINUE_PROMPT = 'Continue planning this project from where it stopped. Reuse what is already saved; do not start a new project.';

export function nextAction(steps: FlowStep[], mode: string, hasConversation = false): {label: string; prompt: string} | null {
  const current = steps.find((step) => step.status === 'current');
  if (!current) return null;
  switch (current.key) {
    case 'create':
      if (hasConversation) return {label: 'Continue creating', prompt: CONTINUE_PROMPT};
      return {label: 'Start creating', prompt: MODES.find((item) => item.key === mode)?.prompt ?? ''};
    case 'design':
    case 'storyboard':
      return {label: 'Plan characters and storyboard', prompt: 'Continue the planning: finish the character design and the storyboard for this project.'};
    case 'video':
      return {label: 'Generate the video', prompt: RENDER_PROMPT};
    default:
      return null;
  }
}

export function durationSummary(seconds: number): {shots: number; renderMinutes: number} {
  const shots = seconds > 0 ? Math.ceil(seconds / SECONDS_PER_SHOT) : 0;
  return {shots, renderMinutes: shots * RENDER_MINUTES_PER_SHOT};
}
