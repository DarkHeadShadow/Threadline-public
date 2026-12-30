import { useEffect, useState } from 'react';
import { apiGet, apiPost } from '../api';
import { formatTs, PLATFORM_GLYPH, PLATFORM_LABEL } from '../format';
import { useStore } from '../store';
import { useAttachmentUrl } from './Attachments';
import { highlight } from './keywordMatch';
import { useAction } from './PeopleOps';
import { ReviewFilter, ReviewPanel, type ReviewStatus } from './TextReview';

interface Engine { key: string; name: string; version: string; languages: string[]; default_language: string; note: string }
interface Status {
  images: number; read: number; with_text: number; errors: number; pending: number;
  engines_used: { engine: string; engine_version: string; language: string; images: number; last: number }[];
}
interface Job { engine: string; language: string; total: number; done: number; with_text: number; errors: number; status: string; error: string; started_at: number; finished_at: number | null }
interface Overview { engines: Engine[]; status: Status; review?: Record<ReviewStatus, number>; job: Job | null }
interface Place { message_id: number; ts: number; sender: string; direction: string; platform: string; conversation: string; person_id: number | null; person: string; name: string }
interface Item { sha256: string; text: string; engine: string; language: string; width: number | null; height: number | null; review_status: ReviewStatus; places: Place[] }
interface Page { total: number; items: Item[] }
interface Reading { text: string; error: string; engine: string; engine_version: string; language: string; created_at: number; machine_text: string; review_status: ReviewStatus; reviewed_by: string; reviewed_at: number | null }

const PAGE = 30;
const n = (v: number) => v.toLocaleString('hu-HU');
const ENGINE_LABEL: Record<string, string> = { windows: 'Windows', tesseract: 'Tesseract' };
const JOB_LABEL: Record<string, string> = { done: 'kész', stopped: 'megállítva', error: 'hiba', running: 'fut' };
const LANG_LABEL: Record<string, string> = { 'hu-HU': 'magyar', 'en-US': 'angol', 'en-GB': 'angol (brit)', 'de-DE': 'német', hun: 'magyar', eng: 'angol', 'hun+eng': 'magyar + angol' };
const langLabel = (l: string) => LANG_LABEL[l] ? `${LANG_LABEL[l]} (${l})` : l;

function Thumb({ sha }: { sha: string }) {
  const url = useAttachmentUrl(sha);
  return url ? <a href={url} target="_blank" rel="noreferrer" title="Megnyitás teljes méretben"><img className="ocr-thumb" src={url} alt="" loading="lazy" /></a>
    : <span className="ocr-thumb" />;
}

function Highlighted({ text, terms }: { text: string; terms: string[] }) {
  const parts = terms.length ? highlight(text, terms, 400) : [{ text: text.length > 900 ? `${text.slice(0, 900)}…` : text, hit: false }];
  return <pre className="ocr-text">{parts.map((p, i) => (p.hit ? <mark key={i}>{p.text}</mark> : <span key={i}>{p.text}</span>))}</pre>;
}

/** One image's text in the list, with its review (the list keeps the reviewed text). */
function OcrText({ item, terms, onReviewed }: { item: Item; terms: string[]; onReviewed(): void }) {
  const [text, setText] = useState(item.text);
  const [status, setStatus] = useState<ReviewStatus>(item.review_status);
  return (
    <>
      <Highlighted text={text} terms={terms} />
      <ReviewPanel kind="image" sha={item.sha256} initial={{ text, review_status: status }}
        onChange={(next) => { setText(next.text); setStatus(next.review_status); onReviewed(); }} />
      <button type="button" className="link" onClick={() => void navigator.clipboard?.writeText(text)}>Szöveg másolása</button>
    </>
  );
}

