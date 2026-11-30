// AiMax web UI. Talks to web/server.mjs; see that file for the API.

const $ = (id) => document.getElementById(id);
const PHASES = ['故事创作', '角色设计', '分镜规划', '视频生成', '语音合成'];
const SECONDS_PER_SHOT = 5;
// Measured on the local ComfyUI setup: a keyframe plus a five-second clip.
const RENDER_MINUTES_PER_SHOT = 4;
const EXAMPLE = {
  idea:
    '胖橘（一只圆滚滚、性格憨厚的橘猫）和虎哥（一只勇敢机智的小老虎）是一对好朋友。' +
    '他们在一片充满未知的森林里探险，要护送一颗重要的橡果回家。' +
    '途中胖橘被藤蔓缠住，虎哥研究着一张古老的地图，最终两人靠合作与智慧克服了困难。',
  requirement: '面向全年龄段。',
  style: '生动、温暖、充满童趣的探险风格',
};

const state = {
  project: '', // id of the project shown in the side panels; '' means a new one
  projects: [],
  files: [],
  logs: [],
  logsPaused: false,
  logSource: null,
  running: false,
  openDirs: new Set(),
  lastFileCount: -1,
  chat: {messages: [], busy: false, agentProject: null, turn: 0},
};

// -- small helpers ---------------------------------------------------------

function el(tag, attributes = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attributes)) {
    if (key === 'class') node.className = value;
    else if (key === 'text') node.textContent = value;
    else if (key.startsWith('on')) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value);
  }
  node.append(...children);
  return node;
}

function icon(name, className = '') {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  if (className) svg.setAttribute('class', className);
  const use = document.createElementNS('http://www.w3.org/2000/svg', 'use');
  use.setAttribute('href', `#i-${name}`);
  svg.append(use);
  return svg;
}

function emptyState(iconName, title, detail) {
  return el('div', {class: 'empty'}, icon(iconName), el('span', {text: title}), el('small', {text: detail}));
}

async function api(path, options) {
  const response = await fetch(path, options);
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(payload.error || `请求失败（${response.status}）`);
  return payload;
}

function fileUrl(path, download = false) {
  const query = new URLSearchParams({project: state.project, path});
  if (download) query.set('download', '1');
  return `/api/file?${query}`;
}

function formatSize(bytes) {
  if (!bytes) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB'];
  const index = Math.min(units.length - 1, Math.floor(Math.log(bytes) / Math.log(1024)));
  return `${(bytes / 1024 ** index).toFixed(index ? 1 : 0)} ${units[index]}`;
}

function formatDuration(seconds) {
  const s = Math.max(0, Math.round(seconds));
  if (s < 60) return `${s} 秒`;
  if (s < 3600) return `${Math.floor(s / 60)} 分 ${s % 60} 秒`;
  return `${Math.floor(s / 3600)} 时 ${Math.floor((s % 3600) / 60)} 分`;
}

function setStatus(stateName, text) {
  $('status').dataset.state = stateName;
  $('statusText').textContent = text;
}

// -- projects --------------------------------------------------------------

async function loadProjects() {
  const list = $('projectList');
  try {
    state.projects = (await api('/api/projects')).projects;
  } catch (error) {
    list.replaceChildren(emptyState('inbox', '加载失败', error.message));
    return;
  }
  if (!state.projects.length) {
    list.replaceChildren(emptyState('inbox', '暂无历史项目', '开始创建第一个项目'));
    return;
  }
  list.replaceChildren(
    ...state.projects.map((project) => {
      const isRunning = state.running && project.id === state.project;
      const tag = project.has_video ? ['done', '已完成'] : isRunning ? ['running', '生成中'] : ['', '未完成'];
      return el(
        'button',
        {
          class: `project${project.id === state.project ? ' active' : ''}`,
          type: 'button',
          title: project.idea || project.name,
          onclick: () => selectProject(project.id),
        },
        el('span', {class: 'project-name', text: project.name}),
        el('span', {class: `tag ${tag[0]}`, text: tag[1]}),
        el('span', {class: 'project-date', text: project.updated ? new Date(project.updated).toLocaleString() : ''}),
      );
    }),
  );
  renderCurrentProject();
}

