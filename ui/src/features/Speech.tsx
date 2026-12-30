import { useEffect, useRef, useState } from 'react';
import { apiGet, apiPost } from '../api';
import { formatTs, PLATFORM_GLYPH, PLATFORM_LABEL } from '../format';
import { useStore } from '../store';
import { useAttachmentUrl } from './Attachments';
import { highlight } from './keywordMatch';
import { useAction } from './PeopleOps';
import { ReviewFilter, ReviewPanel, type ReviewStatus } from './TextReview';

interface Model { name: string; size_mb: number; path: string }
interface Engine { key: string; name: string; version: string; models: Model[]; languages: string[]; default_language: string; note: string }
interface CatalogItem { name: string; size_mb: number; note: string }
interface Status {
  recordings: number; transcribed: number; with_text: number; errors: number; pending: number; seconds: number;
  engines_used: { engine: string; engine_version: string; model: string; language: string; recordings: number; last: number }[];
}
interface Job { engine: string; model: string; language: string; total: number; done: number; with_text: number; errors: number; seconds: number; status: string; error: string; started_at: number; finished_at: number | null }
interface Download { model: string; size_mb: number; done_mb: number; status: string; error: string }
interface Overview { engine: Engine | null; catalog: CatalogItem[]; models_dir: string; status: Status; review?: Record<ReviewStatus, number>; job: Job | null; download: Download | null }
interface Segment { start: number; end: number; text: string }
interface Place { message_id: number; ts: number; sender: string; direction: string; platform: string; conversation: string; person_id: number | null; person: string; name: string }
interface Item { sha256: string; text: string; segments: Segment[]; model: string; language: string; detected_language: string; duration_ms: number | null; review_status: ReviewStatus; places: Place[] }
interface Page { total: number; items: Item[] }
interface Transcript extends Omit<Item, 'places'> { error: string; engine: string; engine_version: string; created_at: number; machine_text: string; reviewed_by: string; reviewed_at: number | null }

const PAGE = 30;
const n = (v: number) => v.toLocaleString('hu-HU');
const JOB_LABEL: Record<string, string> = { done: 'kész', stopped: 'megállítva', error: 'hiba', running: 'fut', loading: 'a modell betöltése' };
const LANG_LABEL: Record<string, string> = { hu: 'magyar', auto: 'felismeri magától', en: 'angol', de: 'német', ro: 'román', sk: 'szlovák', uk: 'ukrán', ru: 'orosz', sr: 'szerb', hr: 'horvát' };
const langLabel = (l: string) => LANG_LABEL[l] ?? l;
const active = (j: Job | null | undefined) => j?.status === 'running' || j?.status === 'loading';

/** 75 s → "1:15"; 3 725 s → "1:02:05". */
export function clock(seconds: number): string {
  const s = Math.max(0, Math.round(seconds));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = String(s % 60).padStart(2, '0');
  return h ? `${h}:${String(m).padStart(2, '0')}:${sec}` : `${m}:${sec}`;
}

/** Hours and minutes in words, for durations: 125 min → "2 óra 5 perc". */
export function duration(seconds: number): string {
  const minutes = Math.round(seconds / 60);
  if (minutes < 1) return `${Math.round(seconds)} mp`;
  const h = Math.floor(minutes / 60);
  return h ? `${h} óra${minutes % 60 ? ` ${minutes % 60} perc` : ''}` : `${minutes} perc`;
}

/** The player with the transcript under it; a click on a sentence plays the recording from there. */
function Recording({ sha, segments, text, terms, corrected = false }: { sha: string; segments: Segment[]; text: string; terms: string[]; corrected?: boolean }) {
  const url = useAttachmentUrl(sha);
  const player = useRef<HTMLAudioElement>(null);
  const [now, setNow] = useState(-1);
  const play = (ms: number) => {
    const audio = player.current;
    if (!audio) return;
    audio.currentTime = ms / 1000;
    void audio.play();
  };
  const mark = (t: string) => (terms.length ? highlight(t, terms, 10000) : [{ text: t, hit: false }])
    .map((p, i) => (p.hit ? <mark key={i}>{p.text}</mark> : <span key={i}>{p.text}</span>));
  return (
    <div className="speech-recording">
      {url ? <audio ref={player} controls preload="none" src={url} onTimeUpdate={(e) => setNow(e.currentTarget.currentTime * 1000)} /> : <span className="muted">🎵</span>}
      {corrected && <p className="speech-text">{mark(text)}</p>}
      {segments.length > 0 ? (() => {
        const list = (
          <ol className="speech-segments">
            {segments.map((s) => (
              <li key={s.start} className={now >= s.start && now < s.end ? 'playing' : undefined}>
                <button type="button" className="link speech-time" title="Lejátszás innen" onClick={() => play(s.start)}>{clock(s.start / 1000)}</button>
                <span>{corrected ? s.text : mark(s.text)}</span>
              </li>
            ))}
          </ol>
        );
        return corrected ? <details className="review-machine"><summary>A gépi átirat időbélyegekkel</summary>{list}</details> : list;
      })() : !corrected && <p className="speech-text">{mark(text)}</p>}
    </div>
  );
}

