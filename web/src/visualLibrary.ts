// The visual artifacts of a project, sorted into what they are: the finished
// film, character portraits, and each scene's shots (keyframes and clip), with
// the working files the pipeline leaves behind kept apart from the results.
import type {Artifact} from './types';

export type VisualShot = {shot: number; keyframes: Artifact[]; clip?: Artifact; working: Artifact[]};
export type VisualScene = {key: string; scene: number | null; event: number | null; video?: Artifact; shots: VisualShot[]};
export type VisualCharacter = {name: string; items: Artifact[]};
export type VisualLibrary = {
  finals: Artifact[];
  characters: VisualCharacter[];
  scenes: VisualScene[];
  other: Artifact[];
};

const numeric = (left: string, right: string) => left.localeCompare(right, undefined, {numeric: true});
const KEYFRAME_ORDER = ['first_frame', 'last_frame'];
const stem = (artifact: Artifact) => artifact.name.replace(/\.[^.]+$/, '').toLowerCase();
const PORTRAIT_ORDER = ['front', 'side', 'back'];
const portraitRank = (artifact: Artifact) => (PORTRAIT_ORDER.indexOf(stem(artifact)) + 1 || PORTRAIT_ORDER.length + 1);

export function visualLibrary(artifacts: Artifact[]): VisualLibrary {
  const media = artifacts.filter((artifact) => artifact.kind === 'image' || artifact.kind === 'video').sort((left, right) => numeric(left.path, right.path));
  const finals: Artifact[] = [];
  const other: Artifact[] = [];
  const characters = new Map<string, Artifact[]>();
  const scenes = new Map<string, VisualScene>();
  const sceneOf = (key: string) => {
    let scene = scenes.get(key);
    if (!scene) {
      const sceneIndex = key.match(/(?:^|\/)scene_(\d+)\/$/)?.[1];
      const eventIndex = key.match(/(?:^|\/)event_(\d+)\//)?.[1];
      scene = {key, scene: sceneIndex === undefined ? null : Number(sceneIndex) + 1, event: eventIndex === undefined ? null : Number(eventIndex) + 1, shots: []};
      scenes.set(key, scene);
    }
    return scene;
  };

  for (const artifact of media) {
    const portrait = artifact.path.match(/(?:^|\/)character_portraits\/(?:([^/]+)\/)?[^/]+$/);
    const shot = artifact.path.match(/^(.*?)shots\/(\d+)\/[^/]+$/);
    const isFinal = /^final_video(_silent)?$/.test(stem(artifact)) && artifact.kind === 'video';
    if (portrait) {
      const name = (portrait[1] ?? stem(artifact)).replace(/^\d+[_-]/, '');
      characters.set(name, [...(characters.get(name) ?? []), artifact]);
    } else if (shot) {
      const scene = sceneOf(shot[1]);
      const number = Number(shot[2]) + 1;
      let entry = scene.shots.find((candidate) => candidate.shot === number);
      if (!entry) {
        entry = {shot: number, keyframes: [], working: []};
        scene.shots.push(entry);
      }
      if (KEYFRAME_ORDER.includes(stem(artifact)) && artifact.kind === 'image') entry.keyframes.push(artifact);
      else if (stem(artifact) === 'video' && artifact.kind === 'video') entry.clip = artifact;
      else entry.working.push(artifact);
    } else if (isFinal && /(?:^|\/)scene_\d+\/[^/]+$/.test(artifact.path)) {
      sceneOf(artifact.path.replace(/[^/]+$/, '')).video = artifact;
    } else if (isFinal) {
      finals.push(artifact);
    } else {
      other.push(artifact);
    }
  }

  for (const scene of scenes.values()) {
    scene.shots.sort((left, right) => left.shot - right.shot);
    for (const shot of scene.shots) shot.keyframes.sort((left, right) => KEYFRAME_ORDER.indexOf(stem(left)) - KEYFRAME_ORDER.indexOf(stem(right)));
  }
  // The film with its sound first, then shorter paths first: the whole film before any part of it.
  finals.sort((left, right) => Number(stem(left).endsWith('_silent')) - Number(stem(right).endsWith('_silent')) || left.path.split('/').length - right.path.split('/').length || numeric(left.path, right.path));
  return {
    finals,
    characters: [...characters.entries()].map(([name, items]) => ({name, items: items.sort((left, right) => portraitRank(left) - portraitRank(right))})),
    scenes: [...scenes.values()].sort((left, right) => numeric(left.key, right.key)),
    other,
  };
}

/** The finished film to show and download, if the project has one yet. */
export function finalVideo(artifacts: Artifact[]): Artifact | undefined {
  const library = visualLibrary(artifacts);
  if (library.finals.length > 0) return library.finals[0];
  // A single-scene project may only have the scene's own film.
  const sceneVideos = library.scenes.flatMap((scene) => (scene.video ? [scene.video] : []));
  return sceneVideos.length === 1 ? sceneVideos[0] : undefined;
}

export function mediaUrl(artifact: Artifact): string {
  const separator = artifact.url.includes('?') ? '&' : '?';
  return `${artifact.url}${separator}updated=${encodeURIComponent(artifact.updatedAt)}`;
}

export function downloadUrl(artifact: Artifact): string {
  return `${mediaUrl(artifact)}&download=1`;
}

export type ExportScope = 'all' | 'visuals' | 'documents';

export function exportUrl(sessionId: string, scope: ExportScope): string {
  return `/api/export?session=${encodeURIComponent(sessionId)}&scope=${scope}`;
}

/** A short name for a file inside its group: "First frame", "Clip", "Front". */
export function visualLabel(artifact: Artifact): string {
  const name = stem(artifact);
  if (name === 'video') return 'Clip';
  if (name === 'final_video') return 'Final video';
  if (name === 'final_video_silent') return 'Final video (no voice)';
  const words = name.replace(/[_-]+/g, ' ').trim();
  return words.charAt(0).toUpperCase() + words.slice(1);
}