function renderCurrentProject() {
  const project = state.projects.find((item) => item.id === state.project);
  $('currentProjectName').textContent = project ? project.name : '新项目';
  $('currentProjectHint').textContent = state.running
    ? '正在生成，进度见右侧和生成日志'
    : project
    ? project.has_video
      ? '已完成，再次生成会沿用已有产物'
      : '未完成，点击“继续生成”接着跑'
    : '填写创意后点击“开始生成”';
  $('projectName').disabled = Boolean(project);
  if (!state.running) $('generateBtn').querySelector('span').textContent = project ? '继续生成' : '开始生成';
}

async function selectProject(id, {fillForm = true} = {}) {
  state.project = id;
  state.openDirs.clear();
  state.lastFileCount = -1;
  const project = state.projects.find((item) => item.id === id);
  if (project && fillForm) {
    $('idea').value = project.idea;
    $('requirement').value = project.user_requirement;
    $('style').value = project.style;
    updateIdeaCount();
  }
  for (const node of document.querySelectorAll('.project')) node.classList.remove('active');
  await loadProjects();
  await loadFiles();
  await loadChatHistory();
  if (!state.running) setStatus('idle', project ? `已选择项目：${project.name}` : '就绪');
}

function startNewProject() {
  if (state.running) return;
  state.project = '';
  state.files = [];
  $('projectName').value = '';
  renderCurrentProject();
  loadProjects();
  renderFiles();
  renderStats({total_files: 0, total_size: 0, scenes: 0, shots: 0});
  renderPreview();
  renderLibrary();
  state.chat.messages = [];
  renderChat();
  renderTimeline(-1);
  setStatus('idle', '就绪');
  $('projectName').focus();
}

// -- files, stats, preview ---------------------------------------------------

async function loadFiles() {
  if (!state.project) {
    state.files = [];
    renderFiles();
    renderPreview();
    renderLibrary();
    return;
  }
  let payload;
  try {
    payload = await api(`/api/files?project=${encodeURIComponent(state.project)}`);
  } catch (error) {
    $('fileTree').replaceChildren(emptyState('folder', '加载失败', error.message));
    return;
  }
  state.files = payload.files;
  renderStats(payload.stats);
  // Re-rendering resets scroll position, so skip it when nothing was added.
  if (payload.files.length !== state.lastFileCount) {
    state.lastFileCount = payload.files.length;
    renderFiles();
    renderPreview();
    renderLibrary();
  }
}

function renderStats(stats) {
  $('statFiles').textContent = stats.total_files;
  $('statSize').textContent = formatSize(stats.total_size);
  $('statScenes').textContent = stats.scenes;
  $('statShots').textContent = stats.shots;
}

function buildTree(files) {
  const root = {name: '', path: '', children: new Map(), file: null};
  for (const file of files) {
    let node = root;
    const parts = file.path.split('/');
    parts.forEach((part, index) => {
      if (!node.children.has(part)) {
        node.children.set(part, {name: part, path: parts.slice(0, index + 1).join('/'), children: new Map(), file: null});
      }
      node = node.children.get(part);
    });
    node.file = file;
  }
  return root;
}

function fileIcon(name) {
  if (/\.(png|jpe?g|webp|gif)$/i.test(name)) return 'image';
  if (/\.(mp4|webm|mov)$/i.test(name)) return 'video';
  return 'file';
}

function renderTreeLevel(node) {
  const children = [...node.children.values()].sort((a, b) => {
    if (Boolean(a.file) !== Boolean(b.file)) return a.file ? 1 : -1;
    return a.name.localeCompare(b.name, 'zh-CN', {numeric: true});
  });
  return children.map((child) => {
    if (child.file) {
      return el(
        'button',
        {class: 'tree-row', type: 'button', title: child.path, onclick: () => openFile(child.file)},
        icon(fileIcon(child.name)),
        el('span', {class: 'tree-name', text: child.name}),
        el('span', {class: 'tree-size', text: formatSize(child.file.size)}),
      );
    }
    const container = el('div', {class: `tree-dir${state.openDirs.has(child.path) ? ' open' : ''}`});
    const row = el(
      'button',
      {
        class: 'tree-row',
        type: 'button',
        onclick: () => {
          const open = container.classList.toggle('open');
          if (open) state.openDirs.add(child.path);
          else state.openDirs.delete(child.path);
        },
      },
      icon('chevron', 'chevron'),
      icon('folder'),
      el('span', {class: 'tree-name', text: child.name}),
    );
    container.append(row, el('div', {class: 'tree-children'}, ...renderTreeLevel(child)));
    return container;
  });
}

