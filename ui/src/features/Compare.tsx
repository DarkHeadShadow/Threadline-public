import { useEffect, useState } from 'react';
import { AddToReport, figureRef } from './AddToReport';
import { TermChips } from './Terms';
import type { Person } from '../api';
import { formatRange, formatTs, PLATFORM_LABEL } from '../format';
import { useStore } from '../store';
import { type Precision, whenText } from './chronologyUtil';
import { useApi } from './Views';

interface Side { id: number; name: string; messages: number; from_them: number; first_ts: number | null; last_ts: number | null; platforms: Record<string, number>; active_days: number; marked: number }
interface Mention { message_id: number; ts: number; sender: string; what: string; how: 'név' | 'azonosító'; snippet: string }
interface Mentions { total: number; names: string[]; identifiers: number; items: Mention[] }
interface Comparison {
  words: { word: string; a: number; b: number; rest: number; z: number }[];
  a: Side; b: Side;
  months: { month: string; a: number; b: number }[];
  overlap: { from_ts: number | null; to_ts: number | null; both_days: number; first_both_day: string | null; last_both_day: string | null };
  groups: { id: number; title: string; platform: string; a_messages: number; b_messages: number }[];
  interplay: { a_after_b: number; b_after_a: number; window_minutes: number };
  shared: { kind: string; value: string; shown: string; known: string; persons: number; a: { messages: number; from_them: number; first_ts: number }; b: { messages: number; from_them: number; first_ts: number } }[];
  mentions: { a_names_b: Mentions; b_names_a: Mentions };
  events: { id: number; ts: number; precision: Precision; end_ts: number | null; title: string }[];
}

const n = (v: number) => v.toLocaleString('hu-HU');
// two categorical slots, checked for colour-blind separation on the dark surface (blue, orange)
const COLOR_A = '#338ced';
const COLOR_B = '#e76624';
const KIND_ICON: Record<string, string> = { phone: '📞', email: '✉', url: '🔗', iban: '🏦', account: '🏦', crypto: '₿' };

