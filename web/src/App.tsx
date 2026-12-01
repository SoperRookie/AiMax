import {useCallback, useEffect, useMemo, useRef, useState} from 'react';
import {
  ArrowUp,
  BookOpen,
  Brain,
  Lightbulb,
  ScrollText,
  Braces,
  CircleStop,
  Clock3,
  FilePenLine,
  FileText,
  Film,
  Folder,
  FolderPlus,
  Files,
  Image as ImageIcon,
  Languages,
  Menu,
  Moon,
  PanelLeftClose,
  PanelLeftOpen,
  PanelRight,
  Plus,
  Save,
  Search,
  Settings,
  SlidersHorizontal,
  ListChecks,
  ListTodo,
  Terminal,
  Trash2,
  Sun,
  Wrench,
  X,
} from 'lucide-react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import {deleteSession, getAgentConfig, getAgentStatus, getArtifacts, getGenerationSettings, getHistory, getSessions, getTurn, saveAgentConfig, saveGenerationSettings, sendMessage, startAgent, stopAgent, subscribeToEvents, uploadWorkspaceFile} from './api';
import {ArtifactsView, StoryboardPanel} from './ArtifactViews';
import {MediaPreviewDialog} from './VisualLibraryView';
import {finalVideo} from './visualLibrary';
import {applyAgentEvent, appendLocalUser, composeAgentPrompt, createChatState, humanize} from './events';
import {CONTINUE_PROMPT, DEFAULT_GENERATION_SETTINGS, RENDER_PROMPT, MODES, flowSteps, nextAction, progressEntry, type FlowStepKey, type GenerationSettings, type ProgressEntry} from './flow';
import {FlowStepper, GenerationOptions, GenerationSettingsDialog, ModePicker, StageDetail} from './FlowViews';
import {LANG_STORAGE_KEY, LANGUAGES, resolveLang, setLang as applyLang, t, tl, type Lang} from './i18n';
import {matchingSlashCommands, shouldShowSlashCommands, type SlashCommandMatch} from './slashCommands';
import {applyTheme, resolveTheme, THEME_STORAGE_KEY, type Theme} from './theme';
import type {AgentConfig, AgentEvent, Artifact, ChatState, ConfigSection, Message, SessionSummary, Task, WorkspaceUpload} from './types';

const CONTEXT_TARGET = 160_000;

function initialLang(): Lang {
  let stored: string | null = null;
  try {
    stored = window.localStorage.getItem(LANG_STORAGE_KEY);
  } catch {
    // Local storage can be unavailable in hardened browser contexts.
  }
  return resolveLang(stored, window.navigator.language);
}

type WorkspaceView = 'workspace' | 'tasks' | 'artifacts' | 'settings';