function renderFiles() {
  const tree = $('fileTree');
  if (!state.project) {
    tree.replaceChildren(emptyState('folder', '选择项目查看文件', '生成的文件会显示在这里'));
  } else if (!state.files.length) {
    tree.replaceChildren(emptyState('folder', '目录为空', '开始生成后，文件会显示在这里'));
  } else {
    tree.replaceChildren(...renderTreeLevel(buildTree(state.files)));
  }
}

function renderPreview() {
  const player = $('player');
  const videos = state.files.filter((file) => /\.mp4$/i.test(file.name));
  const video = videos.find((file) => file.name === 'final_video.mp4') || videos.sort((a, b) => b.modified.localeCompare(a.modified))[0];
  if (!video) {
    player.replaceChildren(
      emptyState('video', state.project ? '暂无视频' : '等待视频生成', state.project ? '生成完成后在这里播放' : '视频生成后将在这里播放'),
    );
    return;
  }
  const current = player.querySelector('video');
  const source = `${fileUrl(video.path)}&v=${encodeURIComponent(video.modified)}`;
  if (current?.dataset.source === source) return;
  const element = el('video', {controls: '', preload: 'metadata', src: source, title: video.path});
  element.dataset.source = source;
  player.replaceChildren(element);
}

async function openFile(file) {
  const kind = fileIcon(file.name);
  const body = $('modalBody');
  $('modalName').textContent = file.name;
  $('modalSize').textContent = formatSize(file.size);
  $('modalDownload').href = fileUrl(file.path, true);
  $('modalDownload').setAttribute('download', file.name);
  if (kind === 'image') {
    body.replaceChildren(el('img', {src: fileUrl(file.path), alt: file.name}));
  } else if (kind === 'video') {
    body.replaceChildren(el('video', {controls: '', autoplay: '', src: fileUrl(file.path)}));
  } else {
    body.replaceChildren(el('pre', {text: '加载中…'}));
    try {
      const query = new URLSearchParams({project: state.project, path: file.path});
      let {content} = await api(`/api/text?${query}`);
      if (file.name.endsWith('.json')) {
        try {
          content = JSON.stringify(JSON.parse(content), null, 2);
        } catch {
          // Show it as it is.
        }
      }
      body.replaceChildren(el('pre', {text: content}));
    } catch (error) {
      body.replaceChildren(el('pre', {text: `无法预览：${error.message}`}));
    }
  }
  $('fileModal').hidden = false;
}

function closeModal() {
  $('fileModal').hidden = true;
  $('modalBody').replaceChildren();
}

// -- logs --------------------------------------------------------------------

function connectLogs() {
  state.logSource?.close();
  state.logs = [];
  renderLogs();
  // EventSource reconnects by itself and tells the server what it already has.
  state.logSource = new EventSource('/api/logs');
  state.logSource.onmessage = (event) => {
    const entry = JSON.parse(event.data);
    if (state.logs.some((item) => item.id === entry.id)) return;
    state.logs.push(entry);
    if (!state.logsPaused) appendLog(entry);
    updateLogCount();
  };
}

function logLine(entry) {
  return el(
    'div',
    {class: `log-line ${entry.level}`},
    el('time', {text: new Date(entry.time).toLocaleTimeString()}),
    el('span', {text: entry.text}),
  );
}

function logVisible(entry) {
  const filter = $('logFilter').value;
  return filter === 'all' || entry.level === filter;
}

function appendLog(entry) {
  if (!logVisible(entry)) return;
  const view = $('logView');
  view.querySelector('.empty')?.remove();
  view.append(logLine(entry));
  if ($('autoScroll').checked) view.scrollTop = view.scrollHeight;
}

function renderLogs() {
  const view = $('logView');
  const visible = state.logs.filter(logVisible);
  if (!visible.length) {
    view.replaceChildren(emptyState('terminal', '等待生成日志', '开始生成后，日志会实时显示在这里'));
  } else {
    view.replaceChildren(...visible.map(logLine));
    if ($('autoScroll').checked) view.scrollTop = view.scrollHeight;
  }
  updateLogCount();
}

function updateLogCount() {
  $('logCount').textContent = state.logs.length;
  $('logStats').textContent = `共 ${state.logs.length} 条日志`;
}

function logsAsText() {
  return state.logs.map((entry) => `[${new Date(entry.time).toLocaleString()}] [${entry.level}] ${entry.text}`).join('\n');
}

