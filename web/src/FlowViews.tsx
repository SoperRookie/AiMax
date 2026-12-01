import {useEffect, useMemo, useState} from 'react';
import {ArrowRight, BookOpen, Check, ChevronDown, CircleDashed, Lightbulb, LoaderCircle, Play, ScrollText, SlidersHorizontal} from 'lucide-react';
import {
  DURATION_PRESETS,
  MAX_DURATION_SECONDS,
  MODES,
  SECONDS_PER_SHOT,
  durationSummary,
  shotScenes,
  stageItems,
  type FlowStep,
  type FlowStepKey,
  type GenerationSettings,
  type ProgressEntry,
  type ShotScene,
  type Mode,
} from './flow';
import {getJsonArtifact} from './api';
import {t, tl} from './i18n';
import type {Artifact} from './types';
import {FinalVideoCard} from './VisualLibraryView';
import {finalVideo} from './visualLibrary';

const MODE_ICONS: Record<Mode, typeof Lightbulb> = {idea2video: Lightbulb, script2video: ScrollText, novel2video: BookOpen};

export function FlowStepper({steps, openStep, runningStep, action, onWatch, onToggleStep, onAction, onOpenSettings}: {
  steps: FlowStep[];
  openStep: FlowStepKey | null;
  runningStep: FlowStepKey | null;
  action: {label: string; prompt: string} | null;
  onWatch?: () => void;
  onToggleStep: (step: FlowStepKey) => void;
  onAction: (prompt: string) => void;
  onOpenSettings: () => void;
}) {
  const current = steps.find((step) => step.status === 'current');
  return (
    <nav className="flow-bar" aria-label={t('Project flow')}>
      <ol className="flow-steps">
        {steps.map((step, index) => (
          <li key={step.key} className={`flow-step is-${step.status} ${runningStep === step.key ? 'is-running' : ''}`} aria-current={step.status === 'current' ? 'step' : undefined}>
            <button
              type="button"
              className={openStep === step.key ? 'is-open' : ''}
              onClick={() => onToggleStep(step.key)}
              aria-expanded={openStep === step.key}
              title={t('Show what this step consists of')}
            >
              <span className="flow-step-mark">
                {runningStep === step.key ? <LoaderCircle size={12} className="spin" /> : step.status === 'done' ? <Check size={12} /> : index + 1}
              </span>
              <span className="flow-step-label">{t(step.label)}</span>
              <ChevronDown size={12} className="flow-step-caret" />
            </button>
          </li>
        ))}
      </ol>
      {current?.key === 'mode' ? (
        <button className="flow-action" onClick={onOpenSettings}>{t('Choose mode')}<ArrowRight size={14} /></button>
      ) : action ? (
        <button className="flow-action" onClick={() => onAction(t(action.prompt))}>{t(action.label)}<ArrowRight size={14} /></button>
      ) : onWatch ? (
        <button className="flow-action" onClick={onWatch}><Play size={14} />{t('Watch the final video')}</button>
      ) : null}
    </nav>
  );
}