export default function App() {
  const [sessions, setSessions] = useState<SessionSummary[]>([]);
  const [selectedSessionId, setSelectedSessionId] = useState('');
  const [chat, setChat] = useState<ChatState>(() => createChatState());
  const [artifacts, setArtifacts] = useState<Artifact[]>([]);
  const [workspaceView, setWorkspaceView] = useState<WorkspaceView>('workspace');
  // Projects whose agent process is up, and what each is doing; other projects keep working in the background.
  const [agentSessions, setAgentSessions] = useState<Set<string>>(() => new Set());
  const [tasks, setTasks] = useState<Task[]>([]);
  const [maxRunning, setMaxRunning] = useState(2);
  // What the tools of the task on screen have reported so far, and which step's details are open.
  const [progressLog, setProgressLog] = useState<ProgressEntry[]>([]);
  const [openStep, setOpenStep] = useState<FlowStepKey | null | 'auto'>('auto');
  const [filmOpen, setFilmOpen] = useState(false);
  const selectedRef = useRef('');
  const [sidebarOpen, setSidebarOpen] = useState(true);
  const [mobileSidebarOpen, setMobileSidebarOpen] = useState(false);
  const [storyboardPanelOpen, setStoryboardPanelOpen] = useState(false);
  const [storyboardCount, setStoryboardCount] = useState(0);
  const [theme, setTheme] = useState<Theme>(() => resolveTheme(document.documentElement.dataset.theme, false));
  const [lang, setLang] = useState<Lang>(initialLang);
  applyLang(lang);
  const [draft, setDraft] = useState('');
  const [workspaceUploads, setWorkspaceUploads] = useState<WorkspaceUpload[]>([]);
  const [uploadingFiles, setUploadingFiles] = useState(false);
  const [loadError, setLoadError] = useState('');
  const [newProjectOpen, setNewProjectOpen] = useState(false);
  const [newProjectName, setNewProjectName] = useState('');
  const [newProjectError, setNewProjectError] = useState('');
  const [creatingProject, setCreatingProject] = useState(false);
  const [newProjectSettings, setNewProjectSettings] = useState<GenerationSettings>(DEFAULT_GENERATION_SETTINGS);
  const [generation, setGeneration] = useState<GenerationSettings>(DEFAULT_GENERATION_SETTINGS);
  const [generationDraft, setGenerationDraft] = useState<GenerationSettings>(DEFAULT_GENERATION_SETTINGS);
  const [generationOpen, setGenerationOpen] = useState(false);
  const [generationSaving, setGenerationSaving] = useState(false);
  const [generationError, setGenerationError] = useState('');
  const [pendingDelete, setPendingDelete] = useState<SessionSummary>();
  const [deleting, setDeleting] = useState(false);
  const scrollRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  // Events up to this sequence number are already part of the loaded conversation.
  const appliedSeqRef = useRef(0);

  selectedRef.current = selectedSessionId;
  const agentReady = agentSessions.has(selectedSessionId);
  const selectedTask = tasks.find((task) => task.sessionId === selectedSessionId);
  const selectedSession = sessions.find((session) => session.sessionId === selectedSessionId);
  const slashMatches = useMemo(() => matchingSlashCommands(draft), [draft]);
  const showSlashCommands = shouldShowSlashCommands(draft, chat.busy);
  const runningRender = useMemo(
    () => [...chat.messages].reverse().find((message) => message.role === 'activity'
      && message.status === 'running'
      && (message.tool || '').toLowerCase().includes('render_video')),
    [chat.messages],
  );

  useEffect(() => {
    applyTheme(theme);
    try {
      window.localStorage.setItem(THEME_STORAGE_KEY, theme);
    } catch {
      // Theme still applies when persistence is unavailable.
    }
  }, [theme]);

  useEffect(() => {
    try {
      window.localStorage.setItem(LANG_STORAGE_KEY, lang);
    } catch {
      // Language still applies when persistence is unavailable.
    }
  }, [lang]);

  const refreshSessions = useCallback(async () => {
    const state = await getSessions();
    setSessions(state.sessions);
    return state;
  }, []);

  const refreshArtifacts = useCallback(async (sessionId: string) => {
    if (!sessionId) {
      setArtifacts([]);
      return;
    }
    const payload = await getArtifacts(sessionId);
    // A slow answer for a project the page has since left must not replace the current one's list.
    if (sessionId === selectedRef.current) setArtifacts(payload.artifacts);
  }, []);

  useEffect(() => subscribeToEvents((event) => {
    if (event.type === 'sessions_changed') {
      setSessions(event.sessions || []);
      return;
    }
    if (event.type === 'tasks') {
      setTasks(event.tasks || []);
      return;
    }
    if (event.type === 'bridge_status' && event.sessionId) {
      const sessionId = event.sessionId;
      const up = event.status === 'ready' || event.status === 'starting';
      setAgentSessions((current) => {
        if (current.has(sessionId) === up) return current;
        const next = new Set(current);
        if (up) next.add(sessionId);
        else next.delete(sessionId);
        return next;
      });
    }
    // Everything below is about the conversation on screen; background projects report through the task list.
    if (event.sessionId && event.sessionId !== selectedRef.current) return;
    if (event.type === 'session') {
      const sessionId = event.session?.active_session_id || event.session?.session?.session_id || '';
      if (sessionId) {
        // The agent moved this conversation to a new session (a new idea in an old project): follow it.
        setSelectedSessionId(sessionId);
        setAgentSessions((current) => new Set(current).add(sessionId));
        void refreshSessions();
        void refreshArtifacts(sessionId);
      }
    }
    if (event.seq && event.seq <= appliedSeqRef.current) return;
    const entry = progressEntry(event);
    if (entry) setProgressLog((current) => [...current.slice(-400), entry]);
    if (event.type === 'turn') setProgressLog([]);
    setChat((current) => applyAgentEvent(current, event));
  }, () => undefined), [refreshArtifacts, refreshSessions]);

  /** A project's conversation: finished turns from the history, plus the turn still running, if any. */
  const loadConversation = useCallback(async (sessionId: string) => {
    const [history, live] = await Promise.all([getHistory(sessionId), getTurn(sessionId).catch(() => null)]);
    let state = createChatState(history.messages);
    if (live && live.state !== 'idle') {
      state = appendLocalUser(state, live.text);
      for (const event of live.events) state = applyAgentEvent(state, event);
      state = {...state, busy: true};
    }
    if (sessionId === selectedRef.current) {
      setProgressLog(live ? live.events.map(progressEntry).filter((entry): entry is ProgressEntry => entry !== null) : []);
    }
    if (live) appliedSeqRef.current = live.seq;
    return state;
  }, []);

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      try {
        const state = await refreshSessions();
        if (cancelled || !state.activeSessionId) return;
        setSelectedSessionId(state.activeSessionId);
        selectedRef.current = state.activeSessionId;
        const [conversation, status] = await Promise.all([
          loadConversation(state.activeSessionId),
          getAgentStatus(),
          refreshArtifacts(state.activeSessionId),
        ]);
        if (!cancelled) {
          if (selectedRef.current === state.activeSessionId) setChat(conversation);
          setTasks(status.tasks);
          setMaxRunning(status.maxRunning);
          setAgentSessions(new Set(status.agents.map((agent) => agent.sessionId)));
        }
      } catch (error) {
        if (!cancelled) setLoadError(error instanceof Error ? error.message : String(error));
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [loadConversation, refreshArtifacts, refreshSessions]);

  useEffect(() => {
    if (!runningRender || !selectedSessionId) return;
    void refreshArtifacts(selectedSessionId);
    const interval = window.setInterval(() => void refreshArtifacts(selectedSessionId), 2_000);
    return () => {
      window.clearInterval(interval);
      void refreshArtifacts(selectedSessionId);
    };
  }, [refreshArtifacts, runningRender, selectedSessionId]);

  useEffect(() => {
    const element = scrollRef.current;
    if (!element) return;
    element.scrollTo({top: element.scrollHeight, behavior: chat.busy ? 'smooth' : 'auto'});
  }, [chat.messages, chat.busy]);

  useEffect(() => {
    const textarea = textareaRef.current;
    if (!textarea) return;
    textarea.style.height = '0px';
    textarea.style.height = `${Math.min(168, Math.max(28, textarea.scrollHeight))}px`;
  }, [draft]);

  useEffect(() => {
    setWorkspaceUploads([]);
    setOpenStep('auto');
    if (fileInputRef.current) fileInputRef.current.value = '';
  }, [selectedSessionId]);

  useEffect(() => {
    let cancelled = false;
    setGeneration(DEFAULT_GENERATION_SETTINGS);
    if (!selectedSessionId) return;
    getGenerationSettings(selectedSessionId)
      .then((payload) => {
        if (!cancelled) setGeneration(payload.settings);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [selectedSessionId]);

  const steps = useMemo(
    () => flowSteps({
      hasProject: Boolean(selectedSessionId),
      mode: generation.mode,
      hasConversation: chat.messages.length > 0,
      artifactPaths: artifacts.map((artifact) => artifact.path),
    }),
    [artifacts, chat.messages.length, generation.mode, selectedSessionId],
  );

  const runningStep = chat.busy && progressLog.length > 0 ? progressLog[progressLog.length - 1].step : null;
  // Left on automatic, the details follow whichever step is running.
  const shownStep = openStep === 'auto' ? runningStep : openStep;
  const film = useMemo(() => finalVideo(artifacts), [artifacts]);

  function openGenerationDialog() {
    setGenerationDraft(generation);
    setGenerationError('');
    setGenerationOpen(true);
  }

  async function saveGeneration() {
    if (!selectedSessionId || generationSaving) return;
    setGenerationSaving(true);
    setGenerationError('');
    try {
      const modeChanged = generationDraft.mode !== generation.mode;
      const payload = await saveGenerationSettings(selectedSessionId, generationDraft);
      setGeneration(payload.settings);
      setGenerationOpen(false);
      if (modeChanged && !draft.trim() && chat.messages.length === 0) fillDraft(t(MODES.find((item) => item.key === payload.settings.mode)?.prompt ?? ''));
    } catch (error) {
      setGenerationError(error instanceof Error ? error.message : String(error));
    } finally {
      setGenerationSaving(false);
    }
  }

  function fillDraft(text: string) {
    setWorkspaceView('workspace');
    setDraft(text);
    textareaRef.current?.focus();
  }

  async function openSession(sessionId: string) {
    if (!sessionId || sessionId === selectedSessionId) {
      setMobileSidebarOpen(false);
      return;
    }
    setLoadError('');
    setSelectedSessionId(sessionId);
    selectedRef.current = sessionId;
    setMobileSidebarOpen(false);
    setChat(createChatState());
    setArtifacts([]);
    try {
      await refreshArtifacts(sessionId);
      const conversation = await loadConversation(sessionId);
      if (selectedRef.current === sessionId) setChat(conversation);
    } catch (error) {
      setLoadError(error instanceof Error ? error.message : String(error));
    }
  }

  function openNewProjectDialog() {
    setNewProjectName('');
    setNewProjectSettings(DEFAULT_GENERATION_SETTINGS);
    setNewProjectError('');
    setNewProjectOpen(true);
  }

  async function newProject() {
    const projectName = newProjectName.trim();
    if (!projectName || !newProjectSettings.mode || creatingProject) return;
    setCreatingProject(true);
    setNewProjectError('');
    setLoadError('');
    setMobileSidebarOpen(false);
    try {
      const {sessionId} = await startAgent({newSession: true, projectName});
      setAgentSessions((current) => new Set(current).add(sessionId));
      await refreshSessions();
      setSelectedSessionId(sessionId);
      setChat(createChatState());
      setArtifacts([]);
      setWorkspaceView('workspace');
      const saved = await saveGenerationSettings(sessionId, newProjectSettings);
      setGeneration(saved.settings);
      setNewProjectOpen(false);
      setNewProjectName('');
      // The mode's opening line goes into the composer for the user to finish.
      setDraft(t(MODES.find((item) => item.key === newProjectSettings.mode)?.prompt ?? ''));
      textareaRef.current?.focus();
    } catch (error) {
      setNewProjectError(error instanceof Error ? error.message : String(error));
    } finally {
      setCreatingProject(false);
    }
  }

  async function submit() {
    const text = draft.trim();
    if (!text || chat.busy || uploadingFiles) return;
    setLoadError('');
    setDraft('');
    setChat((current) => appendLocalUser(current, text));
    try {
      // Starting is a no-op for a project whose agent is already up, including one working in the background.
      const {sessionId} = await startAgent(selectedSessionId ? {sessionId: selectedSessionId} : {newSession: true});
      setAgentSessions((current) => new Set(current).add(sessionId));
      if (sessionId !== selectedSessionId) {
        setSelectedSessionId(sessionId);
        selectedRef.current = sessionId;
        void refreshSessions();
      }
      const outbound = composeAgentPrompt(text, workspaceUploads.map((file) => file.path));
      await sendMessage(outbound, sessionId);
      setWorkspaceUploads([]);
    } catch (error) {
      const event: AgentEvent = {type: 'error', message: error instanceof Error ? error.message : String(error)};
      setChat((current) => applyAgentEvent(current, event));
    }
  }

  async function uploadFiles(files: FileList | null) {
    const sessionId = selectedSessionId;
    if (!files?.length) return;
    if (!sessionId) {
      setLoadError(t('Create or select a project before uploading files'));
      return;
    }
    setUploadingFiles(true);
    setLoadError('');
    let uploadedAny = false;
    try {
      for (const file of Array.from(files)) {
        const result = await uploadWorkspaceFile(sessionId, file);
        uploadedAny = true;
        setWorkspaceUploads((current) => [
          ...current.filter((item) => item.path !== result.file.path),
          result.file,
        ]);
      }
    } catch (error) {
      setLoadError(error instanceof Error ? error.message : String(error));
    } finally {
      if (fileInputRef.current) fileInputRef.current.value = '';
      if (uploadedAny) await refreshArtifacts(sessionId);
      setUploadingFiles(false);
      textareaRef.current?.focus();
    }
  }

  async function stop() {
    await stopAgent(selectedSessionId);
    setChat((current) => ({...current, busy: false}));
  }

  async function confirmDelete() {
    if (!pendingDelete || deleting) return;
    const sessionId = pendingDelete.sessionId;
    const deletingSelected = sessionId === selectedSessionId;
    setDeleting(true);
    setLoadError('');
    try {
      const state = await deleteSession(sessionId);
      setSessions(state.sessions);
      setPendingDelete(undefined);
      if (deletingSelected) {
        setSelectedSessionId('');
        setChat(createChatState());
        setArtifacts([]);
        if (state.activeSessionId) await openSession(state.activeSessionId);
      }
    } catch (error) {
      setLoadError(error instanceof Error ? error.message : String(error));
    } finally {
      setDeleting(false);
    }
  }

  const contextPercent = Math.min(100, Math.round((chat.promptTokens / CONTEXT_TARGET) * 100));
  // The index still says "planning" or "rendering" for work that was cut short.
  const interrupted = Boolean(selectedSession) && isWorkingStage(selectedSession?.stage || '') && !selectedTask && !chat.busy && !draft.trim();
  const queuedAhead = selectedTask?.state === 'queued' ? tasks.filter((task) => task.state === 'queued').findIndex((task) => task.sessionId === selectedSessionId) : -1;
  const hasConversation = chat.messages.length > 0;

  return (
    <div className="app-shell">
      <Sidebar
        open={sidebarOpen}
        mobileOpen={mobileSidebarOpen}
        sessions={sessions}
        selectedSessionId={selectedSessionId}
        activeView={workspaceView}
        theme={theme}
        tasks={tasks}
        onTasks={() => {
          setWorkspaceView('tasks');
          setMobileSidebarOpen(false);
        }}
        agentState={chat.busy ? 'busy' : agentReady ? 'ready' : 'offline'}
        onToggle={() => setSidebarOpen((value) => !value)}
        onMobileClose={() => setMobileSidebarOpen(false)}
        onNew={openNewProjectDialog}
        onSelect={(sessionId) => void openSession(sessionId)}
        onWorkspace={() => {
          setWorkspaceView('workspace');
          setMobileSidebarOpen(false);
        }}
        onArtifacts={() => {
          setWorkspaceView('artifacts');
          setMobileSidebarOpen(false);
        }}
        onSettings={() => {
          setWorkspaceView('settings');
          setMobileSidebarOpen(false);
        }}
        onDelete={setPendingDelete}
      />

      <main className="workspace-main">
        <header className="workspace-header">
          <div className="workspace-title-row">
            <button className="icon-button mobile-only" onClick={() => setMobileSidebarOpen(true)} aria-label={t('Open navigation')}>
              <Menu size={19} />
            </button>
            {!sidebarOpen && (
              <button className="icon-button desktop-only" onClick={() => setSidebarOpen(true)} aria-label={t('Open navigation')}>
                <PanelLeftOpen size={18} />
              </button>
            )}
            <div className="workspace-title-copy">
              <strong>
                {workspaceView === 'settings' ? t('Settings') : workspaceView === 'tasks' ? t('Tasks') : workspaceView === 'artifacts' ? t('Artifacts') : selectedSession ? sessionTitle(selectedSession) : t('New video')}
              </strong>
              {workspaceView === 'settings' && <span>configs/agent.local.yaml</span>}
              {workspaceView === 'artifacts' && selectedSession && <span>{sessionTitle(selectedSession)}</span>}
              {workspaceView === 'workspace' && selectedSession && (
                <span className={`stage-badge tone-${stageTone(shownStage(selectedSession, tasks))}`}>{stageLabel(shownStage(selectedSession, tasks))}</span>
              )}
            </div>
          </div>
          <div className="workspace-header-actions">
            <label className="icon-button lang-toggle" title={t('Switch language')}>
              <Languages size={16} />
              <select
                value={lang}
                onChange={(event) => setLang(event.target.value as Lang)}
                aria-label={t('Switch language')}
              >
                {LANGUAGES.map((language) => <option key={language.code} value={language.code}>{language.label}</option>)}
              </select>
            </label>
            <ThemeToggle theme={theme} onToggle={() => setTheme((current) => current === 'dark' ? 'light' : 'dark')} />
            {workspaceView === 'workspace' && selectedSessionId && (
              <button className="icon-button" onClick={openGenerationDialog} aria-label={t('Generation settings')} title={t('Generation settings')}>
                <SlidersHorizontal size={17} />
              </button>
            )}
            {workspaceView === 'workspace' && (
              <button
                className={`icon-button artifact-toggle ${storyboardPanelOpen ? 'is-active' : ''}`}
                onClick={() => setStoryboardPanelOpen((value) => !value)}
                aria-label={t('Toggle storyboard preview')}
                aria-pressed={storyboardPanelOpen}
                title={t('Storyboard')}
              >
                <PanelRight size={18} />
                {storyboardCount > 0 && <span className="count-badge">{storyboardCount}</span>}
              </button>
            )}
          </div>
        </header>

        {workspaceView === 'workspace' && (
          <FlowStepper
            steps={steps}
            openStep={shownStep}
            runningStep={runningStep}
            onToggleStep={(step) => setOpenStep(shownStep === step ? null : step)}
            action={chat.busy ? null : nextAction(steps, generation.mode, chat.messages.length > 0)}
            onAction={fillDraft}
            onWatch={film && !chat.busy ? () => setFilmOpen(true) : undefined}
            onOpenSettings={selectedSessionId ? openGenerationDialog : openNewProjectDialog}
          />
        )}

        {workspaceView === 'workspace' && shownStep && (
          <StageDetail
            step={steps.find((step) => step.key === shownStep) ?? steps[0]}
            artifactPaths={artifacts.map((artifact) => artifact.path)}
            artifacts={artifacts}
            log={progressLog}
            running={runningStep === shownStep}
            onOpenArtifacts={() => setWorkspaceView('artifacts')}
          />
        )}

        {workspaceView === 'workspace' ? (
          <div className="conversation" ref={scrollRef}>
            {!hasConversation ? (
              <EmptyState theme={theme} started={steps.some((step) => step.key === 'create' && step.status === 'done')} onPick={(text) => {
                setDraft(text);
                textareaRef.current?.focus();
              }} />
            ) : (
              <div className="message-stream">
                {chat.messages.map((message) => <MessageRow key={message.id} message={message} />)}
                {chat.busy && (queuedAhead >= 0 ? <QueuedRow ahead={queuedAhead} /> : <ThinkingRow messages={chat.messages} />)}
              </div>
            )}
          </div>
        ) : workspaceView === 'tasks' ? (
          <TasksView
            tasks={tasks}
            sessions={sessions}
            maxRunning={maxRunning}
            onOpen={(sessionId) => {
              setWorkspaceView('workspace');
              void openSession(sessionId);
            }}
            onStop={(sessionId) => void stopAgent(sessionId).then(() => {
              if (sessionId === selectedSessionId) setChat((current) => ({...current, busy: false}));
            })}
          />
        ) : workspaceView === 'artifacts' ? (
          <ArtifactsView session={selectedSession} artifacts={artifacts} />
        ) : (
          <SettingsView />
        )}

        {workspaceView === 'workspace' && <div className="composer-zone">
          {loadError && (
            <div className="inline-error" role="alert">
              <span>{loadError}</span>
              <button onClick={() => setLoadError('')} aria-label={t('Dismiss error')}><X size={15} /></button>
            </div>
          )}
          {interrupted && (
            <div className="inline-notice" role="status">
              <span>{t('This project was stopped partway. Everything generated so far is kept.')}</span>
              <button onClick={() => fillDraft(t(selectedSession?.stage === 'rendering' ? RENDER_PROMPT : CONTINUE_PROMPT))}>{t('Continue')}</button>
            </div>
          )}
          {showSlashCommands && <SlashCommandMenu matches={slashMatches} contextPercent={contextPercent} onSelect={(command) => {
            setDraft(command);
            textareaRef.current?.focus();
          }} />}
          <div className={`composer ${chat.busy ? 'is-busy' : ''}`}>
            <textarea
              ref={textareaRef}
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === 'Tab' && slashMatches[0]) {
                  event.preventDefault();
                  setDraft(slashMatches[0].name);
                  return;
                }
                if (event.key === 'Enter' && !event.shiftKey) {
                  event.preventDefault();
                  void submit();
                }
              }}
              placeholder={t('Describe what you want to make')}
              aria-label={t('Message AiMax')}
              disabled={chat.busy}
              rows={1}
            />
            {(workspaceUploads.length > 0 || uploadingFiles) && (
              <div className="composer-attachments" aria-live="polite">
                {workspaceUploads.map((file) => (
                  <span className="composer-attachment" key={file.path} title={file.path}>
                    <FileText size={13} />
                    <span>{file.name}</span>
                    <button
                      type="button"
                      onClick={() => setWorkspaceUploads((current) => current.filter((item) => item.path !== file.path))}
                      aria-label={t('Remove {name} from this message', {name: file.name})}
                    >
                      <X size={12} />
                    </button>
                  </span>
                ))}
                {uploadingFiles && <span className="composer-uploading">{t('Uploading…')}</span>}
              </div>
            )}
            <div className="composer-controls">
              <input
                ref={fileInputRef}
                className="composer-file-input"
                type="file"
                multiple
                onChange={(event) => void uploadFiles(event.currentTarget.files)}
                tabIndex={-1}
              />
              <button
                type="button"
                className="composer-add"
                onClick={() => fileInputRef.current?.click()}
                disabled={!selectedSessionId || uploadingFiles || chat.busy}
                aria-label={t('Upload files to workspace')}
                aria-busy={uploadingFiles}
                title={selectedSessionId ? t('Upload files to workspace') : t('Create or select a project first')}
              >
                <Plus size={20} />
              </button>
              <span className="composer-hint">
                {chat.busy ? t('Working…') : <><kbd>Enter</kbd> {t('to send')} · <kbd>Shift</kbd>+<kbd>Enter</kbd> {t('for a new line')} · <kbd>/</kbd> {t('for commands')}</>}
              </span>
              <div className="composer-spacer" />
              {chat.promptTokens > 0 && <span className="composer-context" title={t('Context window used')}>{t('{n}% context', {n: contextPercent})}</span>}
              {chat.busy ? (
                <button className="send-button stop" onClick={() => void stop()} aria-label={t('Stop generation')}><CircleStop size={18} /></button>
              ) : (
                <button className="send-button" onClick={() => void submit()} disabled={!draft.trim() || uploadingFiles} aria-label={t('Send message')}><ArrowUp size={19} /></button>
              )}
            </div>
          </div>
        </div>}
      </main>

      {filmOpen && film && <MediaPreviewDialog artifact={film} onClose={() => setFilmOpen(false)} />}
      <StoryboardPanel
        open={storyboardPanelOpen && workspaceView === 'workspace'}
        artifacts={artifacts}
        activeRenderStage={runningRender?.stage}
        onClose={() => setStoryboardPanelOpen(false)}
        onCountChange={setStoryboardCount}
      />
      <DeleteProjectDialog
        session={pendingDelete}
        deleting={deleting}
        onCancel={() => !deleting && setPendingDelete(undefined)}
        onConfirm={() => void confirmDelete()}
      />
      <GenerationSettingsDialog
        open={generationOpen}
        value={generationDraft}
        saving={generationSaving}
        error={generationError}
        onChange={setGenerationDraft}
        onCancel={() => setGenerationOpen(false)}
        onSave={() => void saveGeneration()}
      />
      <NewProjectDialog
        open={newProjectOpen}
        name={newProjectName}
        error={newProjectError}
        creating={creatingProject}
        settings={newProjectSettings}
        onSettingsChange={setNewProjectSettings}
        onNameChange={(value) => {
          setNewProjectName(value);
          setNewProjectError('');
        }}
        onCancel={() => {
          if (creatingProject) return;
          setNewProjectOpen(false);
          setNewProjectError('');
        }}
        onConfirm={() => void newProject()}
      />
    </div>
  );
}

