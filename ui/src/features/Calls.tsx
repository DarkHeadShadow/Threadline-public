import { useEffect, useState } from 'react';
import { AddToReport } from './AddToReport';
import { apiGet } from '../api';
import { formatRange, formatTs, PLATFORM_GLYPH, PLATFORM_LABEL } from '../format';
import { useStore } from '../store';
import { useAction } from './PeopleOps';
import { whoParams, type Who } from './who';
import { ExportMenu } from './Export';

interface Totals { calls: number; outgoing: number; incoming: number; answered: number; missed: number; unknown: number; duration_s: number; first_ts: number | null; last_ts: number | null }
interface PersonCalls extends Totals { person_id: number | null; person: string }
interface Call {
  message_id: number; ts: number; platform: string; conversation: string; is_group: boolean; person_id: number | null; person: string;
  caller: string; outgoing: boolean | null; status: 'answered' | 'missed' | 'unknown'; duration_s: number | null;
}
interface Month { month: string; calls: number; outgoing: number; incoming: number; missed: number }
interface Page { totals: Totals; persons: PersonCalls[]; months: Month[]; filtered: number; items: Call[] }

const PAGE = 100;
const MONTHS = ['jan.', 'febr.', 'márc.', 'ápr.', 'máj.', 'jún.', 'júl.', 'aug.', 'szept.', 'okt.', 'nov.', 'dec.'];
const STATUS: Record<Call['status'], string> = { answered: 'fogadott', missed: 'nem fogadott', unknown: 'időtartam nélkül' };

export function formatDuration(seconds: number): string {
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  const s = seconds % 60;
  return h ? `${h} ó ${m} p` : m ? `${m}:${String(s).padStart(2, '0')}` : `${s} mp`;
}
const n = (v: number) => v.toLocaleString('hu-HU');