/** One recording in the list: the player and the transcript, with its review (the list keeps the reviewed text). */
function SpeechText({ item, terms, onReviewed }: { item: Item; terms: string[]; onReviewed(): void }) {
  const [text, setText] = useState(item.text);
  const [status, setStatus] = useState<ReviewStatus>(item.review_status);
  return (
    <>
      <Recording sha={item.sha256} segments={item.segments} text={text} terms={terms} corrected={status === 'corrected'} />
      <ReviewPanel kind="audio" sha={item.sha256} initial={{ text, review_status: status }}
        onChange={(next) => { setText(next.text); setStatus(next.review_status); onReviewed(); }} />
      <button type="button" className="link" onClick={() => void navigator.clipboard?.writeText(text)}>Szöveg másolása</button>
    </>
  );
}

/** Voice messages written out: download a model, transcribe the recordings, then search what was said. */
export function SpeechView() {
  const [overview, setOverview] = useState<Overview | null>(null);
  const [model, setModel] = useState('');
  const [language, setLanguage] = useState('hu');
  const [includeVideo, setIncludeVideo] = useState(false);
  const [redo, setRedo] = useState(false);
  const [q, setQ] = useState('');
  const [query, setQuery] = useState('');
  const [page, setPage] = useState<Page | null>(null);
  const [more, setMore] = useState<Item[]>([]);
  const [error, setError] = useState('');
  const [revision, setRevision] = useState(0);
  const [review, setReview] = useState('');
  const focus = useStore((s) => s.focusMessage);
  const { busy, run } = useAction();

  const load = (refresh = false) => apiGet<Overview>('/speech', { include_video: includeVideo, refresh: refresh || undefined })
    .then((o) => {
      setOverview(o);
      const models = o.engine?.models ?? [];
      if (models.length && !models.some((m) => m.name === model)) setModel(models[0].name);
      return o;
    })
    .catch((e: unknown) => { setError(e instanceof Error ? e.message : String(e)); return null; });
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { void load(); }, [includeVideo]);

  const running = active(overview?.job);
  const downloading = overview?.download?.status === 'running';
  useEffect(() => {
    if (!running && !downloading) return undefined;
    const timer = setInterval(() => {
      void load().then((o) => { if (o && !active(o.job)) setRevision((r) => r + 1); });
    }, 1500);
    return () => clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [running, downloading]);

  useEffect(() => { const t = setTimeout(() => setQuery(q.trim()), 300); return () => clearTimeout(t); }, [q]);
  const params = (offset: number) => ({ q: query || undefined, review: review || undefined, offset, limit: PAGE });
  useEffect(() => {
    const controller = new AbortController();
    apiGet<Page>('/speech/search', params(0), controller.signal).then((p) => { setPage(p); setMore([]); })
      .catch((e: unknown) => { if (!controller.signal.aborted) setError(e instanceof Error ? e.message : String(e)); });
    return () => controller.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [query, revision, review]);

  const engine = overview?.engine;
  const s = overview?.status;
  const job = overview?.job;
  const dl = overview?.download;
  const installed = new Set((engine?.models ?? []).map((m) => m.name));
  const terms = query ? (query.match(/"[^"]+"|\S+/g) ?? []).map((t) => t.replace(/"/g, '')) : [];
  const items = page ? [...page.items, ...more] : [];
  const start = () => void run(async () => {
    await apiPost('/speech/run', { model, language, include_video: includeVideo, redo });
    setRedo(false);
    await load();
  });
  const download = (name: string) => void run(async () => { await apiPost('/speech/download', { model: name }); await load(); });
  // the time left, from the pace so far (the first files say little: wait for a few)
  const left = job && job.status === 'running' && job.done >= 3
    ? ((Date.now() - job.started_at) / 1000 / job.done) * (job.total - job.done) : null;

  return (
    <section className="panel-pad ocr-view speech-view">
      <h2>Hangüzenetek átirata</h2>
      <p className="muted">
        A hangüzenetekben elhangzottakat a program leírja (beszédfelismerés), így ezek is kereshetők – itt és a Keresésben is
        („mellékletek szövegében is”), az idővonalon pedig a lejátszó alatt olvashatók. Minden felvételt egyszer ír át, a gépen, internet nélkül;
        az átirat mellett megmarad, melyik modell és milyen nyelvvel készítette. A felismerés téveszt (nevek, halk vagy zajos részek, és csendre
        néha olyan mondatot is ír, ami el sem hangzott), ezért a találat meghallgatandó felvétel: maga a felvétel a mérvadó.
      </p>
      {error && <p className="notice error">{error}</p>}
      {overview && !engine && (
        <p className="notice">A beszédfelismerő (faster-whisper) ebből a telepítésből hiányzik, ezért itt nem érhető el.</p>
      )}
      {engine && (
        <>
          {engine.note && <p className="notice">{engine.note}</p>}
          <details className="speech-models" open={!engine.models.length}>
            <summary>Modellek ({engine.models.length ? engine.models.map((m) => m.name).join(', ') : 'nincs letöltve'})</summary>
            <ul>
              {overview.catalog.map((c) => (
                <li key={c.name}>
                  <strong>{c.name}</strong> <span className="muted">· kb. {n(c.size_mb)} MB · {c.note}</span>{' '}
                  {installed.has(c.name) ? <span className="badge">letöltve</span>
                    : <button type="button" disabled={busy || downloading} onClick={() => download(c.name)}>Letöltés</button>}
                </li>
              ))}
            </ul>
            {dl && (dl.status === 'running'
              ? <p><progress max={dl.size_mb} value={dl.done_mb} /> {dl.model}: {n(dl.done_mb)} / ~{n(dl.size_mb)} MB</p>
              : dl.status === 'error' ? <p className="notice error">A letöltés nem sikerült ({dl.model}): {dl.error}. Újra indítva folytatja.</p> : null)}
            <p className="muted">A letöltés az egyetlen alkalom, amikor a program az internethez fordul (a Hugging Face-ről, csak a modellért; az ügy
              adatai nem mennek sehova). Internet nélküli gépen: másold a modell mappáját ide: <code>{overview.models_dir}</code>, majd
              {' '}<button type="button" className="link" disabled={running} onClick={() => void load(true)}>keresd újra a modelleket</button>.</p>
          </details>
          {engine.models.length > 0 && (
            <div className="ocr-tools">
              <label>Modell
                <select value={model} disabled={running} onChange={(e) => setModel(e.target.value)}>
                  {engine.models.map((m) => <option key={m.name} value={m.name}>{m.name}</option>)}
                </select>
              </label>
              <label>Nyelv
                <select value={language} disabled={running} onChange={(e) => setLanguage(e.target.value)}>
                  {engine.languages.map((l) => <option key={l} value={l}>{langLabel(l)}</option>)}
                </select>
              </label>
              <label className="check-inline" title="A videók hangsávját is átírja (hosszú videóknál ez sokáig tart)">
                <input type="checkbox" checked={includeVideo} disabled={running} onChange={(e) => setIncludeVideo(e.target.checked)} /> videók hangja is</label>
              <label className="check-inline" title="A már átírt felvételeket is újra átírja (például másik modellel); a régi átirat helyére az új kerül">
                <input type="checkbox" checked={redo} disabled={running} onChange={(e) => setRedo(e.target.checked)} /> Mindet újra</label>
            </div>
          )}
          <p className="muted">{engine.name} · {engine.version}</p>
        </>
      )}
      {s && (
        <div className="backups-actions">
          <span><strong>{n(s.transcribed)}</strong> / {n(s.recordings)} felvétel átírva ({duration(s.seconds)}), ebből <strong>{n(s.with_text)}</strong> beszéddel
            {s.errors ? `, ${n(s.errors)} nem olvasható` : ''}.</span>
          {!running && engine && engine.models.length > 0 && (s.pending + s.errors > 0 || redo) && (
            <button type="button" className="primary" disabled={busy} onClick={start}>
              {redo ? `Mind a ${n(s.recordings)} felvétel újra átírása` : `Átírás: ${n(s.pending + s.errors)} felvétel`}</button>
          )}
          {running && job && <>
            <progress max={job.total || 1} value={job.done} />
            <span>{job.status === 'loading' ? 'A modell betöltése…' : `${n(job.done)} / ${n(job.total)} · ${n(job.with_text)} beszéddel`}
              {left !== null && ` · még kb. ${duration(left)}`}</span>
            <button type="button" onClick={() => void run(async () => { await apiPost('/speech/stop', {}); await load(); })}>Megállítás</button>
          </>}
        </div>
      )}
      {running && <p className="muted">Az átírás a háttérben fut, közben a program használható; megállítva a már átírt felvételek megmaradnak, és a következő indítás onnan folytatja.</p>}
      {job && !running && (
        <p className={`notice${job.status === 'error' ? ' error' : ''}`}>
          Utolsó futás ({job.model}, {langLabel(job.language)}): {JOB_LABEL[job.status] ?? job.status} –
          {' '}{n(job.done)} felvétel ({duration(job.seconds)}), {n(job.with_text)} beszéddel{job.errors ? `, ${n(job.errors)} hibás` : ''}{job.error ? ` · ${job.error}` : ''}
        </p>
      )}
      {s && s.engines_used.length > 0 && (
        <p className="muted">Átiratok forrása: {s.engines_used.map((u) => `${u.model} ${langLabel(u.language)} – ${n(u.recordings)} felvétel`).join(' · ')}</p>
      )}
      <div className="ocr-search">
        <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder='Keresés az átiratokban (pl. pénz, "holnap délután")'
          aria-label="Keresés a hangüzenetek átiratában" />
        <ReviewFilter value={review} counts={overview?.review} onChange={setReview} />
      </div>
      {page && <p>{query ? <><strong>{n(page.total)}</strong> felvételben hangzik el</> : <><strong>{n(page.total)}</strong> felvételben van beszéd</>}</p>}
      {page && page.total === 0 && <p className="notice">{s && s.transcribed ? 'Nincs találat. Az ékezetek nem számítanak.' : 'Még nincs átírt felvétel: indítsd el az átírást.'}</p>}
      <ol className="ocr-list">
        {items.map((it) => (
          <li key={it.sha256} className="speech-item">
            <SpeechText item={it} terms={terms} onReviewed={() => void load()} />
            <div className="muted ocr-meta">{it.model} · {langLabel(it.language)}{it.language === 'auto' && it.detected_language ? ` (${langLabel(it.detected_language)})` : ''}
              {it.duration_ms ? ` · ${clock(it.duration_ms / 1000)}` : ''}
            </div>
            <ul>
              {it.places.map((p) => (
                <li key={`${p.message_id}-${p.name}`}>
                  <button type="button" className="link" title="Megnyitás az idővonalon" onClick={() => focus({ message_id: p.message_id, ts: p.ts, person_id: p.person_id, person: p.person })}>
                    <span className="badge" aria-hidden="true">{PLATFORM_GLYPH[p.platform] ?? '?'}</span> {p.sender || '—'} <span className="muted">{formatTs(p.ts)} · {PLATFORM_LABEL[p.platform] ?? p.platform}</span>
                  </button>
                </li>
              ))}
            </ul>
          </li>
        ))}
      </ol>
      {page && items.length < page.total && (
        <button type="button" disabled={busy} onClick={() => void run(async () => {
          const next = await apiGet<Page>('/speech/search', params(items.length));
          setMore((m) => [...m, ...next.items]);
        })}>Továbbiak ({n(page.total - items.length)})</button>
      )}
    </section>
  );
}

/** In the message details: the transcript of a recording with its timestamps, if it was transcribed. */
export function AttachmentTranscript({ sha256, name }: { sha256: string; name: string }) {
  const [t, setT] = useState<Transcript | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    setT(null);
    apiGet<{ transcript: Transcript | null }>(`/speech/text/${sha256}`, {}, controller.signal).then((r) => setT(r.transcript)).catch(() => { /* not shown */ });
    return () => controller.abort();
  }, [sha256]);
  if (!t || t.error || !t.text) return null;
  return (
    <div className="exif-detail">
      <h5>🎙 Átirat – {name || 'hangüzenet'}</h5>
      <Recording sha={sha256} segments={t.segments} text={t.text} terms={[]} corrected={t.review_status === 'corrected'} />
      <p className="muted">{t.model}, {langLabel(t.language)} · {formatTs(t.created_at)} · gépi átírás, a felvétel a mérvadó
        {' '}<button type="button" className="link" onClick={() => void navigator.clipboard?.writeText(t.text)}>Másolás</button></p>
      <ReviewPanel kind="audio" sha={sha256} initial={t} onChange={(next) => setT({ ...t, ...next })} />
    </div>
  );
}