/** Text in pictures: run the recogniser over the images, then search what it read. */
export function OcrView() {
  const [overview, setOverview] = useState<Overview | null>(null);
  const [engineKey, setEngineKey] = useState('');
  const [language, setLanguage] = useState('');
  const [includeSmall, setIncludeSmall] = useState(false);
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

  const load = (refresh = false) => apiGet<Overview>('/ocr', { include_small: includeSmall, refresh: refresh || undefined })
    .then((o) => {
      setOverview(o);
      const engine = o.engines.find((e) => e.key === engineKey) ?? o.engines[0];
      if (engine && engine.key !== engineKey) { setEngineKey(engine.key); setLanguage(engine.default_language); }
      return o;
    })
    .catch((e: unknown) => { setError(e instanceof Error ? e.message : String(e)); return null; });
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { void load(); }, [includeSmall]);

  const running = overview?.job?.status === 'running';
  useEffect(() => {
    if (!running) return undefined;
    const timer = setInterval(() => {
      void load().then((o) => { if (o && o.job?.status !== 'running') setRevision((r) => r + 1); });
    }, 1000);
    return () => clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [running]);

  useEffect(() => { const t = setTimeout(() => setQuery(q.trim()), 300); return () => clearTimeout(t); }, [q]);
  const params = (offset: number) => ({ q: query || undefined, review: review || undefined, offset, limit: PAGE });
  useEffect(() => {
    const controller = new AbortController();
    apiGet<Page>('/ocr/search', params(0), controller.signal).then((p) => { setPage(p); setMore([]); })
      .catch((e: unknown) => { if (!controller.signal.aborted) setError(e instanceof Error ? e.message : String(e)); });
    return () => controller.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [query, revision, review]);

  const engine = overview?.engines.find((e) => e.key === engineKey);
  const s = overview?.status;
  const job = overview?.job;
  const terms = query ? (query.match(/"[^"]+"|\S+/g) ?? []).map((t) => t.replace(/"/g, '')) : [];
  const items = page ? [...page.items, ...more] : [];
  const start = () => void run(async () => {
    await apiPost('/ocr/run', { engine: engineKey, language, include_small: includeSmall, redo });
    setRedo(false);
    await load();
  });

  return (
    <section className="panel-pad ocr-view">
      <h2>Szöveg a képeken</h2>
      <p className="muted">
        A képernyőképek, lefotózott iratok, átutalási visszaigazolások szövegét a program felismeri (OCR), így ezek is kereshetők – itt és a
        Keresésben is („képek szövegében is”). Minden képfájlt egyszer olvas be; az eredmény mellett megmarad, melyik felismerő és milyen nyelvvel
        készítette. A felismerés hibázhat (ékezet, kihagyott sor), ezért a találat megnézendő kép: maga a kép a mérvadó.
      </p>
      {error && <p className="notice error">{error}</p>}
      {overview && overview.engines.length === 0 && (
        <p className="notice">Ezen a gépen nincs elérhető szövegfelismerő. Windowson a beépített felismerő a Windows PowerShellen keresztül működik; macOS-en és
          Linuxon telepítsd a Tesseractot (magyar nyelvi adattal), majd nyomd meg a Felismerők újrakeresése gombot.</p>
      )}
      {overview && overview.engines.length > 0 && (
        <div className="ocr-tools">
          <label>Felismerő
            <select value={engineKey} disabled={running} onChange={(e) => {
              const next = overview.engines.find((x) => x.key === e.target.value);
              setEngineKey(e.target.value); if (next) setLanguage(next.default_language);
            }}>
              {overview.engines.map((e) => <option key={e.key} value={e.key}>{e.name}</option>)}
            </select>
          </label>
          <label>Nyelv
            <select value={language} disabled={running} onChange={(e) => setLanguage(e.target.value)}>
              {(engine?.languages ?? []).map((l) => <option key={l} value={l}>{langLabel(l)}</option>)}
            </select>
          </label>
          <label className="check-inline"><input type="checkbox" checked={includeSmall} disabled={running} onChange={(e) => setIncludeSmall(e.target.checked)} /> 4 KB alatti képek is</label>
          <label className="check-inline" title="A már beolvasott képeket is újraolvassa (például a magyar nyelvcsomag telepítése után); a régi eredmény helyére az új kerül">
            <input type="checkbox" checked={redo} disabled={running} onChange={(e) => setRedo(e.target.checked)} /> Mindet újra</label>
          <button type="button" className="link" disabled={running || busy} onClick={() => void load(true)} title="Ha közben telepítettél felismerőt vagy nyelvet">Felismerők újrakeresése</button>
        </div>
      )}
      {engine?.note && <p className="notice">{engine.note}</p>}
      {engine && <p className="muted">{engine.name} · {engine.version}</p>}
      {s && (
        <div className="backups-actions">
          <span><strong>{n(s.read)}</strong> / {n(s.images)} kép beolvasva, ebből <strong>{n(s.with_text)}</strong> szöveges
            {s.errors ? `, ${n(s.errors)} nem olvasható` : ''}.</span>
          {!running && engine && (s.pending + s.errors > 0 || redo) && (
            <button type="button" className="primary" disabled={busy} onClick={start}>
              {redo ? `Mind a ${n(s.images)} kép újraolvasása` : `Felismerés: ${n(s.pending + s.errors)} kép`}</button>
          )}
          {running && job && <>
            <progress max={job.total || 1} value={job.done} />
            <span>{n(job.done)} / {n(job.total)} · {n(job.with_text)} szöveges</span>
            <button type="button" onClick={() => void run(async () => { await apiPost('/ocr/stop', {}); await load(); })}>Megállítás</button>
          </>}
        </div>
      )}
      {job && !running && (
        <p className={`notice${job.status === 'error' ? ' error' : ''}`}>
          Utolsó futás ({ENGINE_LABEL[job.engine] ?? job.engine}, {langLabel(job.language)}): {JOB_LABEL[job.status] ?? job.status} –
          {' '}{n(job.done)} kép, {n(job.with_text)} szöveggel{job.errors ? `, ${n(job.errors)} hibás` : ''}{job.error ? ` · ${job.error}` : ''}
        </p>
      )}
      {s && s.engines_used.length > 0 && (
        <p className="muted">Eredmények forrása: {s.engines_used.map((u) => `${ENGINE_LABEL[u.engine] ?? u.engine} ${langLabel(u.language)} – ${n(u.images)} kép`).join(' · ')}</p>
      )}
      <div className="ocr-search">
        <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder='Keresés a képek szövegében (pl. számla, "holnap délután")'
          aria-label="Keresés a képek szövegében" />
        <ReviewFilter value={review} counts={overview?.review} onChange={setReview} />
      </div>
      {page && <p>{query ? <><strong>{n(page.total)}</strong> kép szövegében szerepel</> : <><strong>{n(page.total)}</strong> képen találtunk szöveget</>}</p>}
      {page && page.total === 0 && <p className="notice">{s && s.read ? 'Nincs találat. Az ékezetek nem számítanak.' : 'Még nincs beolvasott kép: indítsd el a felismerést.'}</p>}
      <ol className="ocr-list">
        {items.map((it) => (
          <li key={it.sha256} className="ocr-item">
            <Thumb sha={it.sha256} />
            <div className="ocr-body">
              <OcrText item={it} terms={terms} onReviewed={() => void load()} />
              <div className="muted ocr-meta">{ENGINE_LABEL[it.engine] ?? it.engine} · {langLabel(it.language)}{it.width ? ` · ${it.width}×${it.height}` : ''}</div>
              <ul>
                {it.places.map((p) => (
                  <li key={`${p.message_id}-${p.name}`}>
                    <button type="button" className="link" title="Megnyitás az idővonalon" onClick={() => focus({ message_id: p.message_id, ts: p.ts, person_id: p.person_id, person: p.person })}>
                      <span className="badge" aria-hidden="true">{PLATFORM_GLYPH[p.platform] ?? '?'}</span> {p.sender || '—'} <span className="muted">{formatTs(p.ts)} · {PLATFORM_LABEL[p.platform] ?? p.platform}</span>
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          </li>
        ))}
      </ol>
      {page && items.length < page.total && (
        <button type="button" disabled={busy} onClick={() => void run(async () => {
          const next = await apiGet<Page>('/ocr/search', params(items.length));
          setMore((m) => [...m, ...next.items]);
        })}>Továbbiak ({n(page.total - items.length)})</button>
      )}
    </section>
  );
}

/** In the message details: the text read from an image attachment, if it was read. */
export function AttachmentOcr({ sha256, name }: { sha256: string; name: string }) {
  const [reading, setReading] = useState<Reading | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    setReading(null);
    apiGet<{ reading: Reading | null }>(`/ocr/text/${sha256}`, {}, controller.signal).then((r) => setReading(r.reading)).catch(() => { /* not shown */ });
    return () => controller.abort();
  }, [sha256]);
  if (!reading || reading.error || !reading.text) return null;
  return (
    <div className="exif-detail">
      <h5>🔤 Felismert szöveg – {name || 'kép'}</h5>
      <pre className="ocr-text">{reading.text}</pre>
      <p className="muted">{ENGINE_LABEL[reading.engine] ?? reading.engine}, {langLabel(reading.language)} · {formatTs(reading.created_at)} · gépi felismerés, a kép a mérvadó
        {' '}<button type="button" className="link" onClick={() => void navigator.clipboard?.writeText(reading.text)}>Másolás</button></p>
      <ReviewPanel kind="image" sha={sha256} initial={reading} onChange={(next) => setReading({ ...reading, ...next })} />
    </div>
  );
}
