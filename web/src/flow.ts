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
  design: 'Design',
  storyboard: 'Storyboard planning',
  video: 'Video generation',
};

export function flowSteps(input: {hasProject: boolean; mode: string; hasConversation: boolean; artifactPaths: string[]}): FlowStep[] {
  const paths = input.artifactPaths;
  const has = (pattern: RegExp) => paths.some((path) => pattern.test(path));
  const video = has(/(^|\/)final_video\.mp4$/) || has(/^novel2video\/.*\.mp4$/);
  const storyboard = video || (has(/(^|\/)storyboard\.json$/) && has(/(^|\/)shot_description\.json$/)) || has(/^novel2video\/.*(storyboard|shot).*\.json$/);
  // Design is characters plus the scene's environment; projects planned before environment design existed count by their storyboard.
  const design = storyboard || (has(/(^|\/)characters\.json$/) && has(/(^|\/)environment_design\.json$/)) || has(/character_portraits/);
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

// -- stage details -------------------------------------------------------------

export type StageItem = {label: string; done: boolean; count?: number; total?: number};

/** What a step consists of and how far each part has got, read off the artifact paths. */
export function stageItems(step: FlowStepKey, artifactPaths: string[]): StageItem[] {
  const count = (pattern: RegExp) => artifactPaths.filter((path) => pattern.test(path)).length;
  const scenes = Math.max(1, new Set(artifactPaths.map((path) => path.match(/^(.*scene_\d+)\//)?.[1]).filter(Boolean)).size);
  const shots = count(/(^|\/)shots\/\d+\/shot_description\.json$/);
  const item = (label: string, have: number, total?: number): StageItem => ({
    label,
    done: total === undefined ? have > 0 : total > 0 && have >= total,
    ...(total === undefined ? (have > 1 ? {count: have} : {}) : {count: have, total}),
  });
  switch (step) {
    case 'create':
      return [item('Story', count(/(^|\/)story\.txt$/)), item('Script', count(/(^|\/)script\.(json|txt)$/))];
    case 'design':
      return [
        item('Characters', count(/(^|\/)characters\.json$/)),
        item('Scene, lighting and atmosphere', count(/(^|\/)environment_design\.json$/), scenes),
        item('Dialogue by shot and character', count(/(^|\/)dialogue\.json$/), scenes),
      ];
    case 'storyboard':
      return [
        item('Storyboard', count(/(^|\/)storyboard\.json$/), scenes),
        item('Shot descriptions', shots),
        item('Camera plan', count(/(^|\/)camera_tree\.json$/), scenes),
      ];
    case 'video':
      return [
        item('Character portraits', count(/character_portraits\/.+\.(png|jpe?g|webp)$/i)),
        item('Keyframes', count(/(^|\/)shots\/\d+\/first_frame\.(png|jpe?g|webp)$/i), shots),
        item('Video clips', count(/(^|\/)shots\/\d+\/video\.mp4$/), shots),
        item('Final video', count(/(^|\/)final_video\.mp4$/)),
      ];
    default:
      return [];
  }
}

// -- shot list -----------------------------------------------------------------

export type ShotRow = {number: number; shotType: string; summary: string; sound: string};
export type ShotScene = {path: string; scene: number | null; title: string; rows: ShotRow[]};

const text = (value: unknown) => (typeof value === 'string' ? value.replace(/\s+/g, ' ').trim() : '');

function firstSentence(value: string, limit: number) {
  const end = value.search(/[。.!！?？;；]/);
  const sentence = end > 0 ? value.slice(0, end) : value;
  return sentence.length <= limit ? sentence : `${sentence.slice(0, limit - 1).trimEnd()}…`;
}

/** The spoken lines of a tagged audio description when it has any, otherwise its first sound. */
function soundOf(audio: string) {
  const spoken = [...audio.matchAll(/\[Speaker\]\s*([^\[]+)/gi)].map((match) => match[1].trim()).filter(Boolean);
  if (spoken.length > 0) return spoken.join(' / ');
  return firstSentence(audio.replace(/\[[^\]]+\]\s*/g, ''), 60);
}

/**
 * Storyboards as a director's shot list: one table per scene, shots numbered through the whole film.
 * Storyboards written before the short columns existed are summarised from their long descriptions.
 */
export function shotScenes(sources: {path: string; storyboard: unknown; environment?: unknown}[]): ShotScene[] {
  let number = 0;
  return [...sources]
    .sort((left, right) => left.path.localeCompare(right.path, undefined, {numeric: true}))
    .map((source) => {
      const shots = Array.isArray(source.storyboard) ? source.storyboard : [];
      const environment = (source.environment && typeof source.environment === 'object' ? source.environment : {}) as Record<string, unknown>;
      const scene = source.path.match(/scene_(\d+)\//);
      return {
        path: source.path,
        scene: scene ? Number(scene[1]) + 1 : null,
        title: text(environment.title) || firstSentence(text(environment.location), 40),
        rows: shots.filter((shot): shot is Record<string, unknown> => Boolean(shot) && typeof shot === 'object').map((shot) => ({
          number: ++number,
          shotType: text(shot.shot_type),
          summary: text(shot.summary) || firstSentence(text(shot.visual_desc).replace(/[<>]/g, ''), 80),
          sound: text(shot.sound) || soundOf(text(shot.audio_desc)),
        })),
      };
    })
    .filter((scene) => scene.rows.length > 0);
}

/** Which step a progress report from the agent's tools belongs to. */
export function stepOfProgress(tool: string, stage: string): FlowStepKey {
  if (/render/i.test(tool)) return 'video';
  if (/storyboard|shot|camera|dialogue/i.test(stage)) return 'storyboard';
  if (/character|environment/i.test(stage)) return 'design';
  return 'create';
}

export type ProgressEntry = {at: number; step: FlowStepKey; tool: string; stage: string; message: string; failed?: boolean};

/** The log line for an agent event, or null when the event says nothing about progress. */
export function progressEntry(event: {type?: string; at?: number; tool?: {name?: string; requested_name?: string}; progress?: {stage?: string; message?: string}; tool_result?: {name?: string; ok?: boolean; content?: string}}): ProgressEntry | null {
  const at = event.at ?? Date.now();
  if (event.type === 'tool_progress') {
    const tool = event.tool?.name || event.tool?.requested_name || '';
    const stage = event.progress?.stage || '';
    return {at, step: stepOfProgress(tool, stage), tool, stage, message: event.progress?.message || stage, failed: /fail/i.test(stage)};
  }
  if (event.type === 'tool_result' && event.tool_result?.ok === false) {
    const tool = event.tool_result.name || '';
    return {at, step: stepOfProgress(tool, ''), tool, stage: 'failed', message: String(event.tool_result.content || 'Failed').replace(/\s+/g, ' ').slice(0, 300), failed: true};
  }
  return null;
}
