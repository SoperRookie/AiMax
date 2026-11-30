import {readFile, readdir, stat} from 'node:fs/promises';
import path from 'node:path';

const TEXT_EXTENSIONS = new Set(['.txt', '.md', '.json', '.yaml', '.yml', '.log']);
const MAX_LISTED_FILES = 2000;
export const MAX_TEXT_BYTES = 1024 * 1024;

const CONTENT_TYPES = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.webp': 'image/webp',
  '.gif': 'image/gif',
  '.mp4': 'video/mp4',
  '.webm': 'video/webm',
  '.mov': 'video/quicktime',
  '.json': 'application/json; charset=utf-8',
  '.txt': 'text/plain; charset=utf-8',
  '.md': 'text/markdown; charset=utf-8',
};

export function contentType(filePath) {
  return CONTENT_TYPES[path.extname(filePath).toLowerCase()] ?? 'application/octet-stream';
}

export function isTextFile(filePath) {
  return TEXT_EXTENSIONS.has(path.extname(filePath).toLowerCase());
}

export function isSessionId(value) {
  return /^[A-Za-z0-9][A-Za-z0-9-]{0,95}$/.test(String(value || ''));
}

/** Absolute path of a project's folder. Throws unless the id is a plain session id. */
export function projectRoot(repoRoot, sessionId) {
  if (!isSessionId(sessionId)) throw new Error('Invalid project id');
  return path.resolve(repoRoot, '.working_dir', sessionId);
}

/** Resolve a path given relative to *root*; throws if it would leave *root*. */
export function resolveInside(root, relativePath) {
  const base = path.resolve(root);
  const candidate = path.resolve(base, String(relativePath || ''));
  if (candidate === base || !candidate.startsWith(`${base}${path.sep}`)) {
    throw new Error('Path escapes its root');
  }
  return candidate;
}

export async function listProjects(repoRoot) {
  let payload;
  try {
    payload = JSON.parse(await readFile(path.join(repoRoot, '.aimax', 'sessions.json'), 'utf8'));
  } catch {
    return [];
  }
  const projects = [];
  for (const record of Object.values(payload.sessions ?? {})) {
    const id = String(record?.session_id ?? '');
    if (!isSessionId(id)) continue;
    const files = await listFiles(projectRoot(repoRoot, id));
    projects.push({
      id,
      name: String(record.project_name || '') || id,
      idea: String(record.idea ?? ''),
      user_requirement: String(record.user_requirement ?? ''),
      style: String(record.style ?? ''),
      stage: String(record.stage ?? 'created'),
      created: String(record.created_at ?? ''),
      updated: String(record.updated_at ?? record.created_at ?? ''),
      has_video: files.some((file) => file.name === 'final_video.mp4'),
    });
  }
  return projects.sort((left, right) => right.updated.localeCompare(left.updated));
}

/** Every regular file under *root*, as {name, path, size, modified}; paths use forward slashes. */
export async function listFiles(root) {
  const files = [];

  async function walk(directory) {
    let entries;
    try {
      entries = await readdir(directory, {withFileTypes: true});
    } catch {
      return;
    }
    for (const entry of entries) {
      if (files.length >= MAX_LISTED_FILES || entry.name.startsWith('.')) continue;
      const absolute = path.join(directory, entry.name);
      if (entry.isDirectory()) {
        await walk(absolute);
      } else if (entry.isFile()) {
        const info = await stat(absolute);
        files.push({
          name: entry.name,
          path: path.relative(root, absolute).split(path.sep).join('/'),
          size: info.size,
          modified: info.mtime.toISOString(),
        });
      }
    }
  }

  await walk(root);
  return files;
}

export function projectStats(files) {
  const scenes = new Set();
  const shots = new Set();
  for (const file of files) {
    const scene = file.path.match(/(?:^|\/)(scene_\d+)\//);
    if (scene) scenes.add(file.path.slice(0, scene.index + scene[0].length));
    const shot = file.path.match(/^(.*\/shots\/\d+)\//);
    if (shot) shots.add(shot[1]);
  }
  const times = files.map((file) => Date.parse(file.modified)).filter(Number.isFinite);
  return {
    total_files: files.length,
    total_size: files.reduce((sum, file) => sum + file.size, 0),
    scenes: scenes.size,
    shots: shots.size,
    images: files.filter((file) => /\.(png|jpe?g|webp)$/i.test(file.name)).length,
    videos: files.filter((file) => /\.(mp4|webm|mov)$/i.test(file.name)).length,
    span_seconds: times.length ? Math.round((Math.max(...times) - Math.min(...times)) / 1000) : 0,
  };
}