/** Both persons' messages per month as two lines; hovering a month shows both numbers. */
function MonthChart({ data }: { data: Comparison }) {
  const months = data.months;
  if (months.length < 2) return null;
  const W = 900, H = 200, L = 44, B = 22, T = 10;
  const top = Math.max(1, ...months.map((m) => Math.max(m.a, m.b)));
  const x = (i: number) => L + (i * (W - L - 8)) / (months.length - 1);
  const y = (v: number) => T + (H - T - B) * (1 - v / top);
  const line = (k: 'a' | 'b') => months.map((m, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(m[k]).toFixed(1)}`).join(' ');
  const step = (W - L - 8) / (months.length - 1);
  return (
    <figure className="cmp-chart">
      <div className="cmp-legend">
        <span><i style={{ background: COLOR_A }} /> {data.a.name}</span>
        <span><i style={{ background: COLOR_B }} /> {data.b.name}</span>
        <AddToReport label="Ábra a jelentésbe" items={[{ kind: 'figure', ref: figureRef({ kind: 'compare', a: Math.min(data.a.id, data.b.id), b: Math.max(data.a.id, data.b.id) }) }]} />
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`Üzenetek havonta: ${data.a.name} és ${data.b.name}`}>
        {[0, 0.5, 1].map((f) => (
          <g key={f}>
            <line x1={L} x2={W - 8} y1={y(top * f)} y2={y(top * f)} className="cmp-grid" />
            <text x={L - 6} y={y(top * f) + 4} textAnchor="end" className="cmp-axis">{n(Math.round(top * f))}</text>
          </g>
        ))}
        {months.map((m, i) => (m.month.endsWith('-01') || i === 0) && <text key={m.month} x={x(i)} y={H - 6} className="cmp-axis">{m.month.slice(0, 4)}</text>)}
        <path d={line('a')} fill="none" stroke={COLOR_A} strokeWidth={2} />
        <path d={line('b')} fill="none" stroke={COLOR_B} strokeWidth={2} />
        {months.map((m, i) => (
          <rect key={m.month} x={x(i) - step / 2} y={T} width={step} height={H - T - B} className="cmp-hit">
            <title>{`${m.month}\n${data.a.name}: ${n(m.a)}\n${data.b.name}: ${n(m.b)}`}</title>
          </rect>
        ))}
      </svg>
    </figure>
  );
}

function MentionList({ m, of, about, personId }: { m: Mentions; of: string; about: string; personId: number }) {
  const focus = useStore((s) => s.focusMessage);
  return (
    <section className="ov-card">
      <h3>{about} említése – {of} beszélgetéseiben <span className="count">{n(m.total)}</span></h3>
      <p className="muted">Teljes névvel (ragozva is: {m.names.length ? m.names.map((x) => `„${x}”`).join(', ') : 'nincs kétszavas neve'}), vagy a telefonszámával,
        e-mail-címével ({n(m.identifiers)} ismert azonosító). Keresztnévre, becenévre nem keres: az mindenki mást is megtalálna.</p>
      {m.items.length === 0 ? <p className="muted">Nincs.</p> : (
        <ol className="cmp-mentions">
          {m.items.map((x) => (
            <li key={x.message_id}>
              <button type="button" className="link" onClick={() => focus({ message_id: x.message_id, ts: x.ts, person_id: personId, person: of })}>
                <span className="muted">{formatTs(x.ts)} · {x.sender || '—'} · {x.how}:</span> {x.snippet}
              </button>
            </li>
          ))}
        </ol>
      )}
      {m.total > m.items.length && <p className="muted">Az első {n(m.items.length)} a {n(m.total)}-ból.</p>}
    </section>
  );
}

/** Two persons side by side. The export is the owner's, so two others never talk directly here: what links them is a
 * shared group, the same number or account, being named in the other's conversations, and being active at the same time. */
export function CompareView() {
  const pair = useStore((s) => s.comparePair);
  const openCompare = useStore((s) => s.openCompare);
  const openPerson = useStore((s) => s.openPerson);
  const openShared = useStore((s) => s.openShared);
  const openConversation = useStore((s) => s.openConversation);
  const { data: people } = useApi<Person[]>('/persons');
  const [a, setA] = useState<number | ''>(pair?.[0] ?? '');
  const [b, setB] = useState<number | ''>(pair?.[1] ?? '');
  useEffect(() => { if (pair) { setA(pair[0]); setB(pair[1]); } }, [pair]);
  const ready = a !== '' && b !== '' && a !== b;
  const { data, error } = useApi<Comparison>(ready ? '/compare' : null, ready ? { a, b } : {});
  const choices = (people ?? []).filter((p) => !p.is_owner);
  const pick = (value: string, side: 'a' | 'b') => {
    const id = value ? Number(value) : '';
    const na = side === 'a' ? id : a, nb = side === 'b' ? id : b;
    if (side === 'a') setA(id); else setB(id);
    if (na !== '' && nb !== '' && na !== nb) openCompare(na, nb);
  };
  return (
    <section className="panel-pad compare-view">
      <h2>Két személy összevetése</h2>
      <p className="muted">
        A mentés a tulajdonosé, így két másik személy itt közvetlenül nem levelez egymással. Ami összekötheti őket: közös csoport (és ott ki ír
        kire), ugyanaz a telefonszám vagy számla, az egyik neve vagy azonosítója a másik beszélgetéseiben, és az, hogy mikor aktívak egyszerre.
        Két személyt a személylistában kijelölve az <em>Összevetés</em> gombbal, az adatlapról vagy a Közös adatok oldalról is indíthatsz.
      </p>
      <div className="notes-tools">
        <label>Első <select value={a} onChange={(e) => pick(e.target.value, 'a')}><option value="">—</option>{choices.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></label>
        <button type="button" className="link" disabled={!ready} aria-label="Csere" onClick={() => { if (ready) openCompare(b as number, a as number); }}>⇄</button>
        <label>Második <select value={b} onChange={(e) => pick(e.target.value, 'b')}><option value="">—</option>{choices.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></label>
        {ready && data && <>
          <button type="button" onClick={() => openShared([{ id: data.a.id, name: data.a.name }, { id: data.b.id, name: data.b.name }])}>Közös idővonal</button>
          <AddToReport label="Az összevetés a jelentésbe" items={[{ kind: 'compare', ref: `${Math.min(data.a.id, data.b.id)}-${Math.max(data.a.id, data.b.id)}` }]} />
        </>}
      </div>
      {!ready && <p className="notice">Válassz két különböző személyt.</p>}
      {ready && error && <p className="notice error">{error}</p>}
      {ready && !data && !error && <p className="notice">Összevetés…</p>}
      {ready && data && (
        <>
          <table className="entities cmp-sides">
            <thead><tr><th />
              <th><span className="cmp-dot" style={{ background: COLOR_A }} /> <button type="button" className="link" onClick={() => openPerson(data.a.id, data.a.name)}>{data.a.name}</button></th>
              <th><span className="cmp-dot" style={{ background: COLOR_B }} /> <button type="button" className="link" onClick={() => openPerson(data.b.id, data.b.name)}>{data.b.name}</button></th></tr></thead>
            <tbody>
              <tr><td>Üzenet</td><td className="num">{n(data.a.messages)}</td><td className="num">{n(data.b.messages)}</td></tr>
              <tr><td>ebből tőle</td><td className="num">{n(data.a.from_them)}</td><td className="num">{n(data.b.from_them)}</td></tr>
              <tr><td>Aktív nap</td><td className="num">{n(data.a.active_days)}</td><td className="num">{n(data.b.active_days)}</td></tr>
              <tr><td>Időszak</td><td>{formatRange(data.a.first_ts, data.a.last_ts)}</td><td>{formatRange(data.b.first_ts, data.b.last_ts)}</td></tr>
              <tr><td>Csatornák</td><td>{Object.entries(data.a.platforms).map(([p, c]) => `${PLATFORM_LABEL[p] ?? p} ${n(c)}`).join(', ')}</td>
                <td>{Object.entries(data.b.platforms).map(([p, c]) => `${PLATFORM_LABEL[p] ?? p} ${n(c)}`).join(', ')}</td></tr>
              <tr><td>Megjelölt üzenet</td><td className="num">{n(data.a.marked)}</td><td className="num">{n(data.b.marked)}</td></tr>
            </tbody>
          </table>

          <h3>Időben</h3>
          <p>Mindketten aktívak voltak <strong>{n(data.overlap.both_days)}</strong> napon
            {data.overlap.both_days > 0 && data.overlap.first_both_day && <> ({data.overlap.first_both_day.replaceAll('-', '.')}. – {data.overlap.last_both_day?.replaceAll('-', '.')}.)</>}
            {data.overlap.to_ts === null && ' – az időszakaik nem fedik egymást'}.</p>
          <MonthChart data={data} />

          <div className="profile-grid">
            <section className="ov-card">
              <h3>Közös csoportok <span className="count">{n(data.groups.length)}</span></h3>
              {data.groups.length === 0 ? <p className="muted">Nincs olyan csoport, amelyben mindketten benne vannak.</p> : (
                <>
                  <table className="entities">
                    <thead><tr><th>Csoport</th><th className="num">{data.a.name}</th><th className="num">{data.b.name}</th></tr></thead>
                    <tbody>{data.groups.map((g) => (
                      <tr key={g.id}><td><button type="button" className="link" onClick={() => openConversation(g.id, g.title)}>{g.title}</button></td>
                        <td className="num">{n(g.a_messages)}</td><td className="num">{n(g.b_messages)}</td></tr>
                    ))}</tbody>
                  </table>
                  <p>Egymás után, {data.interplay.window_minutes} percen belül: <strong>{data.b.name}</strong> {n(data.interplay.b_after_a)}× írt {data.a.name} után,
                    {' '}<strong>{data.a.name}</strong> {n(data.interplay.a_after_b)}× {data.b.name} után. <span className="muted">(A csoport következő üzenete a másiktól.)</span></p>
                </>
              )}
            </section>
            <section className="ov-card">
              <h3>Közös adatok <span className="count">{n(data.shared.length)}</span></h3>
              {data.shared.length === 0 ? <p className="muted">Nincs olyan szám, cím, számla, amely mindkettejüknél előfordul (webcímek nélkül).</p> : (
                <ul className="profile-list">
                  {data.shared.map((s) => (
                    <li key={`${s.kind}:${s.value}`}>{KIND_ICON[s.kind] ?? ''} <span className="mono">{s.shown}</span>{s.known && <span className="ent-known"> {s.known}</span>}
                      <span className="muted"> · {data.a.name}: {n(s.a.messages)} ({formatTs(s.a.first_ts).slice(0, 12)}) · {data.b.name}: {n(s.b.messages)} ({formatTs(s.b.first_ts).slice(0, 12)})
                        {s.persons > 2 ? ` · még ${n(s.persons - 2)} személynél` : ''}</span></li>
                  ))}
                </ul>
              )}
            </section>
            <MentionList m={data.mentions.a_names_b} of={data.a.name} about={data.b.name} personId={data.a.id} />
            <MentionList m={data.mentions.b_names_a} of={data.b.name} about={data.a.name} personId={data.b.id} />
            <section className="ov-card">
              <h3>Közös szóhasználat <span className="count">{n(data.words.length)}</span></h3>
              <p className="muted">Szavak, amelyeket ők ketten az ügy többi részénél feltűnően gyakrabban írnak, és mindketten legalább kétszer: közös téma,
                becenév, fedőszó. A szám: {data.a.name} / {data.b.name}.</p>
              <TermChips label="Közös szóhasználat" items={data.words.map((w) => ({ word: w.word, text: `${n(w.a)} / ${n(w.b)}`, title: `az ügy többi részében ${n(w.rest)}×` }))} />
            </section>
            <section className="ov-card">
              <h3>Közös kronológia-események <span className="count">{n(data.events.length)}</span></h3>
              {data.events.length === 0 ? <p className="muted">Nincs olyan esemény, amelyben mindketten érintettek.</p> : (
                <ul className="profile-list">{data.events.map((e) => <li key={e.id}><span className="muted">{whenText(e.ts, e.precision, e.end_ts)}</span> · {e.title}</li>)}</ul>
              )}
            </section>
          </div>
        </>
      )}
    </section>
  );
}
