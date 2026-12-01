import {useEffect, useMemo, useState} from 'react';
import {ChevronDown, Download, Film, Image as ImageIcon, PackageOpen, Play, Video, X} from 'lucide-react';
import {t, tl} from './i18n';
import type {Artifact} from './types';
import {downloadUrl, exportUrl, mediaUrl, visualLabel, visualLibrary, type ExportScope, type VisualScene} from './visualLibrary';

function formatBytes(bytes: number) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function sceneTitle(scene: VisualScene) {
  const parts = [];
  if (scene.event !== null) parts.push(t('Event {n}', {n: scene.event}));
  parts.push(scene.scene === null ? t('Shots') : t('Scene {n}', {n: scene.scene}));
  return parts.join(' · ');
}

/** Download the project's files as one archive: everything, only the visuals, or only the text plans. */
export function ExportMenu({sessionId, hasVisuals, hasDocuments}: {sessionId: string; hasVisuals: boolean; hasDocuments: boolean}) {
  const options: {scope: ExportScope; label: string; detail: string; enabled: boolean}[] = [
    {scope: 'all', label: 'Everything', detail: 'Plans, images, clips, audio and the final video', enabled: hasVisuals || hasDocuments},
    {scope: 'visuals', label: 'Visuals only', detail: 'Images, clips, audio and the final video', enabled: hasVisuals},
    {scope: 'documents', label: 'Documents only', detail: 'Story, script, design and shot list', enabled: hasDocuments},
  ];
  return (
    <details className="export-menu">
      <summary><PackageOpen size={15} />{t('Export')}<ChevronDown size={13} /></summary>
      <div className="export-menu-list" role="menu">
        {options.map((option) => option.enabled ? (
          <a key={option.scope} role="menuitem" href={exportUrl(sessionId, option.scope)} download onClick={(event) => event.currentTarget.closest('details')?.removeAttribute('open')}>
            <strong>{t(option.label)}<em>ZIP</em></strong>
            <small>{t(option.detail)}</small>
          </a>
        ) : (
          <span key={option.scope} className="is-disabled" role="menuitem" aria-disabled="true">
            <strong>{t(option.label)}</strong>
            <small>{t('Nothing to export yet')}</small>
          </span>
        ))}
      </div>
    </details>
  );
}

/** The finished film, playable in place, with its download. */
export function FinalVideoCard({artifact, compact}: {artifact: Artifact; compact?: boolean}) {
  return (
    <figure className={`final-video ${compact ? 'is-compact' : ''}`}>
      <video key={mediaUrl(artifact)} src={mediaUrl(artifact)} controls playsInline preload="metadata" />
      <figcaption>
        <span><strong>{t(visualLabel(artifact))}</strong><small>{formatBytes(artifact.size)}</small></span>
        <a className="download-button" href={downloadUrl(artifact)} download={artifact.name}><Download size={14} />{t('Download')}</a>
      </figcaption>
    </figure>
  );
}

function Tile({artifact, label, onPreview}: {artifact: Artifact; label?: string; onPreview: (artifact: Artifact) => void}) {
  const name = label ?? tl(visualLabel(artifact));
  return (
    <article className="visual-tile">
      <button className="render-media" onClick={() => onPreview(artifact)} aria-label={t('Preview {name}', {name})}>
        {artifact.kind === 'image'
          ? <img src={mediaUrl(artifact)} alt={name} loading="lazy" />
          : <video src={mediaUrl(artifact)} muted playsInline preload="metadata" />}
        <i>{artifact.kind === 'video' ? <Play size={14} /> : <ImageIcon size={14} />}</i>
      </button>
      <span className="visual-tile-copy">
        <strong>{name}</strong>
        <a href={downloadUrl(artifact)} download={artifact.name} aria-label={t('Download {name}', {name})} title={t('Download')}><Download size={13} /></a>
      </span>
    </article>
  );
}

