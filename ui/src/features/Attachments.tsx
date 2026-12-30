import { lazy, Suspense, useEffect, useState, type ReactNode } from 'react';
import { attachmentUrl, fetchAttachmentBlob, loadMediaKey, type Attachment, type MediaKind } from '../api';
import { formatBytes } from '../format';
import { Modal } from './PeopleOps';

const PdfPreview = lazy(() => import('./PdfPreview'));

/** How the app shows an attachment. The server decides it (`kind`); the fallback covers older responses. */
export function kindOf(a: Attachment): MediaKind {
  if (a.kind) return a.kind;
  if (!a.blob_sha256) return 'missing';
  if (/^image\/(png|jpe?g|gif|webp|bmp)$/.test(a.mime)) return 'image';
  if (a.mime.startsWith('video/')) return 'video';
  if (a.mime.startsWith('audio/')) return 'audio';
  return 'document';
}
const isPdf = (a: Attachment) => a.mime === 'application/pdf' || /\.pdf$/i.test(a.name);
export const KIND_ICON: Record<MediaKind, string> = { image: '🖼', video: '🎞', audio: '🎵', document: '📄', missing: '⚠' };

/** The streaming URL of an attachment (img/video/audio load it themselves, video with Range requests). */
export function useAttachmentUrl(sha256: string | null): string | null {
  const [, loaded] = useState(0);
  const url = sha256 ? attachmentUrl(sha256) : null;
  useEffect(() => {
    if (sha256 && !url) void loadMediaKey().then(() => loaded((n) => n + 1));
  }, [sha256, url]);
  return url;
}

/** PDF only: pdf.js reads the bytes, fetched with the token header. */
function useAttachmentBlob(sha256: string | null): { blob: Blob | null; error: string } {
  const [state, setState] = useState<{ blob: Blob | null; error: string }>({ blob: null, error: '' });
  useEffect(() => {
    if (!sha256) return;
    let active = true;
    setState({ blob: null, error: '' });
    fetchAttachmentBlob(sha256).then((blob) => { if (active) setState({ blob, error: '' }); })
      .catch((e: unknown) => { if (active) setState({ blob: null, error: e instanceof Error ? e.message : String(e) }); });
    return () => { active = false; };
  }, [sha256]);
  return state;
}

/** A still of the video: the browser fetches only the header and the first frame (Range), not the whole file. */
export function VideoStill({ url }: { url: string }) {
  const [failed, setFailed] = useState(false);
  if (failed) return <span className="att-thumb-loading" aria-hidden="true">🎞</span>;
  return <video src={`${url}#t=0.1`} preload="metadata" muted playsInline tabIndex={-1} onError={() => setFailed(true)} />;
}

/** A single attachment, shown as it fits its kind: an image or video thumbnail, an inline player, or a chip to open. */
export function AttachmentChip({ attachment, onOpen }: { attachment: Attachment; onOpen(): void }) {
  const kind = kindOf(attachment);
  const url = useAttachmentUrl(kind === 'missing' ? null : attachment.blob_sha256);
  const [broken, setBroken] = useState(false);
  const open = (e: React.MouseEvent) => { e.stopPropagation(); onOpen(); };
  if (kind === 'missing') {
    return <span className="att missing" title="A fájl nincs benne a bizonyítékban">⚠ {attachment.name || 'melléklet'} (hiányzik)</span>;
  }
  if (kind === 'image' && !broken) {
    return (
      <button type="button" className="att-thumb" onClick={open} aria-label={`${attachment.name || 'kép'} megnyitása teljes méretben`}>
        {url ? <img src={url} alt={attachment.name} loading="lazy" decoding="async" onError={() => setBroken(true)} /> : <span className="att-thumb-loading" aria-hidden="true">🖼</span>}
      </button>
    );
  }
  if (kind === 'video') {
    return (
      <button type="button" className="att-thumb video" onClick={open} aria-label={`${attachment.name || 'videó'} lejátszása`}>
        {url ? <VideoStill url={url} /> : <span className="att-thumb-loading" aria-hidden="true">🎞</span>}
        <span className="att-play" aria-hidden="true">▶</span>
      </button>
    );
  }
  if (kind === 'audio') {
    return (
      <span className="att-audio" onClick={(e) => e.stopPropagation()}>
        {url ? <audio controls preload="none" src={url} title={attachment.name} /> : <span className="muted">🎵 {attachment.name || 'hangüzenet'}</span>}
        {attachment.transcript && (
          <span className="att-transcript" title={attachment.transcript_status === 'corrected' ? 'A vizsgáló javította' : attachment.transcript_status === 'checked'
            ? 'A felvétellel összevetve, helyes' : 'Gépi átirat – a felvétel a mérvadó'}>
            🎙 {attachment.transcript_status === 'corrected' ? '✎ ' : attachment.transcript_status === 'checked' ? '✓ ' : ''}{attachment.transcript}
          </span>
        )}
      </span>
    );
  }
  return (
    <button type="button" className="att" onClick={open}>
      {isPdf(attachment) ? '📄' : '📎'} {attachment.name || 'melléklet'} {attachment.size !== null && <span className="muted">({formatBytes(attachment.size)})</span>}
    </button>
  );
}

