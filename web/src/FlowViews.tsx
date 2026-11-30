import {useEffect} from 'react';
import {ArrowRight, BookOpen, Check, Lightbulb, ScrollText, SlidersHorizontal} from 'lucide-react';
import {
  DURATION_PRESETS,
  MAX_DURATION_SECONDS,
  MODES,
  SECONDS_PER_SHOT,
  durationSummary,
  type FlowStep,
  type GenerationSettings,
  type Mode,
} from './flow';
import {t} from './i18n';

const MODE_ICONS: Record<Mode, typeof Lightbulb> = {idea2video: Lightbulb, script2video: ScrollText, novel2video: BookOpen};

export function FlowStepper({steps, action, onAction, onOpenSettings}: {
  steps: FlowStep[];
  action: {label: string; prompt: string} | null;
  onAction: (prompt: string) => void;
  onOpenSettings: () => void;
}) {
  const current = steps.find((step) => step.status === 'current');
  return (
    <nav className="flow-bar" aria-label={t('Project flow')}>
      <ol className="flow-steps">
        {steps.map((step, index) => (
          <li key={step.key} className={`flow-step is-${step.status}`} aria-current={step.status === 'current' ? 'step' : undefined}>
            <span className="flow-step-mark">{step.status === 'done' ? <Check size={12} /> : index + 1}</span>
            <span className="flow-step-label">{t(step.label)}</span>
          </li>
        ))}
      </ol>
      {current?.key === 'mode' ? (
        <button className="flow-action" onClick={onOpenSettings}>{t('Choose mode')}<ArrowRight size={14} /></button>
      ) : action ? (
        <button className="flow-action" onClick={() => onAction(t(action.prompt))}>{t(action.label)}<ArrowRight size={14} /></button>
      ) : null}
    </nav>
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
