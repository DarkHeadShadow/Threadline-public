import { useCallback, useEffect, useRef, useState } from 'react';
import { apiGet, apiPost } from '../api';
import { formatTs, PLATFORM_GLYPH, PLATFORM_LABEL } from '../format';
import { useStore } from '../store';
import { useAttachmentUrl } from './Attachments';
import { useAction } from './PeopleOps';
import { clock } from './Speech';
import { ReviewBadge, type ReviewKind, type ReviewStatus } from './TextReview';

type Scope = 'marked' | 'keyword' | 'all';
interface Entry { kind: ReviewKind; sha256: string; message_id: number; ts: number; status: ReviewStatus }
interface Worklist { scope: Scope; counts: { total: number; unchecked: number; checked: number; corrected: number }; items: Entry[] }
interface KeywordList { id: number; name: string; terms: string }
interface Segment { start: number; end: number; text: string }
interface Detail { text: string; machine_text: string; review_status: ReviewStatus; segments?: Segment[]; duration_ms?: number | null }
interface Message { id: number; ts: number; sender: string; body: string; platform: string; conversation: string; person_id: number | null; direction: string; attachments: { name: string; blob_sha256: string | null }[] }

const n = (v: number) => v.toLocaleString('hu-HU');
const SCOPE_LABEL: Record<Scope, string> = { marked: 'A megjelölt üzenetek', keyword: 'Egy kulcsszólista találatai', all: 'Az egész ügy' };