const AGENT_STATE_LABELS = {
  ready: ['Agent ready', 'Waiting for your next message'],
  busy: ['Agent working', 'Running the current turn'],
  offline: ['Agent offline', 'Starts when you send a message'],
} as const;

function Sidebar({open, mobileOpen, sessions, selectedSessionId, activeView, theme, tasks, onTasks, agentState, onToggle, onMobileClose, onNew, onSelect, onWorkspace, onArtifacts, onSettings, onDelete}: {
  open: boolean;
  mobileOpen: boolean;
  sessions: SessionSummary[];
  selectedSessionId: string;
  activeView: WorkspaceView;
  theme: Theme;
  tasks: Task[];
  onTasks: () => void;
  agentState: keyof typeof AGENT_STATE_LABELS;
  onToggle: () => void;
  onMobileClose: () => void;
  onNew: () => void;
  onSelect: (sessionId: string) => void;
  onWorkspace: () => void;
  onArtifacts: () => void;
  onSettings: () => void;
  onDelete: (session: SessionSummary) => void;
}) {
  return (
    <>
      {mobileOpen && <button className="sidebar-scrim" onClick={onMobileClose} aria-label={t('Close navigation')} />}
      <aside className={`sidebar ${open ? 'is-open' : 'is-collapsed'} ${mobileOpen ? 'is-mobile-open' : ''}`}>
        <div className="sidebar-brand">
          <img className="brand-mark" src={theme === 'dark' ? '/aimax-light.svg' : '/aimax-dark.svg'} alt="" />
          <strong>AiMax</strong>
          <button className="icon-button sidebar-collapse desktop-only" onClick={onToggle} aria-label={t('Collapse navigation')}>
            <PanelLeftClose size={17} />
          </button>
          <button className="icon-button sidebar-collapse mobile-only" onClick={onMobileClose} aria-label={t('Close navigation')}><X size={18} /></button>
        </div>
        <button className="new-project-button" onClick={onNew}><Plus size={16} /><span>{t('New project')}</span></button>
        <nav className="primary-nav" aria-label={t('Primary navigation')}>
          <button className={activeView === 'workspace' ? 'is-active' : ''} onClick={onWorkspace}><Folder size={17} /><span>{t('Workspace')}</span></button>
          <button className={activeView === 'tasks' ? 'is-active' : ''} onClick={onTasks}>
            <ListTodo size={17} /><span>{t('Tasks')}</span>
            {tasks.length > 0 && <em className="nav-count">{tasks.length}</em>}
          </button>
          <button className={activeView === 'artifacts' ? 'is-active' : ''} onClick={onArtifacts}><Files size={17} /><span>{t('Artifacts')}</span></button>
          <button className={activeView === 'settings' ? 'is-active' : ''} onClick={onSettings}><Settings size={17} /><span>{t('Settings')}</span></button>
        </nav>
        <div className="session-section">
          <div className="section-label"><span>{t('Projects')}</span><span>{sessions.length}</span></div>
          <div className="session-list">
            {sessions.map((session) => (
              <div
                key={session.sessionId}
                className={`session-item ${session.sessionId === selectedSessionId ? 'is-selected' : ''}`}
              >
                <button className="session-open" onClick={() => onSelect(session.sessionId)}>
                  <i className={`stage-dot tone-${stageTone(shownStage(session, tasks))}`} aria-hidden="true" />
                  <span className="session-copy">
                    <strong>{sessionTitle(session)}</strong>
                    <small>{relativeTime(session.updatedAt)} · {stageLabel(shownStage(session, tasks))}</small>
                  </span>
                </button>
                <button className="session-delete" onClick={() => onDelete(session)} aria-label={t('Delete {name}', {name: sessionTitle(session)})} title={t('Delete project')}>
                  <Trash2 size={14} />
                </button>
              </div>
            ))}
            {sessions.length === 0 && <span className="empty-list">{t('No projects yet')}</span>}
          </div>
        </div>
        <div className={`sidebar-footer agent-${agentState}`} role="status">
          <i className="agent-light" aria-hidden="true" />
          <div><strong>{t(AGENT_STATE_LABELS[agentState][0])}</strong><small>{t(AGENT_STATE_LABELS[agentState][1])}</small></div>
        </div>
      </aside>
    </>
  );
}

