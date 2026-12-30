import { useEffect, useRef, useState } from 'react';
import { apiGet, apiPost, attachmentUrl, loadMediaKey } from '../api';
import { formatBytes, formatTs, PLATFORM_GLYPH, PLATFORM_LABEL } from '../format';
import { useStore } from '../store';
import { useAttachmentUrl } from './Attachments';
import { useAction } from './PeopleOps';
import { dhash, meanColour, toGrey } from './similarUtil';

interface Place { message_id: number; ts: number; sender: string; direction: string; platform: string; conversation: string; person_id: number | null; person: string; name: string }
interface SimilarImage { sha256: string; hash: string; size: number | null; mime: string; places: Place[] }
interface Group { images: SimilarImage[]; distance: number; first_ts: number; conversations: number; persons: number }
interface Stats { hashed: number; flat: number; errors: number; missing: number; groups: number }
interface Page { stats: Stats; total: number; groups: Group[] }

const PAGE = 30;
const PARALLEL = 4;
const n = (v: number) => v.toLocaleString('hu-HU');

/** The 9×8 grey thumbnail of an image, decoded and resampled by the browser engine itself. */
async function fingerprint(sha: string): Promise<string> {
  const url = attachmentUrl(sha);
  if (!url) return 'error';
  try {
    const response = await fetch(url);
    if (!response.ok) return 'error';
    const bitmap = await createImageBitmap(await response.blob(), { resizeWidth: 9, resizeHeight: 8, resizeQuality: 'high' });
    const canvas = new OffscreenCanvas(9, 8);
    const context = canvas.getContext('2d');
    if (!context) return 'error';
    context.drawImage(bitmap, 0, 0);
    bitmap.close();
    const pixels = context.getImageData(0, 0, 9, 8).data;
    const bits = dhash(toGrey(pixels));
    return bits === 'flat' ? bits : `${bits}:${meanColour(pixels)}`;
  } catch {
    return 'error';
  }
}

/** Works through the images without a fingerprint, a few at a time, sending the results in batches. */
function useHashing(onDone: () => void) {
  const [progress, setProgress] = useState<{ done: number; total: number } | null>(null);
  const [error, setError] = useState('');
  const stop = useRef(false);
  const start = async () => {
    stop.current = false;
    setError('');
    try {
      await loadMediaKey();
      const { items } = await apiGet<{ items: { sha256: string }[] }>('/images/to-hash');
      setProgress({ done: 0, total: items.length });
      let next = 0;
      let done = 0;
      let batch: Record<string, string> = {};
      const flush = async () => {
        if (!Object.keys(batch).length) return;
        const sending = batch;
        batch = {};
        await apiPost('/images/hashes', { items: sending });
      };
      const worker = async () => {
        while (!stop.current && next < items.length) {
          const item = items[next++];
          const value = await fingerprint(item.sha256);       // awaited first: `batch` may be a new object by then
          batch[item.sha256] = value;
          done += 1;
          if (done % 20 === 0) setProgress({ done, total: items.length });
          if (Object.keys(batch).length >= 100) await flush();
        }
      };
      await Promise.all(Array.from({ length: PARALLEL }, worker));
      await flush();
      setProgress({ done, total: items.length });
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setProgress(null);
      onDone();
    }
  };
  return { progress, error, start, stop: () => { stop.current = true; } };
}

function Thumb({ sha }: { sha: string }) {
  const url = useAttachmentUrl(sha);
  return url ? <img className="similar-thumb" src={url} alt="" loading="lazy" /> : <span className="similar-thumb" />;
}

