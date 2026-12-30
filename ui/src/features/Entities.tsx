import { useEffect, useState } from 'react';
import { AddToReport } from './AddToReport';
import { apiGet } from '../api';
import { formatRange, formatTs, PLATFORM_GLYPH, PLATFORM_LABEL } from '../format';
import { useStore } from '../store';
import { MarkToggle, setMarked } from './Marks';
import { useAction } from './PeopleOps';
import { ExportMenu } from './Export';

export type Kind = 'phone' | 'email' | 'url' | 'iban' | 'account' | 'crypto';
interface Occurrence {
  message_id: number; ts: number; direction: string; sender: string; conversation: string; platform: string;
  person_id: number | null; person: string; raw: string; snippet: string; source?: Source; attachment?: string; review?: '' | 'checked' | 'corrected';
}
type Source = 'message' | 'image' | 'audio';
export interface Entity {
  kind: Kind; value: string; shown: string; count: number; messages: number; persons: number; first_ts: number; last_ts: number;
  senders: string[]; known: string; detail: string; sources?: Source[]; occurrences?: Occurrence[];
}
interface Page { labels: Record<Kind, string>; counts: Partial<Record<Kind, number>>; currencies: Record<string, number>; total: number; items: Entity[] }

const ORDER: Kind[] = ['phone', 'email', 'url', 'iban', 'account', 'crypto'];
export const ICON: Record<Kind, string> = { phone: '📞', email: '✉', url: '🔗', iban: '🏦', account: '🏦', crypto: '₿' };
/** How far a text read from an attachment can be trusted: machine-read, or checked / corrected by the investigator. */
const READ_STATE: Record<string, string> = { '': 'gépi felismerés – a fájl a mérvadó', checked: 'ellenőrzött', corrected: 'javított' };

const PAGE = 200;
/** Where an item was found, when not in the message text itself: machine-read text, which can be wrong by a character. */
const SOURCE_LABEL: Record<Exclude<Source, 'message'>, { icon: string; short: string; long: string }> = {
  image: { icon: '🖼', short: 'képen', long: 'Szöveg a képen' },
  audio: { icon: '🎙', short: 'hangüzenetben', long: 'Hangüzenet átirata' },
};

export function SourceChips({ sources }: { sources?: Source[] }) {
  const machine = (sources ?? []).filter((x): x is Exclude<Source, 'message'> => x !== 'message');
  if (!machine.length) return null;
  return <>{machine.map((x) => (
    <span key={x} className="ent-source" title={`${SOURCE_LABEL[x].long} – a fájl a mérvadó`}>{SOURCE_LABEL[x].icon} {SOURCE_LABEL[x].short}</span>
  ))}</>;
}
const n = (v: number) => v.toLocaleString('hu-HU');

/** The snippet with the found text highlighted (React text nodes only, never HTML). */
function Snippet({ text, raw }: { text: string; raw: string }) {
  const at = text.indexOf(raw);
  if (at < 0) return <span>{text}</span>;
  return <span>{text.slice(0, at)}<mark>{raw}</mark>{text.slice(at + raw.length)}</span>;
}