const STARTERS = [
  {
    key: 'idea2video',
    icon: Lightbulb,
    title: 'Idea to video',
    detail: 'Start from one line. AiMax writes the story, script and storyboard.',
    prompt: 'Use the idea2video workflow. My idea: ',
  },
  {
    key: 'script2video',
    icon: ScrollText,
    title: 'Script to video',
    detail: 'Bring a finished script and go straight to characters and shots.',
    prompt: 'Use the script2video workflow. Here is my script:\n',
  },
  {
    key: 'novel2video',
    icon: BookOpen,
    title: 'Novel to video',
    detail: 'Upload a long text. AiMax extracts events and scenes to adapt.',
    prompt: 'Use the novel2video workflow with the novel I uploaded.',
  },
] as const;

function EmptyState({theme, started, onPick}: {theme: Theme; started: boolean; onPick: (prompt: string) => void}) {
  if (started) {
    // The project already has work on disk; offering the three starting points again would mislead.
    return (
      <section className="empty-state">
        <img className="empty-state-logo" src={theme === 'dark' ? '/aimax-light.svg' : '/aimax-dark.svg'} alt="AiMax" />
        <h1>{t('Pick up where you left off')}</h1>
        <p>{t('This project already has work in it. The steps above show how far it got; use the button at their end to continue, or open Artifacts to review it.')}</p>
      </section>
    );
  }
  return (
    <section className="empty-state">
      <img className="empty-state-logo" src={theme === 'dark' ? '/aimax-light.svg' : '/aimax-dark.svg'} alt="AiMax" />
      <h1>{t('What should we create?')}</h1>
      <p>{t('Pick a starting point, or describe your video below.')}</p>
      <div className="starter-grid">
        {STARTERS.map((starter) => (
          <button key={starter.key} className="starter-card" onClick={() => onPick(t(starter.prompt))}>
            <span className="starter-icon"><starter.icon size={17} /></span>
            <strong>{t(starter.title)}</strong>
            <small>{t(starter.detail)}</small>
            <code>{starter.key}</code>
          </button>
        ))}
      </div>
    </section>
  );
}