/** Pictures that look alike without being the same file: resized, recompressed, cropped copies. */
export function SimilarView() {
  const [distance, setDistance] = useState(8);
  const [sameColour, setSameColour] = useState(true);
  const [hideSmall, setHideSmall] = useState(true);
  const [revision, setRevision] = useState(0);
  const [page, setPage] = useState<Page | null>(null);
  const [more, setMore] = useState<Group[]>([]);
  const [error, setError] = useState('');
  const focus = useStore((s) => s.focusMessage);
  const { busy, run } = useAction();
  const hashing = useHashing(() => setRevision((r) => r + 1));
  const params = (offset: number) => ({ max_distance: distance, hide_small: hideSmall, same_colour: sameColour, offset, limit: PAGE });
  useEffect(() => {
    const controller = new AbortController();
    setError('');
    apiGet<Page>('/images/similar', params(0), controller.signal).then((p) => { setPage(p); setMore([]); })
      .catch((e: unknown) => { if (!controller.signal.aborted) setError(e instanceof Error ? e.message : String(e)); });
    return () => controller.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [distance, hideSmall, sameColour, revision]);
  const groups = page ? [...page.groups, ...more] : [];
  const s = page?.stats;
  return (
    <section className="panel-pad similar-view">
      <h2>Hasonló képek</h2>
      <p className="muted">
        Ugyanaz a kép más fájlként: átméretezve, újratömörítve, kicsit levágva vagy világosítva – például ha egy fotót több csatornán, több
        embernek továbbítottak. (A bájtra azonos fájlokat az <em>Azonos fájlok</em> oldal mutatja.) A program minden képből egy képi
        ujjlenyomatot számol; minél kisebb a küszöb, annál szigorúbb az egyezés. Találat: megnézendő nyom, nem bizonyíték arra, hogy ugyanaz a kép.
      </p>
      {s && (
        <div className="backups-actions">
          <span><strong>{n(s.hashed)}</strong> kép elemezve{s.flat ? `, ${n(s.flat)} részletszegény (kihagyva)` : ''}{s.errors ? `, ${n(s.errors)} nem olvasható` : ''}.</span>
          {s.missing > 0 && !hashing.progress && <button type="button" className="primary" onClick={() => void hashing.start()}>Elemzés: még {n(s.missing)} kép</button>}
          {hashing.progress && <>
            <progress max={hashing.progress.total || 1} value={hashing.progress.done} />
            <span>{n(hashing.progress.done)} / {n(hashing.progress.total)}</span>
            <button type="button" onClick={hashing.stop}>Megállítás</button>
          </>}
          {hashing.error && <span className="notice error">{hashing.error}</span>}
        </div>
      )}
      <div className="similar-tools">
        <label>Küszöb: legfeljebb <strong>{distance}</strong> eltérő bit (64-ből)
          <input type="range" min={0} max={12} value={distance} onChange={(e) => setDistance(Number(e.target.value))} />
        </label>
        <label className="check-inline" title="Kikapcsolva az átszínezett változatok is párt kapnak (de az azonos elrendezésű, más színű képek is)">
          <input type="checkbox" checked={sameColour} onChange={(e) => setSameColour(e.target.checked)} /> Színre is hasonlítson</label>
        <label className="check-inline"><input type="checkbox" checked={hideSmall} onChange={(e) => setHideSmall(e.target.checked)} /> 10 KB alatti képek (matricák) nélkül</label>
      </div>
      {error && <p className="notice error">{error}</p>}
      {!page && !error && <p className="notice">Betöltés…</p>}
      {page && page.total === 0 && <p className="notice">{s && s.hashed ? 'Ezzel a küszöbbel nincs hasonló kép.' : 'Még nincs elemzett kép: indítsd el az elemzést.'}</p>}
      {page && page.total > 0 && <p><strong>{n(page.total)}</strong> csoport</p>}
      <ol className="similar-list">
        {groups.map((g) => (
          <li key={g.images.map((i) => i.sha256).join()} className="similar-group">
            <div className="muted">{g.images.length} különböző fájl · {g.conversations} beszélgetés · {g.persons} személy · eltérés ≤ {g.distance} bit · első: {formatTs(g.first_ts)}</div>
            <div className="similar-images">
              {g.images.map((img) => (
                <div key={img.sha256} className="similar-image">
                  <Thumb sha={img.sha256} />
                  <div className="muted similar-meta" title={`SHA-256: ${img.sha256}\nképi ujjlenyomat: ${img.hash}`}>{formatBytes(img.size)} · {img.mime || 'kép'}</div>
                  <ul>
                    {img.places.map((p) => (
                      <li key={`${p.message_id}-${p.name}`}>
                        <button type="button" className="link" title="Megnyitás az idővonalon" onClick={() => focus({ message_id: p.message_id, ts: p.ts, person_id: p.person_id, person: p.person })}>
                          <span className="badge" aria-hidden="true">{PLATFORM_GLYPH[p.platform] ?? '?'}</span> {p.sender || '—'} <span className="muted">{formatTs(p.ts)} · {PLATFORM_LABEL[p.platform] ?? p.platform}</span>
                        </button>
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
            </div>
          </li>
        ))}
      </ol>
      {page && groups.length < page.total && (
        <button type="button" disabled={busy} onClick={() => void run(async () => {
          const next = await apiGet<Page>('/images/similar', params(groups.length));
          setMore((m) => [...m, ...next.groups]);
        })}>Továbbiak ({n(page.total - groups.length)})</button>
      )}
    </section>
  );
}