export function Occurrences({ entity }: { entity: Entity }) {
  const [detail, setDetail] = useState<Entity | null>(null);
  const [error, setError] = useState('');
  const focus = useStore((s) => s.focusMessage);
  const { busy, error: markError, run } = useAction();
  useEffect(() => {
    const controller = new AbortController();
    apiGet<Entity>(`/entities/${entity.kind}/${encodeURIComponent(entity.value)}`, {}, controller.signal).then(setDetail)
      .catch((e: unknown) => { if (!controller.signal.aborted) setError(e instanceof Error ? e.message : String(e)); });
    return () => controller.abort();
  }, [entity.kind, entity.value]);
  if (error) return <p className="notice error">{error}</p>;
  if (!detail?.occurrences) return <p className="notice">Betöltés…</p>;
  const ids = [...new Set(detail.occurrences.map((o) => o.message_id))];
  return (
    <div className="ent-occ">
      <div className="kw-actions">
        <button type="button" disabled={busy} onClick={() => void run(() => setMarked(ids, true))}>★ Mind megjelölése ({n(ids.length)})</button>
        <AddToReport label="Az adat a jelentésbe" items={[{ kind: 'data', ref: `${entity.kind}:${entity.value}` }]} />
        {markError && <span className="notice error">{markError}</span>}
      </div>
      <ol className="kw-hits">
        {detail.occurrences.map((o, i) => (
          <li key={`${o.message_id}:${o.source ?? 'message'}:${i}`} className={`marked-item ${o.direction}`} style={{ ['--p' as string]: `var(--p-${o.platform}, var(--accent))` }}>
            <MarkToggle message={{ id: o.message_id }} />
            <button type="button" className="marked-open" title="Megnyitás az idővonalon"
              onClick={() => focus({ message_id: o.message_id, ts: o.ts, person_id: o.person_id, person: o.person })}>
              <span className="marked-head">
                <span className="badge" aria-hidden="true">{PLATFORM_GLYPH[o.platform] ?? '?'}</span>
                <strong>{o.sender || '—'}</strong>
                <span className="muted">{formatTs(o.ts)} · {PLATFORM_LABEL[o.platform] ?? o.platform}{o.conversation ? ` · ${o.conversation}` : ''}</span>
              </span>
              {o.source && o.source !== 'message' && (
                <span className="ent-occ-source">{SOURCE_LABEL[o.source].icon} {SOURCE_LABEL[o.source].long}{o.attachment ? ` · ${o.attachment}` : ''} – {READ_STATE[o.review ?? '']}</span>
              )}
              <span className="kw-snippet"><Snippet text={o.snippet} raw={o.raw} /></span>
            </button>
          </li>
        ))}
      </ol>
    </div>
  );
}