function ThemeToggle({theme, onToggle}: {theme: Theme; onToggle: () => void}) {
  const dark = theme === 'dark';
  return (
    <button
      type="button"
      className="icon-button theme-toggle"
      onClick={onToggle}
      aria-label={dark ? t('Use light mode') : t('Use dark mode')}
      aria-pressed={dark}
      title={dark ? t('Light mode') : t('Dark mode')}
    >
      {dark ? <Sun size={18} /> : <Moon size={18} />}
    </button>
  );
}

function MessageRow({message}: {message: Message}) {
  if (message.role === 'activity') return <ActivityRow message={message} />;
  return (
    <article className={`message-row role-${message.role}`}>
      <div className="message-body">
        <ReactMarkdown remarkPlugins={[remarkGfm]} components={{a: (props) => <a {...props} target="_blank" rel="noreferrer" />}}>
          {message.text}
        </ReactMarkdown>
      </div>
    </article>
  );
}

function ActivityRow({message}: {message: Message}) {
  const stage = message.stage ? humanize(message.stage) : '';
  const detail = tl(stage.toLowerCase() === message.text.toLowerCase() ? message.text : [stage, message.text].filter(Boolean).join(' · '));
  const toolKind = activityToolKind(message.tool);
  return (
    <div className={`activity-row status-${message.status || 'done'}`}>
      <span className={`activity-indicator tool-${toolKind}`}><ActivityToolIcon tool={message.tool} /></span>
      <div>
        <strong>{tl(humanize(message.tool || 'Workflow'))}</strong>
        <span>{detail}</span>
      </div>
    </div>
  );
}