/** Calls of the case or of one / several people: totals, per month, per person, and the list. */
export function CallsView({ personId }: { personId?: Who }) {
  const [direction, setDirection] = useState<'' | 'in' | 'out'>('');
  const [status, setStatus] = useState<'' | Call['status']>('');
  const [person, setPerson] = useState<PersonCalls | null>(null);
  const [page, setPage] = useState<Page | null>(null);
  const [more, setMore] = useState<Call[]>([]);
  const [error, setError] = useState('');
  const focus = useStore((s) => s.focusMessage);
  const openPerson = useStore((s) => s.openPerson);
  const { busy, run } = useAction();
  const scope = personId !== undefined ? whoParams(personId) : person?.person_id != null ? { person_id: person.person_id } : {};
  const params = (offset: number) => ({ ...scope, direction: direction || undefined, status: status || undefined, offset, limit: PAGE });
  const key = JSON.stringify(params(0));

  useEffect(() => {
    const controller = new AbortController();
    setError('');
    apiGet<Page>('/calls', params(0), controller.signal).then((p) => { setPage(p); setMore([]); })
      .catch((e: unknown) => { if (!controller.signal.aborted) setError(e instanceof Error ? e.message : String(e)); });
    return () => controller.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);

  if (error) return <p className="notice error">{error}</p>;
  if (!page) return <p className="notice">Betöltés…</p>;
  const t = page.totals;
  if (!t.calls) return <p className="notice">{personId !== undefined ? 'Ebben a nézetben nincs hívás.' : 'Az ügyben nincs hívásadat.'} A hívásokat a Telegram- és a Messenger-export rögzíti.</p>;
  const items = [...page.items, ...more];
  const top = Math.max(1, ...page.months.map((m) => m.calls));
  const unknownDirection = t.calls - t.outgoing - t.incoming;
  return (
    <div className="calls-view">
      <div className="call-tiles">
        <div><span>Hívás</span><strong>{n(t.calls)}</strong></div>
        <div><span>A tulajdonos hívott</span><strong>{n(t.outgoing)}</strong></div>
        <div><span>Őt hívták</span><strong>{n(t.incoming)}</strong></div>
        {unknownDirection > 0 && <div title="A hívó neve egyik oldalhoz sem köthető (a tulajdonos neve nem ismert ezen a csatornán)"><span>Ismeretlen irány</span><strong>{n(unknownDirection)}</strong></div>}
        <div><span>Fogadott</span><strong>{n(t.answered)}</strong></div>
        <div><span>Nem fogadott</span><strong>{n(t.missed)}</strong></div>
        {t.unknown > 0 && <div title="Az export nem ad sem időtartamot, sem „nem fogadott” jelzést (pl. letették, mielőtt felvették volna)"><span>Időtartam nélkül</span><strong>{n(t.unknown)}</strong></div>}
        <div><span>Beszélgetési idő</span><strong>{formatDuration(t.duration_s)}</strong></div>
      </div>
      <ExportMenu request={{
        kind: 'calls', ...(personId !== undefined ? (Array.isArray(personId) ? { person_ids: personId } : { person_id: personId }) : person?.person_id != null ? { person_id: person.person_id } : {}),
        call_direction: direction || undefined, status: status || undefined,
      }} />
      <p className="muted calls-note">
        Ki hívott: a küldő neve alapján (ha a tulajdonos ezen a néven ír üzenetet ugyanazon a csatornán, ő hívott). Fogadott: van időtartama;
        nem fogadott: az export így jelöli (Telegram: nem fogadott vagy foglalt). Messenger-hívásnál csak az időtartam ismert.
      </p>

      {page.months.length > 1 && (
        <details className="calls-months">
          <summary>Havonta ({page.months.length} hónap)</summary>
          <table>
            <thead><tr><th>Hónap</th><th className="num">Tulajdonos hívott</th><th className="num">Őt hívták</th><th className="num">Nem fogadott</th><th className="num">Összesen</th><th /></tr></thead>
            <tbody>
              {page.months.map((m) => {
                const [y, mo] = m.month.split('-');
                const total = m.calls;
                return (
                  <tr key={m.month}>
                    <td>{y}. {MONTHS[Number(mo) - 1]}</td>
                    <td className="num">{m.outgoing ? n(m.outgoing) : '–'}</td>
                    <td className="num">{m.incoming ? n(m.incoming) : '–'}</td>
                    <td className="num">{m.missed ? n(m.missed) : '–'}</td>
                    <td className="num">{total ? n(total) : '–'}</td>
                    <td className="bar-cell"><div className="call-bar" style={{ width: `${(100 * total) / top}%` }} title={`${n(total)} hívás`} /></td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </details>
      )}

      {personId === undefined && page.persons.length > 0 && (
        <table className="call-persons">
          <thead><tr><th>Személy</th><th className="num">Hívás</th><th className="num">Tulajdonos hívott</th><th className="num">Őt hívták</th><th className="num">Nem fogadott</th><th className="num">Idő</th><th>Időszak</th></tr></thead>
          <tbody>
            {page.persons.map((p) => (
              <tr key={String(p.person_id)} className={person?.person_id === p.person_id ? 'on' : ''}>
                <td>
                  <button type="button" className="link" title="Csak az ő hívásai" onClick={() => setPerson(person?.person_id === p.person_id ? null : p)}>{p.person}</button>
                  {p.person_id !== null && <button type="button" className="link small" title="Az idővonala" onClick={() => openPerson(p.person_id as number, p.person)}>↗</button>}
                </td>
                <td className="num">{n(p.calls)}</td><td className="num">{n(p.outgoing)}</td><td className="num">{n(p.incoming)}</td>
                <td className="num">{n(p.missed)}</td><td className="num">{formatDuration(p.duration_s)}</td>
                <td className="muted">{formatRange(p.first_ts, p.last_ts)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      <div className="notes-tools">
        <select value={direction} aria-label="Ki hívott" onChange={(e) => setDirection(e.target.value as typeof direction)}>
          <option value="">Mindkét irány</option><option value="out">A tulajdonos hívott</option><option value="in">Őt hívták</option>
        </select>
        <select value={status} aria-label="Állapot" onChange={(e) => setStatus(e.target.value as typeof status)}>
          <option value="">Minden hívás</option><option value="answered">Fogadott</option><option value="missed">Nem fogadott</option><option value="unknown">Időtartam nélkül</option>
        </select>
        {person && <span>Személy: <strong>{person.person}</strong> <button type="button" className="link" onClick={() => setPerson(null)}>×</button></span>}
        <span className="muted">{n(page.filtered)} hívás</span>
      </div>
      <ol className="call-list">
        {items.map((c) => (
          <li key={c.message_id} className={`call-${c.status}`}>
            <AddToReport compact items={[{ kind: 'message', ref: String(c.message_id) }]} />
            <button type="button" className="marked-open" title="Megnyitás az idővonalon"
              onClick={() => focus({ message_id: c.message_id, ts: c.ts, person_id: c.person_id, person: c.person })}>
              <span className="marked-head">
                <span className="call-dir" aria-label={c.outgoing === null ? 'ismeretlen irány' : c.outgoing ? 'kimenő' : 'bejövő'}>{c.outgoing === null ? '•' : c.outgoing ? '↗' : '↙'}</span>
                <span className="badge" aria-hidden="true">{PLATFORM_GLYPH[c.platform] ?? '?'}</span>
                <strong>{c.person || '—'}</strong>
                <span className="muted">{formatTs(c.ts)} · {PLATFORM_LABEL[c.platform] ?? c.platform}{c.is_group ? ` · ${c.conversation} (csoport)` : ''} · hívó: {c.caller || '—'}</span>
                <span className="call-status">{c.status === 'answered' && c.duration_s !== null ? formatDuration(c.duration_s) : STATUS[c.status]}</span>
              </span>
            </button>
          </li>
        ))}
      </ol>
      {items.length < page.filtered && (
        <button type="button" disabled={busy} onClick={() => void run(async () => {
          const next = await apiGet<Page>('/calls', params(items.length));
          setMore((m) => [...m, ...next.items]);
        })}>Továbbiak ({n(page.filtered - items.length)})</button>
      )}
    </div>
  );
}

export function CallsPage() {
  return (
    <section className="panel-pad">
      <h2>Hívások</h2>
      <CallsView />
    </section>
  );
}