// -- library -----------------------------------------------------------------

const LIBRARY_GROUPS = [
  ['成片', (file) => /(^|\/)final_video\.mp4$/.test(file.path) && !/scene_\d+\//.test(file.path)],
  ['视频片段', (file) => /\.(mp4|webm|mov)$/i.test(file.name)],
  ['角色', (file) => /character_portraits\//.test(file.path) && fileIcon(file.name) === 'image'],
  ['关键帧与图像', (file) => fileIcon(file.name) === 'image'],
  ['文档', (file) => /\.(txt|md|json)$/i.test(file.name) && !/^render_/.test(file.name)],
];

function libraryTile(file) {
  const kind = fileIcon(file.name);
  const media = el('div', {class: 'tile-media'});
  if (kind === 'image') media.append(el('img', {src: fileUrl(file.path), alt: '', loading: 'lazy'}));
  else if (kind === 'video') media.append(el('video', {src: `${fileUrl(file.path)}#t=0.1`, preload: 'metadata', muted: ''}));
  else media.append(icon('file'));
  const folder = file.path.split('/').slice(0, -1).join(' / ');
  return el(
    'button',
    {class: 'tile', type: 'button', title: file.path, onclick: () => openFile(file)},
    media,
    el('div', {class: 'tile-label'}, el('span', {text: file.name}), el('small', {text: folder || formatSize(file.size)})),
  );
}

function renderLibrary() {
  const library = $('library');
  const remaining = [...state.files].sort((a, b) => a.path.localeCompare(b.path, 'zh-CN', {numeric: true}));
  const sections = [];
  let shown = 0;
  for (const [title, matches] of LIBRARY_GROUPS) {
    const files = [];
    for (let index = remaining.length - 1; index >= 0; index -= 1) {
      if (matches(remaining[index])) files.unshift(...remaining.splice(index, 1));
    }
    if (!files.length) continue;
    shown += files.length;
    sections.push(
      el('section', {}, el('h3', {}, el('span', {text: title}), el('span', {class: 'muted', text: `${files.length}`})), el('div', {class: 'tiles'}, ...files.map(libraryTile))),
    );
  }
  $('libraryCount').textContent = shown;
  if (!sections.length) {
    library.replaceChildren(emptyState('image', state.project ? '还没有产物' : '选择项目查看产物', '故事、角色、分镜、关键帧和视频会汇总在这里'));
  } else {
    library.replaceChildren(...sections);
  }
}

// -- chat --------------------------------------------------------------------

function chatMessage(message) {
  if (message.role === 'activity') {
    return el('div', {class: `msg activity ${message.status || ''}`}, el('b', {text: message.tool || 'tool'}), el('span', {text: message.text || ''}));
  }
  return el('div', {class: `msg ${message.role}`, text: message.text});
}

function renderChat() {
  const view = $('chatView');
  const {messages, busy} = state.chat;
  if (!messages.length) {
    view.replaceChildren(emptyState('chat', '和智能体对话', '它可以陪你打磨创意、规划分镜、修改已有产物，也可以在你确认后开始渲染'));
  } else {
    view.replaceChildren(...messages.map(chatMessage));
    view.scrollTop = view.scrollHeight;
  }
  $('chatStopBtn').hidden = !busy;
  $('chatSendBtn').disabled = busy;
}

async function loadChatHistory() {
  state.chat.messages = [];
  if (state.project) {
    try {
      state.chat.messages = (await api(`/api/chat/history?project=${encodeURIComponent(state.project)}`)).messages;
    } catch {
      // An unreadable history just means the pane starts empty.
    }
  }
  renderChat();
}

function latestRunning(tool) {
  for (let index = state.chat.messages.length - 1; index >= 0; index -= 1) {
    const message = state.chat.messages[index];
    if (message.role === 'activity' && message.tool === tool && message.status === 'running') return message;
  }
  return null;
}

function applyChatEvent(event) {
  const chat = state.chat;
  switch (event.type) {
    case 'bridge_status':
      if (event.status === 'ready' && event.project !== undefined) chat.agentProject = event.project;
      if (event.status === 'idle') chat.agentProject = null;
      if (event.status === 'stopped' || event.status === 'error') {
        chat.agentProject = null;
        chat.busy = false;
        for (const message of chat.messages) {
          if (message.role === 'activity' && message.status === 'running') Object.assign(message, {status: 'error', text: '已中断'});
        }
      }
      break;
    case 'session':
      // A new project gets its id from the agent.
      if (event.project) {
        chat.agentProject = event.project;
        if (event.project !== state.project) {
          state.project = event.project;
          loadProjects();
        }
      }
      return;
    case 'turn':
      chat.busy = true;
      chat.turn += 1;
      break;
    case 'token': {
      const last = chat.messages[chat.messages.length - 1];
      if (last?.role === 'assistant' && last.turn === chat.turn) last.text += event.delta || '';
      else chat.messages.push({role: 'assistant', text: event.delta || '', turn: chat.turn});
      break;
    }
    case 'tool_start':
      chat.messages.push({role: 'activity', tool: event.tool?.name || event.tool?.requested_name || 'tool', status: 'running', text: '开始'});
      break;
    case 'tool_progress': {
      const tool = event.tool?.name || event.tool?.requested_name || 'tool';
      const text = event.progress?.message || event.progress?.stage || '进行中';
      const running = latestRunning(tool);
      if (running) running.text = text;
      else chat.messages.push({role: 'activity', tool, status: 'running', text});
      break;
    }
    case 'tool_result': {
      const tool = event.tool_result?.name || 'tool';
      const ok = event.tool_result?.ok !== false;
      const update = {status: ok ? 'done' : 'error', text: ok ? '完成' : String(event.tool_result?.content || '失败').replace(/\s+/g, ' ').slice(0, 280)};
      const running = latestRunning(tool);
      if (running) Object.assign(running, update);
      else chat.messages.push({role: 'activity', tool, ...update});
      loadFiles();
      break;
    }
    case 'error':
      chat.busy = false;
      chat.messages.push({role: 'error', text: event.message || '智能体出错'});
      break;
    case 'done': {
      const last = chat.messages[chat.messages.length - 1];
      if (event.assistant && !(last?.role === 'assistant' && last.turn === chat.turn)) {
        chat.messages.push({role: 'assistant', text: event.assistant, turn: chat.turn});
      }
      chat.busy = false;
      loadProjects();
      loadFiles();
      break;
    }
    default:
      return;
  }
  renderChat();
}

function connectChat() {
  const source = new EventSource('/api/chat/events');
  source.onmessage = (event) => applyChatEvent(JSON.parse(event.data));
}

async function sendChat() {
  const input = $('chatInput');
  const text = input.value.trim();
  const chat = state.chat;
  if (!text || chat.busy) return;
  input.value = '';
  chat.messages.push({role: 'user', text});
  chat.busy = true;
  renderChat();
  try {
    // The agent serves one project at a time; (re)start it when the page moved to another.
    if (chat.agentProject === null || chat.agentProject !== state.project) {
      await api('/api/chat/start', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({project: state.project, project_name: $('projectName').value.trim()}),
      });
      chat.agentProject = state.project;
    }
    await api('/api/chat/message', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({text})});
  } catch (error) {
    chat.busy = false;
    chat.messages.push({role: 'error', text: `发送失败：${error.message}`});
    renderChat();
  }
}