function ActivityToolIcon({tool}: {tool?: string}) {
  const name = (tool || '').toLowerCase();
  const props = {size: 13, strokeWidth: 1.8};
  if (name.includes('narrative_planning') || name.includes('novel_planning')) return <FilePenLine {...props} />;
  if (name.includes('render_video')) return <Film {...props} />;
  if (name === 'view_image' || name.includes('image')) return <ImageIcon {...props} />;
  if (name === 'read_json' || name === 'write_json') return <Braces {...props} />;
  if (name === 'read_file' || name === 'write_file') return <FileText {...props} />;
  if (name === 'list_files' || name === 'glob_files') return <Folder {...props} />;
  if (name === 'search_text') return <Search {...props} />;
  if (name.startsWith('memory_')) return <Brain {...props} />;
  if (name.startsWith('todo_')) return <ListChecks {...props} />;
  if (name === 'run_shell') return <Terminal {...props} />;
  if (name === 'sleep') return <Clock3 {...props} />;
  return <Wrench {...props} />;
}

function activityToolKind(tool?: string) {
  const name = (tool || '').toLowerCase();
  if (name.includes('narrative_planning') || name.includes('novel_planning')) return 'planning';
  if (name.includes('render_video')) return 'render';
  if (name === 'view_image' || name.includes('image')) return 'image';
  if (name.startsWith('memory_')) return 'memory';
  if (name.startsWith('todo_')) return 'todo';
  if (name === 'run_shell') return 'shell';
  if (name === 'sleep') return 'time';
  return 'file';
}