/** What one step is made of, how far each part has got, and the running record of the work on it. */
/** The storyboard as a director's shot list: per scene, shot size and camera, picture, dialogue and sound. */
export function ShotList({artifacts}: {artifacts: Artifact[]}) {
  const storyboards = useMemo(() => artifacts.filter((artifact) => /(^|\/)storyboard\.json$/.test(artifact.path)), [artifacts]);
  // Reload only when a storyboard or its environment design changes, not on every artifact refresh.
  const stamp = storyboards.map((artifact) => `${artifact.path}@${artifact.updatedAt}`).join('|')
    + artifacts.filter((artifact) => /(^|\/)environment_design\.json$/.test(artifact.path)).map((artifact) => `${artifact.path}@${artifact.updatedAt}`).join('|');
  const [scenes, setScenes] = useState<ShotScene[]>([]);
  useEffect(() => {
    let cancelled = false;
    void Promise.all(storyboards.map(async (artifact) => {
      const folder = artifact.path.replace(/storyboard\.json$/, '');
      const design = artifacts.find((candidate) => candidate.path === `${folder}environment_design.json`);
      const [storyboard, environment] = await Promise.all([
        getJsonArtifact(artifact).catch(() => null),
        design ? getJsonArtifact(design).catch(() => null) : null,
      ]);
      return {path: artifact.path, storyboard, environment};
    })).then((sources) => {
      if (!cancelled) setScenes(shotScenes(sources));
    });
    return () => {
      cancelled = true;
    };
  }, [stamp]);
  if (scenes.length === 0) return null;
  return (
    <div className="shot-list" aria-label={t('Shot list')}>
      {scenes.map((scene) => (
        <table key={scene.path}>
          <caption>
            {scene.scene === null ? t('Scene') : t('Scene {n}', {n: scene.scene})}
            {scene.title && `${t(': ')}${scene.title}`}
          </caption>
          <thead>
            <tr><th>#</th><th>{t('Shot / camera')}</th><th>{t('Picture')}</th><th>{t('Dialogue / sound')}</th></tr>
          </thead>
          <tbody>
            {scene.rows.map((row) => (
              <tr key={row.number}>
                <td>{row.number}</td>
                <td>{row.shotType || '—'}</td>
                <td>{row.summary || '—'}</td>
                <td>{row.sound || '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ))}
    </div>
  );
}

export function StageDetail({step, artifactPaths, artifacts, log, running, onOpenArtifacts}: {
  step: FlowStep;
  artifactPaths: string[];
  artifacts: Artifact[];
  log: ProgressEntry[];
  running: boolean;
  onOpenArtifacts: () => void;
}) {
  const items = stageItems(step.key, artifactPaths);
  const entries = log.filter((entry) => entry.step === step.key);
  const latest = entries[entries.length - 1];
  const film = step.key === 'video' ? finalVideo(artifacts) : undefined;
  return (
    <section className="stage-detail" aria-label={t(step.label)}>
      <header>
        <strong>{t(step.label)}</strong>
        <span className={`stage-detail-state is-${running ? 'running' : step.status}`}>
          {running ? t('Running') : step.status === 'done' ? t('Done') : step.status === 'current' ? t('Up next') : t('Not started')}
        </span>
        {items.length > 0 && <button onClick={onOpenArtifacts}>{t('View artifacts')}</button>}
      </header>
      {items.length > 0 ? (
        <ul className="stage-items">
          {items.map((item) => (
            <li key={item.label} className={item.done ? 'is-done' : ''}>
              {item.done ? <Check size={13} /> : <CircleDashed size={13} />}
              <span>{t(item.label)}</span>
              {item.total !== undefined ? <em>{item.count} / {item.total}</em> : item.count ? <em>{item.count}</em> : null}
            </li>
          ))}
        </ul>
      ) : (
        <p className="stage-empty">{step.key === 'project' ? t('The project exists.') : t('Set in the generation settings.')}</p>
      )}
      {step.key === 'storyboard' && <ShotList artifacts={artifacts} />}
      {step.key === 'video' && film && <FinalVideoCard artifact={film} compact />}
      {running && latest && <p className="stage-now"><LoaderCircle size={13} className="spin" />{tl(latest.message)}</p>}
      {entries.length > 0 && (
        <ol className="stage-log" aria-label={t('Activity')}>
          {entries.slice(-60).map((entry, index) => (
            <li key={`${entry.at}-${index}`} className={entry.failed ? 'is-failed' : ''}>
              <time>{new Date(entry.at).toLocaleTimeString()}</time>
              <span>{tl(entry.message)}</span>
            </li>
          ))}
        </ol>
      )}
      {entries.length === 0 && items.length > 0 && <p className="stage-empty">{t('Nothing has run for this step in the current task.')}</p>}
    </section>
  );
}

export function ModePicker({value, disabled, onChange}: {value: string; disabled?: boolean; onChange: (mode: Mode) => void}) {
  return (
    <div className="mode-grid" role="radiogroup" aria-label={t('Mode')}>
      {MODES.map((mode) => {
        const Icon = MODE_ICONS[mode.key];
        return (
          <button
            key={mode.key}
            type="button"
            role="radio"
            aria-checked={value === mode.key}
            className={`mode-card ${value === mode.key ? 'is-selected' : ''}`}
            onClick={() => onChange(mode.key)}
            disabled={disabled}
          >
            <span className="starter-icon"><Icon size={16} /></span>
            <strong>{t(mode.title)}</strong>
            <small>{t(mode.detail)}</small>
          </button>
        );
      })}
    </div>
  );
}

function formatDuration(seconds: number) {
  if (!seconds) return t('Automatic');
  if (seconds < 60) return t('{n} s', {n: seconds});
  return seconds % 60 ? t('{n} s ({m} min {s} s)', {n: seconds, m: Math.floor(seconds / 60), s: seconds % 60}) : t('{n} s ({m} min)', {n: seconds, m: seconds / 60});
}

function formatRenderTime(minutes: number) {
  return minutes < 60 ? t('{n} min', {n: minutes}) : t('{n} h', {n: (minutes / 60).toFixed(1)});
}

export function GenerationOptions({value, disabled, onChange}: {
  value: GenerationSettings;
  disabled?: boolean;
  onChange: (next: GenerationSettings) => void;
}) {
  const seconds = value.duration_seconds;
  const summary = durationSummary(seconds);
  return (
    <div className="generation-options">
      <div className="option-row">
        <span className="option-label">{t('Video length')}</span>
        <div className="segmented" role="radiogroup" aria-label={t('Video length')}>
          {DURATION_PRESETS.map((preset) => (
            <button
              key={preset}
              type="button"
              role="radio"
              aria-checked={seconds === preset}
              className={seconds === preset ? 'is-selected' : ''}
              onClick={() => onChange({...value, duration_seconds: preset})}
              disabled={disabled}
            >
              {preset ? t('{n} min', {n: preset / 60}) : t('Automatic')}
            </button>
          ))}
        </div>
      </div>
      <div className="option-row">
        <input
          className="duration-slider"
          type="range"
          min={0}
          max={MAX_DURATION_SECONDS}
          step={SECONDS_PER_SHOT}
          value={seconds}
          onChange={(event) => onChange({...value, duration_seconds: Number(event.target.value)})}
          aria-label={t('Video length in seconds')}
          disabled={disabled}
        />
        <strong className="duration-value">{formatDuration(seconds)}</strong>
      </div>
      <p className="option-hint">
        {seconds
          ? t('About {shots} shots; a local render takes roughly {time}. You can stop and continue later.', {shots: summary.shots, time: formatRenderTime(summary.renderMinutes)})
          : t('Length follows the scenes and shots you agree on with the agent.')}
      </p>
      <label className="option-check" title={t('Runs a second pass on every image for crisper detail; images take about twice as long.')}>
        <input type="checkbox" checked={value.enhance_images} onChange={(event) => onChange({...value, enhance_images: event.target.checked})} disabled={disabled} />
        <span>{t('Image enhancement')}</span>
        <small>{t('Sharper keyframes, about twice the image time')}</small>
      </label>
      <label className="option-check" title={t('Speaks the dialogue in the script with the system voice and mixes it into the final video.')}>
        <input type="checkbox" checked={value.voice} onChange={(event) => onChange({...value, voice: event.target.checked})} disabled={disabled} />
        <span>{t('Voice synthesis')}</span>
        <small>{t('Reads the dialogue into the final video')}</small>
      </label>
    </div>
  );
}

export function GenerationSettingsDialog({open, value, saving, error, onChange, onCancel, onSave}: {
  open: boolean;
  value: GenerationSettings;
  saving: boolean;
  error: string;
  onChange: (next: GenerationSettings) => void;
  onCancel: () => void;
  onSave: () => void;
}) {
  useEffect(() => {
    if (!open) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !saving) onCancel();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [onCancel, open, saving]);

  if (!open) return null;
  return (
    <div className="dialog-backdrop" role="presentation" onMouseDown={(event) => event.target === event.currentTarget && !saving && onCancel()}>
      <form className="project-dialog is-wide" role="dialog" aria-modal="true" aria-labelledby="generation-settings-title" onSubmit={(event) => {
        event.preventDefault();
        onSave();
      }}>
        <span className="dialog-icon is-create"><SlidersHorizontal size={18} /></span>
        <div className="dialog-copy">
          <h2 id="generation-settings-title">{t('Generation settings')}</h2>
          <p>{t('These apply to this project. Length is used when planning; the rest when rendering.')}</p>
        </div>
        <div className="dialog-section">
          <span className="dialog-section-label">{t('Mode')}</span>
          <ModePicker value={value.mode} disabled={saving} onChange={(mode) => onChange({...value, mode})} />
        </div>
        <div className="dialog-section">
          <span className="dialog-section-label">{t('Advanced settings')}</span>
          <GenerationOptions value={value} disabled={saving} onChange={onChange} />
        </div>
        {error && <small className="dialog-error" role="alert">{error}</small>}
        <div className="dialog-actions">
          <button type="button" onClick={onCancel} disabled={saving}>{t('Cancel')}</button>
          <button type="submit" className="primary" disabled={saving}>{saving ? t('Saving…') : t('Save')}</button>
        </div>
      </form>
    </div>
  );
}