async function stopChat() {
  try {
    await api('/api/chat/stop', {method: 'POST'});
  } catch (error) {
    state.chat.messages.push({role: 'error', text: error.message});
    renderChat();
  }
}

/** The slider holds the length in seconds (0 = automatic); the buttons are shortcuts that set it. */
function updateDuration(event) {
  const slider = $('durationSeconds');
  const picked = event?.target.closest?.('#duration button');
  if (picked) slider.value = Number(picked.dataset.minutes) * 60;
  const seconds = Number(slider.value);
  for (const button of $('duration').children) {
    const active = Number(button.dataset.minutes) * 60 === seconds;
    button.classList.toggle('active', active);
    button.setAttribute('aria-checked', String(active));
  }
  if (!seconds) {
    $('durationValue').textContent = '自动';
    $('durationHint').textContent = '长度由“用户要求”里写的场景和镜头数量决定';
    return;
  }
  const clock = seconds < 60 ? '' : `（${Math.floor(seconds / 60)} 分${seconds % 60 ? ` ${seconds % 60} 秒` : '钟'}）`;
  $('durationValue').textContent = `${seconds} 秒${clock}`;
  const shots = Math.ceil(seconds / SECONDS_PER_SHOT);
  const hours = (shots * RENDER_MINUTES_PER_SHOT) / 60;
  const estimate = hours < 1 ? `${Math.round(hours * 60)} 分钟` : `${hours.toFixed(1)} 小时`;
  $('durationHint').textContent = `约 ${shots} 个镜头；本地渲染预计 ${estimate}，中途可以停止，之后继续生成`;
}