function QueuedRow({ahead}: {ahead: number}) {
  return (
    <div className="thinking-row">
      <span className="thinking-mark"><i /><i /><i /></span>
      <span>{ahead > 0 ? t('Queued · {n} ahead in line', {n: ahead}) : t('Queued · starts when a running task finishes')}</span>
    </div>
  );
}

function TasksView({tasks, sessions, maxRunning, onOpen, onStop}: {
  tasks: Task[];
  sessions: SessionSummary[];
  maxRunning: number;
  onOpen: (sessionId: string) => void;
  onStop: (sessionId: string) => void;
}) {
  const running = tasks.filter((task) => task.state === 'running');
  const queued = tasks.filter((task) => task.state === 'queued');
  const row = (task: Task, position?: number) => {
    const session = sessions.find((item) => item.sessionId === task.sessionId);
    const detail = task.state === 'queued'
      ? t('Waiting · position {n}', {n: (position ?? 0) + 1})
      : tl([task.tool ? humanize(task.tool) : '', task.progress].filter(Boolean).join(' · ')) || t('AiMax is thinking');
    return (
      <li key={task.sessionId} className={`task-row is-${task.state}`}>
        <i className={`stage-dot tone-${task.state === 'running' ? 'active' : 'idle'}`} aria-hidden="true" />
        <div className="task-copy">
          <strong>{sessionTitle(session)}</strong>
          <span className="task-detail">{detail}</span>
          <small title={task.text}>{task.text}</small>
        </div>
        <span className="task-since">{relativeTime(task.since)}</span>
        <button onClick={() => onOpen(task.sessionId)}>{t('Open')}</button>
        <button className="danger" onClick={() => onStop(task.sessionId)}>{task.state === 'queued' ? t('Cancel') : t('Stop')}</button>
      </li>
    );
  };
  return (
    <section className="tasks-view">
      <p className="tasks-note">{t('Projects keep working in the background. Up to {n} tasks run at once; the rest wait in line.', {n: maxRunning})}</p>
      <h2>{t('Running')}<span>{running.length}</span></h2>
      {running.length ? <ul className="task-list">{running.map((task) => row(task))}</ul> : <p className="tasks-empty">{t('Nothing is running.')}</p>}
      <h2>{t('Queued')}<span>{queued.length}</span></h2>
      {queued.length ? <ul className="task-list">{queued.map((task, index) => row(task, index))}</ul> : <p className="tasks-empty">{t('Nothing is waiting.')}</p>}
    </section>
  );
}

function ThinkingRow({messages}: {messages: Message[]}) {
  const running = [...messages].reverse().find((message) => message.role === 'activity' && message.status === 'running');
  return (
    <div className="thinking-row">
      <span className="thinking-mark"><i /><i /><i /></span>
      <span>{running ? tl(`${humanize(running.tool || 'AiMax')} · ${running.text}`) : t('AiMax is thinking')}</span>
    </div>
  );
}

function SlashCommandMenu({matches, contextPercent, onSelect}: {matches: SlashCommandMatch[]; contextPercent: number; onSelect: (command: string) => void}) {
  return (
    <div className="slash-command-menu" role="listbox" aria-label={t('Slash commands')}>
      {matches.length > 0 ? matches.map((command) => (
        <button key={command.name} role="option" aria-selected="false" onMouseDown={(event) => event.preventDefault()} onClick={() => onSelect(command.name)}>
          <code><span><b>{command.matchedPrefix}</b><span>{command.unmatchedSuffix}</span></span>{command.name === '/compact' && <em>{contextPercent}%</em>}</code>
          <small>{t(command.description)}</small>
        </button>
      )) : <span className="slash-command-empty">{t('No matching commands')}</span>}
    </div>
  );
}

const CONFIG_SECTIONS: Array<{key: keyof AgentConfig['sections']; title: string; description: string}> = [
  {key: 'llm', title: 'Agent LLM', description: 'Planning, tool selection, and conversation'},
  {key: 'image', title: 'Image generation', description: 'Characters, keyframes, and shot frames'},
  {key: 'video', title: 'Video generation', description: 'Shot clips and final video'},
  {key: 'embedding', title: 'Embedding', description: 'Optional novel retrieval'},
  {key: 'reranker', title: 'Reranker', description: 'Optional novel retrieval ranking'},
];

function SettingsView() {
  const [config, setConfig] = useState<AgentConfig>();
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [status, setStatus] = useState('');

  useEffect(() => {
    let cancelled = false;
    void getAgentConfig()
      .then((payload) => !cancelled && setConfig(payload))
      .catch((error) => !cancelled && setStatus(error instanceof Error ? error.message : String(error)))
      .finally(() => !cancelled && setLoading(false));
    return () => { cancelled = true; };
  }, []);

  function update(section: keyof AgentConfig['sections'], field: keyof ConfigSection, value: string) {
    setStatus('');
    setConfig((current) => current ? {
      sections: {
        ...current.sections,
        [section]: {...current.sections[section], [field]: value},
      },
    } : current);
  }

  async function save() {
    if (!config || saving) return;
    setSaving(true);
    setStatus('');
    try {
      setConfig(await saveAgentConfig(config));
      setStatus('Saved');
    } catch (error) {
      setStatus(error instanceof Error ? error.message : String(error));
    } finally {
      setSaving(false);
    }
  }

  if (loading) return <div className="settings-loading">{t('Loading configuration…')}</div>;
  if (!config) return <div className="settings-loading is-error">{status || t('Configuration unavailable')}</div>;
  return (
    <section className="settings-view">
      <header>
        <div><span>{t('Local configuration')}</span><h1>{t('Settings')}</h1></div>
        <div className="settings-save-group">
          {status && <span className={status === 'Saved' ? 'is-saved' : 'is-error'}>{t(status)}</span>}
          <button className="settings-save" onClick={() => void save()} disabled={saving}>
            <Save size={15} />{saving ? t('Saving…') : t('Save')}
          </button>
        </div>
      </header>
      <div className="settings-sections">
        {CONFIG_SECTIONS.map((definition) => (
          <ConfigSectionEditor
            key={definition.key}
            definition={definition}
            value={config.sections[definition.key]}
            onChange={(field, value) => update(definition.key, field, value)}
          />
        ))}
      </div>
    </section>
  );
}