/** Phone numbers, e-mail and web addresses, bank accounts and crypto addresses found in the messages of the case. */
export function EntitiesView() {
  const [kind, setKind] = useState<Kind | 'all'>('all');
  const [currency, setCurrency] = useState<string | null>(null);
  const [q, setQ] = useState('');
  const [query, setQuery] = useState('');
  const [page, setPage] = useState<Page | null>(null);
  const [more, setMore] = useState<Entity[]>([]);
  const [open, setOpen] = useState<string | null>(null);
  const [error, setError] = useState('');
  const { busy, run } = useAction();
  useEffect(() => { const t = setTimeout(() => setQuery(q.trim()), 300); return () => clearTimeout(t); }, [q]);
  const params = (offset: number) => ({ kind: kind === 'all' ? undefined : kind, currency: kind === 'crypto' && currency ? currency : undefined, q: query || undefined, offset, limit: PAGE });
  useEffect(() => {
    const controller = new AbortController();
    setError('');
    apiGet<Page>('/entities', params(0), controller.signal).then((p) => { setPage(p); setMore([]); setOpen(null); })
      .catch((e: unknown) => { if (!controller.signal.aborted) setError(e instanceof Error ? e.message : String(e)); });
    return () => controller.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [kind, query, currency]);

  const items = page ? [...page.items, ...more] : [];
  const all = Object.values(page?.counts ?? {}).reduce((a, b) => a + (b ?? 0), 0);
  return (
    <section className="panel-pad entities-view">
      <h2>Kinyert adatok</h2>
      <p className="muted">
        Az ügy összes üzenetének szövegéből, valamint a képek szövegéből és a hangüzenetek átiratából (ha már elkészültek): telefonszámok, e-mail- és webcímek, IBAN- és magyar bankszámlaszámok, kriptocímek. A telefonszámok
        egységes alakban (a „06 30 …” és a „+36 30 …” egy szám), a számlaszámok és az IBAN csak érvényes ellenőrzőszámmal. Ahol az ügy tudja, kié
        a szám vagy a cím (fiók, megadott azonosító, névjegyzék), azt is kiírja. A képről vagy hangból gépileg kiolvasott adat (🖼 / 🎙 jelzés)
        tévedhet egy-egy jegyben – a számlaszámnál, IBAN-nál és kriptocímnél ezt az ellenőrzőszám kiszűri, a telefonszámnál nem –, ott a fájl a mérvadó.
      </p>
      <div className="notes-tools">
        <div className="seg-switch" role="tablist" aria-label="Fajta">
          <button type="button" role="tab" aria-selected={kind === 'all'} className={kind === 'all' ? 'on' : ''} onClick={() => { setKind('all'); setCurrency(null); }}>Mind <span className="count">{page ? n(all) : '…'}</span></button>
          {ORDER.filter((k) => page?.counts[k]).map((k) => (
            <button key={k} type="button" role="tab" aria-selected={kind === k} className={kind === k ? 'on' : ''} onClick={() => { setKind(k); setCurrency(null); }}>
              {ICON[k]} {page?.labels[k]} <span className="count">{n(page?.counts[k] ?? 0)}</span>
            </button>
          ))}
        </div>
        <input type="search" className="notes-filter" placeholder="Keresés (szám, cím, név…)" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Keresés a kinyert adatokban" />
        <ExportMenu disabled={!page?.total} request={{ kind: 'entities', entity_kind: kind === 'all' ? undefined : kind, currency: kind === 'crypto' ? currency ?? undefined : undefined, search: query }} />
      </div>
      {kind === 'crypto' && page && Object.keys(page.currencies).length > 0 && (
        <div className="seg-switch" role="tablist" aria-label="Pénznem">
          <button type="button" role="tab" aria-selected={!currency} className={!currency ? 'on' : ''} onClick={() => setCurrency(null)}>Minden pénznem</button>
          {Object.entries(page.currencies).sort((a, b) => b[1] - a[1]).map(([c, count]) => (
            <button key={c} type="button" role="tab" aria-selected={currency === c} className={currency === c ? 'on' : ''} onClick={() => setCurrency(c)}>
              {c} <span className="count">{n(count)}</span>
            </button>
          ))}
        </div>
      )}
      {kind === 'crypto' && (
        <p className="muted">
          A címeket pénznemenként ellenőrzi (ellenőrzőösszeg, hossz). Az „Ethereum / EVM” cím ugyanúgy néz ki minden ilyen láncon (pl. USDT ERC-20,
          BNB Chain, Polygon); a Tron-cím gyakran USDT. Solana-címet csak akkor vesz fel, ha az üzenetben a „solana”/„sol” szó is szerepel.
          A kriptós szavakra (tőzsde, tárca, seed…) a <em>Kulcsszólisták</em> oldalon a „+ Kész lista” menüből kész „Kriptovaluta” lista hozható létre.
        </p>
      )}
      {error && <p className="notice error">{error}</p>}
      {!page && !error && <p className="notice">Az üzenetek átnézése…</p>}
      {page && page.total === 0 && <p className="notice">Nincs ilyen adat.</p>}
      {items.length > 0 && (
        <table className="entities">
          <thead><tr><th>Adat</th><th>Kié</th><th className="num">Üzenet</th><th className="num">Személy</th><th>Időszak</th></tr></thead>
          <tbody>
            {items.map((e) => {
              const key = `${e.kind}:${e.value}`;
              return [
                <tr key={key} className={`ent-row${open === key ? ' open' : ''}`} onClick={() => setOpen(open === key ? null : key)} tabIndex={0}
                  onKeyDown={(ev) => { if (ev.key === 'Enter') setOpen(open === key ? null : key); }} aria-expanded={open === key}>
                  <td><span className="ent-kind" title={page?.labels[e.kind]}>{ICON[e.kind]}</span> <span className="mono">{e.shown}</span>
                    {e.kind === 'phone' && <span className="muted"> · +{e.value}</span>}
                    {e.detail && <span className="ent-currency">{e.detail}</span>}
                    <SourceChips sources={e.sources} /> <AddToReport compact items={[{ kind: 'data', ref: `${e.kind}:${e.value}` }]} /></td>
                  <td>{e.known ? <span className="ent-known">{e.known}</span> : <span className="muted">—</span>}</td>
                  <td className="num">{n(e.messages)}</td>
                  <td className="num">{n(e.persons)}</td>
                  <td className="muted">{formatRange(e.first_ts, e.last_ts)}</td>
                </tr>,
                open === key ? <tr key={`${key}:occ`} className="ent-detail"><td colSpan={5}><Occurrences entity={e} /></td></tr> : null,
              ];
            })}
          </tbody>
        </table>
      )}
      {page && items.length < page.total && (
        <button type="button" disabled={busy} onClick={() => void run(async () => {
          const next = await apiGet<Page>('/entities', params(items.length));
          setMore((m) => [...m, ...next.items]);
        })}>Továbbiak ({n(page.total - items.length)})</button>
      )}
    </section>
  );
}
