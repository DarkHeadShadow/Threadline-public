import { useEffect, useState } from 'react';
import { apiGet } from '../api';
import { formatTs, PLATFORM_GLYPH, PLATFORM_LABEL } from '../format';
import { useStore } from '../store';
import { useAttachmentUrl } from './Attachments';
import { useAction } from './PeopleOps';
import { deltaText } from './exifUtil';
import { ExportMenu } from './Export';

export interface Exif {
  make: string; model: string; software: string; lens: string; serial: string; unique_id: string; artist: string; copyright: string;
  description: string; taken: string; taken_offset: string; taken_ts: number | null; taken_zone_known: boolean; modified: string;
  width: number | null; height: number | null; orientation: number | null;
  gps_lat: number | null; gps_lon: number | null; gps_alt: number | null; gps_ts: number | null;
}
interface ImageMeta {
  attachment_id: number; sha256: string; name: string; message_id: number; ts: number; direction: string; sender: string; platform: string;
  conversation: string; person_id: number | null; person: string; exif: Exif; delta_ms: number | null; flags: string[];
}
interface Page { checked: number; counts: Record<string, number>; devices: [string, number][]; total: number; items: ImageMeta[] }

const FLAGS: [string, string, string][] = [
  ['gps', '📍 Helyadattal', 'A képben GPS-koordináta van.'],
  ['later', '⚠ Később készült, mint elküldték', 'A kép szerinti készítési idő a küldés utáni: a dátumot átírták, vagy a készülék órája rossz volt.'],
  ['old', '🕰 Régebbi kép (30+ nap)', 'Legalább 30 nappal a küldés előtt készült: nem „friss” fotó.'],
  ['edited', '✎ Szerkesztőprogrammal', 'Szoftver van megadva, de készülék nincs: valószínűleg szerkesztett vagy mentett kép.'],
];
const PAGE = 100;
const n = (v: number) => v.toLocaleString('hu-HU');

const coords = (e: Exif) => `${e.gps_lat?.toFixed(6)}, ${e.gps_lon?.toFixed(6)}`;
const device = (e: Exif) => [e.make, e.model].filter(Boolean).join(' ');

/** The metadata rows of one image (definition list), shared by the list and the message details. */
export function ExifRows({ exif, sentTs, deltaMs }: { exif: Exif; sentTs?: number; deltaMs?: number | null }) {
  const [copied, setCopied] = useState(false);
  const delta = deltaMs ?? (sentTs !== undefined && exif.taken_ts !== null ? sentTs - exif.taken_ts : null);
  return (
    <dl className="exif-rows">
      {exif.taken && <>
        <dt>Készült</dt>
        <dd>
          {exif.taken_ts !== null ? formatTs(exif.taken_ts) : exif.taken}
          {exif.taken_zone_known ? <span className="muted"> ({exif.taken_offset})</span>
            : <span className="muted" title="A kép nem tartalmaz időzónát; magyar időként olvasva. Külföldön készült képnél órákkal eltérhet."> (időzóna nélkül)</span>}
          {delta !== null && <div className={delta < -600_000 ? 'exif-warn' : 'muted'}>{deltaText(delta)}</div>}
        </dd>
      </>}
      {device(exif) && <><dt>Készülék</dt><dd>{device(exif)}</dd></>}
      {exif.lens && <><dt>Objektív</dt><dd>{exif.lens}</dd></>}
      {exif.serial && <><dt>Sorozatszám</dt><dd className="mono">{exif.serial}</dd></>}
      {exif.software && <><dt>Szoftver</dt><dd>{exif.software}</dd></>}
      {exif.modified && exif.modified !== exif.taken && <><dt>Módosítva</dt><dd className="mono">{exif.modified}</dd></>}
      {exif.artist && <><dt>Szerző</dt><dd>{exif.artist}</dd></>}
      {exif.copyright && <><dt>Jogtulajdonos</dt><dd>{exif.copyright}</dd></>}
      {exif.description && <><dt>Leírás</dt><dd>{exif.description}</dd></>}
      {exif.unique_id && <><dt>Képazonosító</dt><dd className="mono">{exif.unique_id}</dd></>}
      {exif.width && exif.height && <><dt>Méret</dt><dd>{exif.width} × {exif.height}</dd></>}
      {exif.gps_lat !== null && <>
        <dt>Hely (GPS)</dt>
        <dd>
          <span className="mono">{coords(exif)}</span>{exif.gps_alt !== null && <span className="muted"> · {exif.gps_alt} m</span>}
          {' '}<button type="button" className="link" onClick={() => { void navigator.clipboard?.writeText(coords(exif)); setCopied(true); }}>{copied ? 'Másolva' : 'Másolás'}</button>
          {exif.gps_ts !== null && <div className="muted">GPS-idő: {formatTs(exif.gps_ts)}</div>}
        </dd>
      </>}
    </dl>
  );
}

/** In the message details: the metadata of an image attachment, fetched when shown. */
export function AttachmentExif({ sha256, name, sentTs }: { sha256: string; name: string; sentTs: number }) {
  const [state, setState] = useState<{ exif: Exif | null } | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    setState(null);
    apiGet<{ exif: Exif | null }>(`/images/exif/${sha256}`, {}, controller.signal).then(setState).catch(() => { /* not shown */ });
    return () => controller.abort();
  }, [sha256]);
  if (!state) return null;
  return (
    <div className="exif-detail">
      <h5>📷 Metaadatok – {name || 'kép'}</h5>
      {state.exif ? <ExifRows exif={state.exif} sentTs={sentTs} />
        : <p className="muted">Nincs benne metaadat (EXIF). A legtöbb üzenetküldő küldéskor törli.</p>}
    </div>
  );
}