function ConfigSectionEditor({definition, value, onChange}: {
  definition: {title: string; description: string};
  value: ConfigSection;
  onChange: (field: keyof ConfigSection, value: string) => void;
}) {
  return (
    <section className="config-section">
      <header><h2>{t(definition.title)}</h2><p>{t(definition.description)}</p></header>
      <div className="config-fields">
        {value.model_provider !== undefined && (
          <label><span>{t('Model provider')}</span><input value={value.model_provider} onChange={(event) => onChange('model_provider', event.target.value)} /></label>
        )}
        <label><span>{t('Model')}</span><input value={value.model} onChange={(event) => onChange('model', event.target.value)} /></label>
        <label className="config-field-wide"><span>{t('Base URL')}</span><input value={value.base_url} onChange={(event) => onChange('base_url', event.target.value)} inputMode="url" /></label>
        <label className="config-field-wide">
          <span>{t('API key')} <i className={value.has_api_key ? 'is-configured' : ''}>{value.has_api_key ? t('Configured') : t('Not configured')}</i></span>
          <input type="password" value={value.api_key} onChange={(event) => onChange('api_key', event.target.value)} placeholder={value.has_api_key ? t('Leave blank to keep current key') : t('Enter API key')} autoComplete="off" />
        </label>
      </div>
    </section>
  );
}

function DeleteProjectDialog({session, deleting, onCancel, onConfirm}: {
  session?: SessionSummary;
  deleting: boolean;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  useEffect(() => {
    if (!session) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !deleting) onCancel();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [deleting, onCancel, session]);

  if (!session) return null;
  return (
    <div className="dialog-backdrop" role="presentation" onMouseDown={(event) => event.target === event.currentTarget && onCancel()}>
      <section className="delete-dialog" role="dialog" aria-modal="true" aria-labelledby="delete-project-title">
        <span className="dialog-icon"><Trash2 size={18} /></span>
        <div className="dialog-copy">
          <h2 id="delete-project-title">{t('Delete project?')}</h2>
          <p><strong>{sessionTitle(session)}</strong>{t(' and its generated files will be permanently removed.')}</p>
        </div>
        <div className="dialog-actions">
          <button onClick={onCancel} disabled={deleting} autoFocus>{t('Cancel')}</button>
          <button className="danger" onClick={onConfirm} disabled={deleting}>{deleting ? t('Deleting…') : t('Delete')}</button>
        </div>
      </section>
    </div>
  );
}

function NewProjectDialog({open, name, error, creating, settings, onSettingsChange, onNameChange, onCancel, onConfirm}: {
  open: boolean;
  name: string;
  error: string;
  creating: boolean;
  settings: GenerationSettings;
  onSettingsChange: (next: GenerationSettings) => void;
  onNameChange: (value: string) => void;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  useEffect(() => {
    if (!open) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !creating) onCancel();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [creating, onCancel, open]);

  if (!open) return null;
  return (
    <div className="dialog-backdrop" role="presentation" onMouseDown={(event) => event.target === event.currentTarget && onCancel()}>
      <form className="project-dialog is-wide" role="dialog" aria-modal="true" aria-labelledby="new-project-title" onSubmit={(event) => {
        event.preventDefault();
        onConfirm();
      }}>
        <span className="dialog-icon is-create"><FolderPlus size={18} /></span>
        <div className="dialog-copy">
          <h2 id="new-project-title">{t('Create a new project')}</h2>
          <p>{t('Name the project and choose how it starts. You then work it out with the agent.')}</p>
        </div>
        <label className="project-name-field">
          <span>{t('Project name')}</span>
          <input
            value={name}
            onChange={(event) => onNameChange(event.target.value)}
            placeholder={t('Untitled video')}
            maxLength={64}
            autoFocus
            disabled={creating}
          />
          {error && <small role="alert">{error}</small>}
        </label>
        <div className="dialog-section">
          <span className="dialog-section-label">{t('Mode')}</span>
          <ModePicker value={settings.mode} disabled={creating} onChange={(mode) => onSettingsChange({...settings, mode})} />
        </div>
        <details className="dialog-section dialog-advanced">
          <summary>{t('Advanced settings')}</summary>
          <GenerationOptions value={settings} disabled={creating} onChange={onSettingsChange} />
        </details>
        <div className="dialog-actions">
          <button type="button" onClick={onCancel} disabled={creating}>{t('Cancel')}</button>
          <button type="submit" className="primary" disabled={creating || !name.trim() || !settings.mode}>{creating ? t('Creating…') : t('Create')}</button>
        </div>
      </form>
    </div>
  );
}

function sessionTitle(session?: SessionSummary) {
  if (!session) return t('New video');
  if (session.projectName) return session.projectName;
  const source = session.idea || session.summary;
  if (source) return source.length > 38 ? `${source.slice(0, 38).trim()}…` : source;
  return session.sessionId.replace(/^\d{8}-\d{6}-?/, '') || t('Untitled video');
}

function isWorkingStage(stage: string) {
  return stage === 'rendering' || stage.endsWith('_planning');
}

/** The stage to show: a project with a task says so, and work that is no longer running reads as interrupted. */
function shownStage(session: SessionSummary, tasks: Task[]) {
  const task = tasks.find((item) => item.sessionId === session.sessionId);
  if (task?.state === 'queued') return 'queued';
  if (task) return isWorkingStage(session.stage) ? session.stage : 'working';
  return isWorkingStage(session.stage) ? 'interrupted' : session.stage;
}

function stageLabel(stage: string) {
  const labels: Record<string, string> = {
    interrupted: 'Interrupted',
    queued: 'Queued',
    working: 'Working',
    created: 'Created',
    narrative_planning: 'Planning',
    narrative_planned: 'Plan ready',
    novel_planning: 'Planning novel',
    novel_planned: 'Novel ready',
    rendering: 'Rendering',
    rendered: 'Rendered',
    error: 'Needs attention',
  };
  return tl(labels[stage] || humanize(stage || 'Created'));
}

function stageTone(stage: string) {
  if (stage === 'error') return 'error';
  if (stage === 'rendered') return 'done';
  if (stage === 'rendering' || stage === 'working' || stage.endsWith('_planning')) return 'active';
  if (stage.endsWith('_planned')) return 'ready';
  return 'idle';
}

function relativeTime(value: string) {
  const timestamp = Date.parse(value);
  if (!Number.isFinite(timestamp)) return t('Recently');
  const delta = Math.max(0, Date.now() - timestamp);
  const minutes = Math.floor(delta / 60_000);
  if (minutes < 1) return t('Now');
  if (minutes < 60) return t('{n}m', {n: minutes});
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return t('{n}h', {n: hours});
  return t('{n}d', {n: Math.floor(hours / 24)});
}