/** A project's images and videos, sorted into the finished film, characters, and each scene's shots. */
export function VisualLibraryView({artifacts, onPreview}: {artifacts: Artifact[]; onPreview: (artifact: Artifact) => void}) {
  const library = useMemo(() => visualLibrary(artifacts), [artifacts]);
  const [showWorking, setShowWorking] = useState(false);
  const workingCount = library.scenes.reduce((sum, scene) => sum + scene.shots.reduce((inner, shot) => inner + shot.working.length, 0), 0);
  const empty = library.finals.length === 0 && library.characters.length === 0 && library.scenes.length === 0 && library.other.length === 0;
  if (empty) {
    return (
      <section className="artifact-visuals">
        <div className="renders-empty">
          <Film size={24} />
          <strong>{t('No visual artifacts yet')}</strong>
          <span>{t('Images and videos appear here during rendering')}</span>
        </div>
      </section>
    );
  }
  return (
    <section className="artifact-visuals visual-library">
      {library.finals.length > 0 && (
        <section className="visual-group">
          <header><h2><Video size={15} />{t('Final video')}</h2></header>
          <div className="final-video-row">
            {library.finals.map((artifact) => <FinalVideoCard key={artifact.path} artifact={artifact} />)}
          </div>
        </section>
      )}

      {library.characters.length > 0 && (
        <section className="visual-group">
          <header><h2>{t('Characters')}</h2><span>{library.characters.length}</span></header>
          {library.characters.map((character) => (
            <div key={character.name} className="visual-row">
              <h3>{character.name}</h3>
              <div className="visual-tiles">
                {character.items.map((artifact) => <Tile key={artifact.path} artifact={artifact} onPreview={onPreview} />)}
              </div>
            </div>
          ))}
        </section>
      )}

      {library.scenes.map((scene) => (
        <section key={scene.key} className="visual-group">
          <header>
            <h2>{sceneTitle(scene)}</h2>
            <span>{scene.shots.length === 1 ? t('1 shot') : t('{n} shots', {n: scene.shots.length})}</span>
            {scene.video && (
              <button className="scene-video-button" onClick={() => onPreview(scene.video as Artifact)}><Play size={13} />{t('Play this scene')}</button>
            )}
          </header>
          {scene.shots.map((shot) => {
            const items = [...shot.keyframes, ...(shot.clip ? [shot.clip] : []), ...(showWorking ? shot.working : [])];
            return (
              <div key={shot.shot} className="visual-row">
                <h3>{t('Shot {n}', {n: shot.shot})}</h3>
                {items.length > 0 ? (
                  <div className="visual-tiles">
                    {items.map((artifact) => <Tile key={artifact.path} artifact={artifact} onPreview={onPreview} />)}
                  </div>
                ) : (
                  <p className="visual-row-empty">{t('Only working files so far')}</p>
                )}
              </div>
            );
          })}
        </section>
      ))}

      {library.other.length > 0 && (
        <section className="visual-group">
          <header><h2>{t('Other files')}</h2><span>{library.other.length}</span></header>
          <div className="visual-tiles">
            {library.other.map((artifact) => <Tile key={artifact.path} artifact={artifact} onPreview={onPreview} />)}
          </div>
        </section>
      )}

      {workingCount > 0 && (
        <label className="working-toggle">
          <input type="checkbox" checked={showWorking} onChange={(event) => setShowWorking(event.target.checked)} />
          {t('Show working files ({n})', {n: workingCount})}
          <small>{t('Candidate frames and transition clips the pipeline made along the way')}</small>
        </label>
      )}
    </section>
  );
}

export function MediaPreviewDialog({artifact, title, onClose}: {artifact: Artifact; title?: string; onClose: () => void}) {
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [onClose]);
  const name = title ?? tl(visualLabel(artifact));

  return (
    <div className="media-preview-backdrop" role="presentation" onMouseDown={(event) => event.target === event.currentTarget && onClose()}>
      <section className="media-preview-dialog" role="dialog" aria-modal="true" aria-label={t('Preview {name}', {name})}>
        <header>
          <div><strong>{name}</strong><span>{formatBytes(artifact.size)}</span></div>
          <a className="download-button" href={downloadUrl(artifact)} download={artifact.name}><Download size={14} />{t('Download')}</a>
          <button className="icon-button" onClick={onClose} aria-label={t('Close preview')}><X size={18} /></button>
        </header>
        <div className="media-preview-stage">
          {artifact.kind === 'image'
            ? <img src={mediaUrl(artifact)} alt={name} />
            : <video src={mediaUrl(artifact)} controls autoPlay playsInline preload="metadata" />}
        </div>
      </section>
    </div>
  );
}