function Thumb({ sha }: { sha: string }) {
  const url = useAttachmentUrl(sha);
  return url ? <img className="exif-thumb" src={url} alt="" loading="lazy" /> : <span className="exif-thumb" />;
}

/** Every image of the case with metadata: device, time taken vs sent, location. */
export function ImagesMetaView() {
  const [flag, setFlag] = useState<string | null>(null);
  const [q, setQ] = useState('');
  const [query, setQuery] = useState('');
  const [page, setPage] = useState<Page | null>(null);
  const [more, setMore] = useState<ImageMeta[]>([]);
  const [error, setError] = useState('');
  const focus = useStore((s) => s.focusMessage);
  const { busy, run } = useAction();
  useEffect(() => { const t = setTimeout(() => setQuery(q.trim()), 300); return () => clearTimeout(t); }, [q]);
  const params = (offset: number) => ({ flag: flag ?? undefined, q: query || undefined, offset, limit: PAGE });
  useEffect(() => {
    const controller = new AbortController();
    setError('');
    apiGet<Page>('/images/meta', params(0), controller.signal).then((p) => { setPage(p); setMore([]); })
      .catch((e: unknown) => { if (!controller.signal.aborted) setError(e instanceof Error ? e.message : String(e)); });
    return () => controller.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [flag, query]);
  const items = page ? [...page.items, ...more] : [];
  return (
    <section className="panel-pad images-meta-view">
      <h2>Képek metaadatai</h2>
      <p className="muted">
        A képekbe a fényképezőgép vagy a telefon beírhatja, mikor és mivel készültek, és hol (GPS). Ez itt összevethető azzal, mikor küldték el
        a képet. A Messenger és a WhatsApp küldéskor szinte mindig törli ezeket; ahol megmaradtak (pl. Telegram „fájlként” küldve, e-mail,
        telefonmentés), ott sokat elárulhatnak. Ha nincs metaadat, az nem jelent semmit.
      </p>
      {page && <p><strong>{n(page.checked)}</strong> képből <strong>{n(page.counts.all ?? 0)}</strong> esetben van metaadat{query ? ' (a keresésnek megfelelően)' : ''}.</p>}
      <div className="notes-tools">
        <div className="seg-switch" role="tablist" aria-label="Szűrés">
          <button type="button" role="tab" aria-selected={!flag} className={!flag ? 'on' : ''} onClick={() => setFlag(null)}>Mind <span className="count">{page ? n(page.counts.all ?? 0) : '…'}</span></button>
          {FLAGS.map(([key, label, title]) => (
            <button key={key} type="button" role="tab" aria-selected={flag === key} className={flag === key ? 'on' : ''} title={title} onClick={() => setFlag(key)}>
              {label} <span className="count">{n(page?.counts[key] ?? 0)}</span>
            </button>
          ))}
        </div>
        <input type="search" className="notes-filter" placeholder="Keresés (készülék, szoftver, név…)" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Keresés a képek metaadataiban" />
        <ExportMenu disabled={!page?.total} request={{ kind: 'images', flag: flag ?? undefined, search: query }} />
      </div>
      {page && page.devices.length > 0 && (
        <div className="exif-devices" aria-label="Készülékek">
          <span className="muted">Készülékek:</span>
          {page.devices.map(([d, count]) => (
            <button key={d} type="button" className={`chip${query === d ? ' on' : ''}`} onClick={() => setQ(query === d ? '' : d)}>{d} <span className="count">{n(count)}</span></button>
          ))}
        </div>
      )}
      {error && <p className="notice error">{error}</p>}
      {!page && !error && <p className="notice">A képek átnézése… (először néhány másodperc)</p>}
      {page && page.total === 0 && <p className="notice">Nincs ilyen kép.</p>}
      <ol className="exif-list">
        {items.map((i) => (
          <li key={i.attachment_id} className={i.flags.includes('later') ? 'warn' : ''}>
            <Thumb sha={i.sha256} />
            <div className="exif-main">
              <button type="button" className="link exif-open" title="Megnyitás az idővonalon"
                onClick={() => focus({ message_id: i.message_id, ts: i.ts, person_id: i.person_id, person: i.person })}>
                <span className="badge" aria-hidden="true">{PLATFORM_GLYPH[i.platform] ?? '?'}</span> <strong>{i.sender || '—'}</strong>
                <span className="muted"> · elküldve {formatTs(i.ts)} · {PLATFORM_LABEL[i.platform] ?? i.platform}{i.conversation ? ` · ${i.conversation}` : ''}</span>
              </button>
              <div className="muted exif-name">{i.name}</div>
              <ExifRows exif={i.exif} deltaMs={i.delta_ms} />
            </div>
          </li>
        ))}
      </ol>
      {page && items.length < page.total && (
        <button type="button" disabled={busy} onClick={() => void run(async () => {
          const next = await apiGet<Page>('/images/meta', params(items.length));
          setMore((m) => [...m, ...next.items]);
        })}>Továbbiak ({n(page.total - items.length)})</button>
      )}
    </section>
  );
}