/** One text to check: the file (player or image), the message it came with, the text, and the decision. */
function Card({ entry, onDone, onSkip, onBack, canBack }: {
  entry: Entry; onDone(status: ReviewStatus): void; onSkip(): void; onBack(): void; canBack: boolean;
}) {
  const [detail, setDetail] = useState<Detail | null>(null);
  const [message, setMessage] = useState<Message | null>(null);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState('');
  const [now, setNow] = useState(-1);
  const player = useRef<HTMLAudioElement>(null);
  const url = useAttachmentUrl(entry.sha256);
  const focus = useStore((s) => s.focusMessage);
  const { busy, error, run } = useAction();

  useEffect(() => {
    const controller = new AbortController();
    setDetail(null); setMessage(null); setEditing(false); setNow(-1);
    const text = entry.kind === 'audio'
      ? apiGet<{ transcript: Detail | null }>(`/speech/text/${entry.sha256}`, {}, controller.signal).then((r) => r.transcript)
      : apiGet<{ reading: Detail | null }>(`/ocr/text/${entry.sha256}`, {}, controller.signal).then((r) => r.reading);
    text.then(setDetail).catch(() => { /* shown as loading */ });
    apiGet<Message>(`/messages/${entry.message_id}`, {}, controller.signal).then(setMessage).catch(() => { /* optional */ });
    return () => controller.abort();
  }, [entry.kind, entry.sha256, entry.message_id]);

  const decide = useCallback((action: 'check' | 'correct', text?: string) => void run(async () => {
    const next = await apiPost<{ review_status: ReviewStatus }>(`/read-text/${entry.kind}/${entry.sha256}/review`, { action, text });
    onDone(next.review_status);
  }), [entry.kind, entry.sha256, onDone, run]);

  // keys: Enter check, E correct, → skip, ← back, space play / pause (not while typing)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const typing = e.target instanceof HTMLElement && (e.target.closest('textarea, input, select') !== null || e.target.isContentEditable);
      if (typing || editing || busy || !detail || e.ctrlKey || e.altKey || e.metaKey) return;
      if (e.key === 'Enter' && detail.review_status !== 'corrected') { e.preventDefault(); decide('check'); }
      else if (e.key === 'e' || e.key === 'E') { e.preventDefault(); setDraft(detail.text); setEditing(true); }
      else if (e.key === 'ArrowRight') { e.preventDefault(); onSkip(); }
      else if (e.key === 'ArrowLeft' && canBack) { e.preventDefault(); onBack(); }
      else if (e.key === ' ' && player.current) { e.preventDefault(); if (player.current.paused) void player.current.play(); else player.current.pause(); }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [editing, busy, detail, decide, onSkip, onBack, canBack]);

  const att = message?.attachments.find((a) => a.blob_sha256 === entry.sha256);
  return (
    <div className="worklist-card">
      <div className="worklist-message">
        {message ? (
          <button type="button" className="link" title="Megnyitás az idővonalon"
            onClick={() => focus({ message_id: message.id, ts: message.ts, person_id: message.person_id, person: '' })}>
            <span className="badge" aria-hidden="true">{PLATFORM_GLYPH[message.platform] ?? '?'}</span> <strong>{message.sender || '—'}</strong>{' '}
            <span className="muted">{formatTs(message.ts)} · {PLATFORM_LABEL[message.platform] ?? message.platform}{message.conversation ? ` · ${message.conversation}` : ''}</span>
          </button>
        ) : <span className="muted">Az üzenet betöltése…</span>}
        {message?.body && <p className="worklist-body">{message.body}</p>}
        <span className="muted">{entry.kind === 'audio' ? '🎙 Hangüzenet' : '🖼 Kép'}{att?.name ? ` · ${att.name}` : ''}</span>
      </div>
      <div className="worklist-file">
        {entry.kind === 'audio'
          ? (url ? <audio ref={player} controls autoPlay={false} preload="auto" src={url} onTimeUpdate={(e) => setNow(e.currentTarget.currentTime * 1000)} /> : <span className="muted">🎵</span>)
          : (url ? <a href={url} target="_blank" rel="noreferrer" title="Megnyitás teljes méretben"><img className="worklist-image" src={url} alt="" /></a> : <span className="muted">🖼</span>)}
      </div>
      {!detail ? <p className="notice">Betöltés…</p> : (
        <div className="worklist-text">
          <div className="review-row"><ReviewBadge status={detail.review_status} /></div>
          {entry.kind === 'audio' && detail.segments?.length && detail.review_status !== 'corrected' ? (
            <ol className="speech-segments">
              {detail.segments.map((s) => (
                <li key={s.start} className={now >= s.start && now < s.end ? 'playing' : undefined}>
                  <button type="button" className="link speech-time" title="Lejátszás innen"
                    onClick={() => { if (player.current) { player.current.currentTime = s.start / 1000; void player.current.play(); } }}>{clock(s.start / 1000)}</button>
                  <span>{s.text}</span>
                </li>
              ))}
            </ol>
          ) : <pre className="ocr-text">{detail.text}</pre>}
          {detail.review_status === 'corrected' && <p className="muted">Javított szöveg; a gépi: {detail.machine_text}</p>}
          {editing ? (
            <form className="review-edit" onSubmit={(e) => { e.preventDefault(); decide('correct', draft); }}>
              <label className="muted" htmlFor="worklist-edit">A helyes szöveg ({entry.kind === 'audio' ? 'a felvétellel' : 'a képpel'} összevetve). A gépi szöveg megmarad, a javítás naplózott.</label>
              <textarea id="worklist-edit" value={draft} rows={Math.min(12, Math.max(3, draft.split('\n').length + 1))} autoFocus onChange={(e) => setDraft(e.target.value)}
                onKeyDown={(e) => { if (e.key === 'Enter' && e.ctrlKey) { e.preventDefault(); decide('correct', draft); } if (e.key === 'Escape') { e.preventDefault(); setEditing(false); } }} />
              <div className="review-row">
                <button type="submit" className="primary" disabled={busy}>Mentés és tovább</button>
                <button type="button" disabled={busy} onClick={() => setEditing(false)}>Mégse</button>
                <span className="muted">Ctrl+Enter: mentés · Esc: mégse</span>
              </div>
            </form>
          ) : (
            <div className="worklist-actions">
              <button type="button" className="primary" disabled={busy || detail.review_status === 'corrected'} onClick={() => decide('check')}>✓ Helyes <kbd>Enter</kbd></button>
              <button type="button" disabled={busy} onClick={() => { setDraft(detail.text); setEditing(true); }}>✎ Javítás <kbd>E</kbd></button>
              <button type="button" disabled={busy} onClick={onSkip}>Kihagyás <kbd>→</kbd></button>
              <button type="button" disabled={busy || !canBack} onClick={onBack}>Vissza <kbd>←</kbd></button>
              {entry.kind === 'audio' && <span className="muted">Lejátszás / szünet: <kbd>Szóköz</kbd></span>}
            </div>
          )}
          {error && <p className="notice error" role="alert">{error}</p>}
        </div>
      )}
    </div>
  );
}