// -- job ---------------------------------------------------------------------

function renderTimeline(phase, failed = false, finished = false) {
  [...$('timeline').children].forEach((item, index) => {
    item.className = '';
    if (finished || index < phase) item.classList.add('done');
    else if (index === phase) item.classList.add(failed ? 'failed' : 'current');
  });
}

function setRunning(running) {
  state.running = running;
  const button = $('generateBtn');
  button.disabled = running;
  button.replaceChildren(running ? el('span', {class: 'spin'}) : icon('play'), el('span', {text: running ? '生成中…' : '开始生成'}));
  $('stopBtn').hidden = !running;
  $('newProjectBtn').disabled = running;
  if (!running) renderCurrentProject();
}

async function generate() {
  const idea = $('idea').value.trim();
  if (!idea) {
    setStatus('error', '请先输入创意描述');
    $('idea').focus();
    return;
  }
  setRunning(true);
  setStatus('running', '正在启动任务…');
  switchTab('logs');
  try {
    const result = await api('/api/generate', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({
        idea,
        user_requirement: $('requirement').value.trim(),
        style: $('style').value.trim(),
        project: state.project,
        project_name: $('projectName').value.trim(),
        duration_seconds: Number($('durationSeconds').value),
        enhance_images: $('enhanceImages').checked,
        voice: $('enableVoice').checked,
      }),
    });
    state.project = result.project;
    connectLogs();
    await loadProjects();
    await pollTask();
  } catch (error) {
    setRunning(false);
    setStatus('error', `启动失败：${error.message}`);
  }
}

async function stop() {
  $('stopBtn').disabled = true;
  try {
    await api('/api/stop', {method: 'POST'});
  } catch (error) {
    setStatus('error', error.message);
  }
  $('stopBtn').disabled = false;
}

/** Reflect the server's job state in the page. Called on load and every two seconds. */
async function pollTask() {
  if (pollTask.busy) return;
  pollTask.busy = true;
  try {
    await refreshTask();
  } finally {
    pollTask.busy = false;
  }
}

async function refreshTask() {
  let task;
  try {
    task = await api('/api/task_status');
  } catch {
    setStatus('error', '无法连接服务');
    return;
  }
  const wasRunning = state.running;
  if (task.running) {
    if (!wasRunning) {
      // The page was reloaded, or opened in another tab, while a job was running.
      setRunning(true);
      connectLogs();
      if (task.project && task.project !== state.project) await selectProject(task.project);
    } else if (task.project && task.project !== state.project) {
      state.project = task.project;
      await loadProjects();
    }
    setStatus('running', `${PHASES[task.phase]}中…`);
    $('taskText').textContent = `${PHASES[task.phase]}${task.stage ? ` · ${task.stage}` : ''}`;
    $('taskBar').style.width = `${Math.min(96, 10 + task.phase * 22)}%`;
    $('taskElapsed').textContent = `已用时 ${formatDuration(task.elapsed_seconds)}`;
    renderTimeline(task.phase);
    await loadFiles();
    return;
  }
  if (wasRunning) {
    setRunning(false);
    await loadProjects();
    await loadFiles();
    if (task.status === 'succeeded') switchTab('creative');
  }
  if (task.status === 'idle' || (task.project && task.project !== state.project)) return;
  $('taskElapsed').textContent = task.elapsed_seconds ? `用时 ${formatDuration(task.elapsed_seconds)}` : '';
  if (task.status === 'succeeded') {
    setStatus('done', '生成完成');
    $('taskText').textContent = '生成完成';
    $('taskBar').style.width = '100%';
    renderTimeline(0, false, true);
  } else if (task.status === 'stopped') {
    setStatus('idle', '任务已停止');
    $('taskText').textContent = `已在“${PHASES[task.phase]}”阶段停止`;
    renderTimeline(task.phase, true);
  } else {
    setStatus('error', '生成失败，详情见生成日志');
    $('taskText').textContent = `“${PHASES[task.phase]}”阶段失败`;
    renderTimeline(task.phase, true);
  }
}

// -- page --------------------------------------------------------------------

function switchTab(name) {
  for (const tab of document.querySelectorAll('.tab')) tab.classList.toggle('active', tab.dataset.tab === name);
  for (const pane of document.querySelectorAll('.tab-pane')) pane.classList.toggle('active', pane.id === `tab-${name}`);
}