function ZoomableImage({ url, alt }: { url: string; alt: string }) {
  const [zoomed, setZoomed] = useState(false);
  return (
    <div className={`att-preview-wrap ${zoomed ? 'zoomed' : ''}`}>
      <img className="att-preview" src={url} alt={alt} onClick={() => setZoomed((z) => !z)}
        title={zoomed ? 'Kattints a kicsinyítéshez' : 'Kattints a nagyításhoz'} />
    </div>
  );
}

function PdfView({ sha256 }: { sha256: string }) {
  const { blob, error } = useAttachmentBlob(sha256);
  if (error) return <p className="notice error" role="alert">{error}</p>;
  // pdf.js's own streaming reader doesn't handle the URL well, so it gets the already-fetched bytes directly.
  return blob ? <Suspense fallback={<p className="notice">Betöltés…</p>}><PdfPreview blob={blob} /></Suspense> : <p className="notice">Betöltés…</p>;
}

function Preview({ attachment, url }: { attachment: Attachment; url: string }) {
  const [failed, setFailed] = useState(false);
  const kind = kindOf(attachment);
  if (failed) return <p className="notice">A program nem tudja megjeleníteni ezt a fájlt (ismeretlen vagy sérült formátum) — töltsd le megtekintéshez.</p>;
  if (kind === 'image') return <ZoomableImage key={url} url={url} alt={attachment.name} />;
  if (kind === 'video') return <video key={url} className="att-preview" src={url} controls autoPlay onError={() => setFailed(true)} />;
  if (kind === 'audio') return <audio key={url} src={url} controls autoPlay onError={() => setFailed(true)} />;
  if (isPdf(attachment) && attachment.blob_sha256) return <PdfView sha256={attachment.blob_sha256} />;
  return <p className="notice">Ehhez a fájltípushoz nincs beépített előnézet — töltsd le megtekintéshez. A fájl a programon belül sosem fut le.</p>;
}

/** Opened on click: the full preview where one exists, and always a download link (the file never runs inside the app).
 *  With several items, ← / → (or the buttons) step through them; `context` adds a line about the item (sender, time…). */
export function AttachmentLightbox<T extends Attachment>({ items, start = 0, onClose, context }: {
  items: T[]; start?: number; onClose(): void; context?(item: T, close: () => void): ReactNode;
}) {
  const [index, setIndex] = useState(start);
  const attachment = items[Math.min(index, items.length - 1)];
  const missing = kindOf(attachment) === 'missing';
  const url = useAttachmentUrl(missing ? null : attachment.blob_sha256);
  const many = items.length > 1;
  const step = (d: number) => setIndex((i) => (i + d + items.length) % items.length);
  useEffect(() => {
    if (!many) return;
    const onKey = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement | null)?.closest('input, textarea, select')) return;
      if (e.key === 'ArrowLeft') { e.preventDefault(); step(-1); }
      if (e.key === 'ArrowRight') { e.preventDefault(); step(1); }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [many, items.length]);
  return (
    <Modal title={attachment.name || 'Melléklet'} onClose={onClose} wide>
      <p className="muted mono att-meta">
        {attachment.mime || 'ismeretlen típus'}{attachment.size !== null ? ` · ${formatBytes(attachment.size)}` : ''}
        {attachment.blob_sha256 ? <> · <span title="SHA-256">{attachment.blob_sha256}</span></> : ''}
      </p>
      {context && <div className="att-context">{context(attachment, onClose)}</div>}
      <div className={many ? 'att-stage with-nav' : 'att-stage'}>
        {many && <button type="button" className="att-nav prev" onClick={() => step(-1)} aria-label="Előző (←)">‹</button>}
        <div className="att-stage-body">
          {missing && <p className="notice">⚠ Ez a fájl nincs benne a bizonyítékban: az export csak a nevét említi.</p>}
          {!missing && !url && <p className="notice">Betöltés…</p>}
          {!missing && url && <Preview key={attachment.id} attachment={attachment} url={url} />}
        </div>
        {many && <button type="button" className="att-nav next" onClick={() => step(1)} aria-label="Következő (→)">›</button>}
      </div>
      <div className="actions">
        {many && <span className="muted">{index + 1} / {items.length} · ← → lapozás</span>}
        {url && <a className="link" href={url} download={attachment.name || attachment.blob_sha256 || 'melleklet'}>Letöltés</a>}
      </div>
    </Modal>
  );
}

/** Every attachment of a message, with the same chips/lightbox the timeline bubble uses. For the message-detail panel. */
export function AttachmentList({ attachments }: { attachments: Attachment[] }) {
  const [open, setOpen] = useState<number | null>(null);
  if (!attachments.length) return null;
  return (
    <div className="att-list">
      {attachments.map((a, i) => <AttachmentChip key={a.id} attachment={a} onOpen={() => setOpen(i)} />)}
      {open !== null && <AttachmentLightbox items={attachments} start={open} onClose={() => setOpen(null)} />}
    </div>
  );
}