/** The machine-read texts to check one after the other, with the keyboard: listen or look, then right, corrected or skip. */
export function WorklistView() {
  const [scope, setScope] = useState<Scope>('marked');
  const [lists, setLists] = useState<KeywordList[]>([]);
  const [listId, setListId] = useState<number | null>(null);
  const [data, setData] = useState<Worklist | null>(null);
  const [queue, setQueue] = useState<Entry[]>([]);
  const [at, setAt] = useState(0);
  const [done, setDone] = useState(0);
  const [error, setError] = useState('');

  useEffect(() => { apiGet<KeywordList[]>('/keyword-lists').then(setLists).catch(() => setLists([])); }, []);
  useEffect(() => {
    if (scope === 'keyword' && listId === null) { setData(null); setQueue([]); return undefined; }
    const controller = new AbortController();
    setError(''); setData(null);
    apiGet<Worklist>('/read-text/worklist', { scope, keyword_list_id: scope === 'keyword' ? listId ?? undefined : undefined }, controller.signal)
      .then((w) => { setData(w); setQueue(w.items.filter((x) => !x.status)); setAt(0); setDone(0); })
      .catch((e: unknown) => { if (!controller.signal.aborted) setError(e instanceof Error ? e.message : String(e)); });
    return () => controller.abort();
  }, [scope, listId]);

  const current = queue[at];
  // a decided entry leaves the queue; the next one takes its place
  const onDone = useCallback(() => {
    setQueue((q) => q.filter((_, i) => i !== at));
    setDone((d) => d + 1);
  }, [at]);
  const onSkip = useCallback(() => setAt((i) => Math.min(i + 1, queue.length)), [queue.length]);
  const onBack = useCallback(() => setAt((i) => Math.max(0, i - 1)), []);

  const c = data?.counts;
  const reviewed = c ? c.checked + c.corrected + done : 0;
  return (
    <section className="panel-pad worklist-view">
      <h2>Szövegek ellenőrzése</h2>
      <p className="muted">
        A képek gépi szövegét és a hangüzenetek gépi átiratát veheted itt sorra, az üzenetek időrendjében: meghallgatod vagy megnézed a fájlt,
        és jelölöd, hogy helyes, vagy kijavítod. Minden döntés naplózott, a gépi szöveg megmarad. Egy továbbított fájl egyszer szerepel.
      </p>
      <div className="worklist-tools">
        <label>Mit
          <select value={scope} onChange={(e) => setScope(e.target.value as Scope)}>
            {(Object.keys(SCOPE_LABEL) as Scope[]).map((s) => <option key={s} value={s}>{SCOPE_LABEL[s]}</option>)}
          </select>
        </label>
        {scope === 'keyword' && (
          <label>Lista
            <select value={listId ?? ''} onChange={(e) => setListId(e.target.value ? Number(e.target.value) : null)}>
              <option value="">– válassz –</option>
              {lists.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
            </select>
          </label>
        )}
        {c && (
          <span className="worklist-progress">
            <progress max={c.total || 1} value={reviewed} /> <strong>{n(reviewed)}</strong> / {n(c.total)} ellenőrizve
            {queue.length > 0 && <span className="muted"> · hátra: {n(queue.length)}{at > 0 ? ` (ebből ${n(at)} kihagyva)` : ''}</span>}
          </span>
        )}
      </div>
      {error && <p className="notice error">{error}</p>}
      {scope === 'keyword' && listId === null && <p className="notice">Válaszd ki a kulcsszólistát: a találatokhoz tartozó képek és hangüzenetek kerülnek sorra.</p>}
      {data && c && c.total === 0 && (
        <p className="notice">{scope === 'marked' ? 'A megjelölt üzenetekhez nem tartozik kiolvasott szöveg (kép szövege vagy hangüzenet átirata).'
          : 'Ebben a körben nincs kiolvasott szöveg.'}</p>
      )}
      {data && c && c.total > 0 && queue.length === 0 && <p className="notice">✓ Minden szöveg ellenőrizve ebben a körben.</p>}
      {data && queue.length > 0 && at >= queue.length && (
        <p className="notice">A végére értél; {n(queue.length)} kihagyott szöveg maradt. <button type="button" className="link" onClick={() => setAt(0)}>Vissza az elejére</button></p>
      )}
      {current && <Card key={`${current.kind}:${current.sha256}`} entry={current} onDone={onDone} onSkip={onSkip} onBack={onBack} canBack={at > 0} />}
    </section>
  );
}