function updateIdeaCount() {
  $('ideaCount').textContent = `${$('idea').value.length} 字`;
}

async function updateSystem() {
  try {
    const info = await api('/api/system');
    const percent = (value) => (value === null || value === undefined ? '--' : `${value}%`);
    $('sysBrain').textContent = info.brain;
    $('sysCpu').textContent = percent(info.cpu);
    $('sysMemory').textContent = percent(info.memory);
    $('sysDisk').textContent = percent(info.disk);
  } catch {
    // The status poll already reports a lost connection.
  }
}

function flash(button, text) {
  const label = button.querySelector('span');
  const original = label.textContent;
  label.textContent = text;
  setTimeout(() => {
    label.textContent = original;
  }, 1200);
}

function bindEvents() {
  for (const tab of document.querySelectorAll('.tab')) tab.addEventListener('click', () => switchTab(tab.dataset.tab));
  $('idea').addEventListener('input', updateIdeaCount);
  $('stylePresets').addEventListener('click', (event) => {
    const style = event.target.dataset?.style;
    if (style) $('style').value = style;
  });
  $('exampleBtn').addEventListener('click', () => {
    $('idea').value = EXAMPLE.idea;
    $('requirement').value = EXAMPLE.requirement;
    $('style').value = EXAMPLE.style;
    updateIdeaCount();
  });
  $('clearBtn').addEventListener('click', () => {
    for (const id of ['idea', 'requirement', 'style']) $(id).value = '';
    updateIdeaCount();
  });
  $('duration').addEventListener('click', updateDuration);
  $('durationSeconds').addEventListener('input', updateDuration);
  $('chatSendBtn').addEventListener('click', sendChat);
  $('chatStopBtn').addEventListener('click', stopChat);
  $('chatInput').addEventListener('keydown', (event) => {
    if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      sendChat();
    }
  });
  $('generateBtn').addEventListener('click', generate);
  $('stopBtn').addEventListener('click', stop);
  $('newProjectBtn').addEventListener('click', startNewProject);
  $('refreshProjectsBtn').addEventListener('click', loadProjects);
  $('refreshFilesBtn').addEventListener('click', () => {
    state.lastFileCount = -1;
    loadFiles();
  });
  $('refreshPreviewBtn').addEventListener('click', () => {
    $('player').replaceChildren();
    state.lastFileCount = -1;
    loadFiles();
  });
  $('fullscreenBtn').addEventListener('click', () => $('player').querySelector('video')?.requestFullscreen());

  $('clearLogsBtn').addEventListener('click', () => {
    state.logs = [];
    renderLogs();
  });
  $('pauseLogsBtn').addEventListener('click', () => {
    state.logsPaused = !state.logsPaused;
    $('pauseLogsBtn').replaceChildren(icon(state.logsPaused ? 'play' : 'pause'), el('span', {text: state.logsPaused ? '继续' : '暂停'}));
    if (!state.logsPaused) renderLogs();
  });
  $('exportLogsBtn').addEventListener('click', () => {
    const link = el('a', {href: URL.createObjectURL(new Blob([logsAsText()], {type: 'text/plain'})), download: `aimax-${state.project || 'logs'}.log`});
    link.click();
    URL.revokeObjectURL(link.href);
  });
  $('copyLogsBtn').addEventListener('click', async () => {
    await navigator.clipboard.writeText(logsAsText());
    flash($('copyLogsBtn'), '已复制');
  });
  $('logFilter').addEventListener('change', renderLogs);

  $('modalCloseBtn').addEventListener('click', closeModal);
  $('fileModal').addEventListener('click', (event) => {
    if (event.target === $('fileModal')) closeModal();
  });
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && !$('fileModal').hidden) closeModal();
  });
}

async function init() {
  bindEvents();
  $('requirement').value = EXAMPLE.requirement;
  updateIdeaCount();
  renderFiles();
  renderPreview();
  renderLogs();
  renderLibrary();
  renderChat();
  updateDuration();
  connectChat();
  renderTimeline(-1);
  await loadProjects();
  await pollTask();
  updateSystem();
  setInterval(pollTask, 2000);
  setInterval(updateSystem, 5000);
  setInterval(() => {
    $('clock').textContent = new Date().toLocaleTimeString();
  }, 1000);
}

init();
