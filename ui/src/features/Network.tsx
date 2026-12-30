import { useMemo, useState } from 'react';
import { AddToReport, figureRef } from './AddToReport';
import { budapestDayStart, dayKey, formatRange } from '../format';
import { useStore } from '../store';
import { useApi } from './Views';

interface Node { id: number; name: string; direct: number; group: number; total: number; first_ts: number | null; last_ts: number | null; groups: number; primary_group: number | null }
interface Edge { a: number; b: number; groups: number; names: string[] }
interface Group { id: number; title: string; platform: string; messages: number; members: number[] }
interface Net { owners: string[]; people: number; nodes: Node[]; edges: Edge[]; groups: Group[]; first_ts: number | null; last_ts: number | null }

const W = 780;
const H = 580;
const CX = W / 2;
const CY = H / 2;
const R_MIN = 95;
const R_MAX = 240;
const n = (v: number) => v.toLocaleString('hu-HU');
const short = (s: string, max = 20) => (s.length > max ? `${s.slice(0, max - 1)}…` : s);

interface Placed extends Node { x: number; y: number; angle: number; r: number }

/** Owner in the middle; the more messages, the closer and the thicker the line. Group mates sit side by side. */
function layout(nodes: Node[]): Placed[] {
  if (!nodes.length) return [];
  const clusters = new Map<string, Node[]>();
  for (const node of nodes) {
    const key = node.primary_group === null ? 'none' : String(node.primary_group);
    clusters.set(key, [...(clusters.get(key) ?? []), node]);
  }
  const ordered = [...clusters.entries()]
    .sort((a, b) => (a[0] === 'none' ? 1 : b[0] === 'none' ? -1 : b[1].length - a[1].length))
    .flatMap(([, list]) => list.sort((a, b) => b.total - a.total));
  // log scale between the busiest (innermost) and the quietest (outermost) of the shown people
  const hi = Math.log(Math.max(1, ...nodes.map((x) => x.total)));
  const lo = Math.log(Math.max(1, Math.min(...nodes.map((x) => x.total))));
  return ordered.map((node, i) => {
    const angle = (2 * Math.PI * i) / ordered.length - Math.PI / 2;
    const r = R_MIN + (R_MAX - R_MIN) * (hi > lo ? (hi - Math.log(Math.max(1, node.total))) / (hi - lo) : 0.5);
    return { ...node, angle, r, x: CX + r * Math.cos(angle), y: CY + r * Math.sin(angle) };
  });
}

export function NetworkView() {
  const [limit, setLimit] = useState(30);
  const [showGroups, setShowGroups] = useState(true);
  const [hover, setHover] = useState<number | null>(null);
  const [from, setFrom] = useState('');
  const [to, setTo] = useState('');
  const { data, error } = useApi<Net>('/network', {
    limit, from_ts: from ? budapestDayStart(from) : undefined, to_ts: to ? budapestDayStart(to) + 86_400_000 : undefined,
  });
  const openPerson = useStore((s) => s.openPerson);
  const placed = useMemo(() => layout(data?.nodes ?? []), [data]);
  if (error) return <p className="notice error">{error}</p>;
  if (!data) return <p className="notice">Betöltés…</p>;
  const years: number[] = [];
  if (data.first_ts && data.last_ts) for (let y = Number(dayKey(data.first_ts).slice(0, 4)); y <= Number(dayKey(data.last_ts).slice(0, 4)); y++) years.push(y);
  const period = (
    <div className="notes-tools net-period" aria-label="Időszak">
      <span>Időszak:</span>
      <button type="button" className={`chip${!from && !to ? ' on' : ''}`} onClick={() => { setFrom(''); setTo(''); }}>Teljes</button>
      {years.map((y) => (
        <button key={y} type="button" className={`chip${from === `${y}-01-01` && to === `${y}-12-31` ? ' on' : ''}`}
          onClick={() => { setFrom(`${y}-01-01`); setTo(`${y}-12-31`); }}>{y}</button>
      ))}
      <label>Ettől <input type="date" value={from} onChange={(e) => setFrom(e.target.value)} /></label>
      <label>Eddig <input type="date" value={to} onChange={(e) => setTo(e.target.value)} /></label>
      {(from || to) && <span className="muted">csak az időszak üzenetei számítanak (közelség, vonalvastagság, közös csoportok)</span>}
    </div>
  );
  if (!data.nodes.length) return <section className="panel-pad network-view"><h2>Kapcsolati háló</h2>{period}<p className="notice">{from || to ? 'Ebben az időszakban nincs kapcsolat.' : 'Még nincs kapcsolat az ügyben.'}</p></section>;

  const byId = new Map(placed.map((p) => [p.id, p]));
  const maxDirect = Math.max(1, ...data.nodes.map((x) => x.direct));
  const maxTotal = Math.max(1, ...data.nodes.map((x) => x.total));
  const maxEdge = Math.max(1, ...data.edges.map((e) => e.groups));
  const near = (id: number) => hover === null || hover === id || data.edges.some((e) => (e.a === hover && e.b === id) || (e.b === hover && e.a === id));
  const focused = hover !== null ? byId.get(hover) : undefined;
  const mates = focused ? data.edges.filter((e) => e.a === focused.id || e.b === focused.id).sort((a, b) => b.groups - a.groups) : [];

  return (
    <section className="panel-pad network-view">
      <h2>Kapcsolati háló</h2>
      <p className="muted">
        Középen a tulajdonos{data.owners.length ? ` (${data.owners.join(', ')})` : ''}. Minél több üzenetet váltott valakivel, annál közelebb van és
        annál vastagabb a vonaluk. A szaggatott ív két személy között azt jelenti, hogy ugyanabba a csoportos beszélgetésbe írtak (itt csak az
        számít, aki írt; a csak olvasó tagokat a Csoportok oldal mutatja); egymás mellé kerülnek, akik főleg ugyanabban a csoportban aktívak.
      </p>
      {period}
      <div className="notes-tools">
        <label className="field-inline">Személyek: <strong>{limit}</strong>
          <input type="range" min={10} max={80} step={5} value={limit} onChange={(e) => setLimit(Number(e.target.value))} aria-label="Megjelenített személyek száma" />
        </label>
        <span className="muted">a(z) {n(data.people)} kapcsolatból a legtöbb üzenetet váltók</span>
        <label className="check-inline"><input type="checkbox" checked={showGroups} onChange={(e) => setShowGroups(e.target.checked)} /> Közös csoportok</label>
        <AddToReport label="Ábra a jelentésbe" items={[{ kind: 'figure', ref: figureRef({ kind: 'network', limit, from_ts: from ? budapestDayStart(from) : undefined, to_ts: to ? budapestDayStart(to) + 86_400_000 : undefined }) }]} />
      </div>
      <div className="net-wrap">
        <svg viewBox={`0 0 ${W} ${H}`} className="net-svg" role="img" aria-label={`Kapcsolati háló: ${data.nodes.length} személy, ${data.edges.length} csoportkapcsolat. Az adatok az ábra alatti táblázatban is megvannak.`}
          onMouseLeave={() => setHover(null)}>
          {showGroups && data.edges.map((e) => {
            const a = byId.get(e.a);
            const b = byId.get(e.b);
            if (!a || !b) return null;
            const on = hover !== null && (e.a === hover || e.b === hover);
            const mx = (a.x + b.x) / 2;
            const my = (a.y + b.y) / 2;
            const qx = CX + (mx - CX) * 0.45;
            const qy = CY + (my - CY) * 0.45;
            return <path key={`${e.a}-${e.b}`} d={`M${a.x},${a.y} Q${qx},${qy} ${b.x},${b.y}`} className={`net-group${on ? ' on' : hover !== null ? ' dim' : ''}`}
              style={{ strokeWidth: 1 + (3 * e.groups) / maxEdge }} />;
          })}
          {placed.map((p) => (
            <line key={`o${p.id}`} x1={CX} y1={CY} x2={p.x} y2={p.y} className={`net-direct${p.direct ? '' : ' none'}${hover !== null && hover !== p.id ? ' dim' : ''}`}
              style={{ strokeWidth: p.direct ? 1 + 7 * Math.sqrt(p.direct / maxDirect) : 1 }} />
          ))}
          <circle cx={CX} cy={CY} r={18} className="net-owner" />
          <text x={CX} y={CY + 34} className="net-owner-label" textAnchor="middle">{short(data.owners[0] ?? 'tulajdonos', 24)}</text>
          {placed.map((p) => {
            const right = Math.cos(p.angle) >= 0;
            const size = 4 + 9 * Math.sqrt(p.total / maxTotal);
            return (
              <g key={p.id} className={`net-node${near(p.id) ? '' : ' dim'}${hover === p.id ? ' on' : ''}`} onMouseEnter={() => setHover(p.id)} onFocus={() => setHover(p.id)}
                onClick={() => openPerson(p.id, p.name)} tabIndex={0} role="button" aria-label={`${p.name}: ${n(p.total)} üzenet; megnyitás`}
                onKeyDown={(e) => { if (e.key === 'Enter') openPerson(p.id, p.name); }}>
                <circle cx={p.x} cy={p.y} r={size + 8} className="net-hit" />
                <circle cx={p.x} cy={p.y} r={size} className="net-dot" />
                <text x={p.x + (right ? size + 5 : -size - 5)} y={p.y + 4} textAnchor={right ? 'start' : 'end'} className="net-label">{short(p.name)}</text>
              </g>
            );
          })}
        </svg>
        <aside className="net-side" aria-live="polite">
          {focused ? (
            <>
              <h3>{focused.name}</h3>
              <dl>
                <div><dt>Összes üzenet</dt><dd>{n(focused.total)}</dd></div>
                <div><dt>Négyszemközt</dt><dd>{n(focused.direct)}</dd></div>
                <div><dt>Csoportokban írt</dt><dd>{n(focused.group)} ({focused.groups} csoport)</dd></div>
                <div><dt>Időszak</dt><dd>{formatRange(focused.first_ts, focused.last_ts)}</dd></div>
              </dl>
              {mates.length > 0 && <>
                <h4>Közös csoportban</h4>
                <ul>
                  {mates.slice(0, 12).map((e) => {
                    const other = byId.get(e.a === focused.id ? e.b : e.a);
                    return <li key={`${e.a}-${e.b}`}><strong>{other?.name}</strong> <span className="muted">– {e.groups} csoport{e.names.length ? `: ${e.names.join(', ')}` : ''}</span></li>;
                  })}
                </ul>
              </>}
              <p className="muted">Kattintásra megnyílik az idővonala.</p>
            </>
          ) : (
            <div className="net-legend">
              <h3>Jelmagyarázat</h3>
              <p><svg width="44" height="10" aria-hidden="true"><line x1="0" y1="5" x2="44" y2="5" className="net-direct" style={{ strokeWidth: 4 }} /></svg> négyszemközti üzenetek (vastagság: darabszám)</p>
              <p><svg width="44" height="10" aria-hidden="true"><line x1="0" y1="5" x2="44" y2="5" className="net-direct none" /></svg> csak csoportban írt</p>
              <p><svg width="44" height="10" aria-hidden="true"><line x1="0" y1="5" x2="44" y2="5" className="net-group" style={{ strokeWidth: 2.5 }} /></svg> közös csoport (vastagság: a közös csoportok száma)</p>
              <p><svg width="44" height="18" aria-hidden="true"><circle cx="9" cy="9" r="4" className="net-dot" /><circle cx="30" cy="9" r="8" className="net-dot" /></svg> a kör mérete: összes üzenet</p>
              <p className="muted">Mutass egy személyre a részletekért.</p>
            </div>
          )}
        </aside>
      </div>

      <details className="net-table">
        <summary>Táblázat ({data.nodes.length} személy, {data.groups.length} csoport)</summary>
        <table>
          <thead><tr><th>Személy</th><th className="num">Összes</th><th className="num">Négyszemközt</th><th className="num">Csoportban</th><th className="num">Csoport</th><th>Időszak</th></tr></thead>
          <tbody>
            {data.nodes.map((x) => (
              <tr key={x.id}>
                <td><button type="button" className="link" onClick={() => openPerson(x.id, x.name)}>{x.name}</button></td>
                <td className="num">{n(x.total)}</td><td className="num">{n(x.direct)}</td><td className="num">{n(x.group)}</td><td className="num">{x.groups}</td>
                <td className="muted">{formatRange(x.first_ts, x.last_ts)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <h4>Csoportok (a megjelenített személyek közül aktív résztvevőkkel)</h4>
        <table>
          <thead><tr><th>Csoport</th><th className="num">Üzenet</th><th>Aktív résztvevők</th></tr></thead>
          <tbody>
            {data.groups.slice(0, 40).map((g) => (
              <tr key={g.id}><td>{g.title}</td><td className="num">{n(g.messages)}</td><td>{g.members.map((m) => byId.get(m)?.name ?? `#${m}`).join(', ')}</td></tr>
            ))}
          </tbody>
        </table>
      </details>
    </section>
  );
}
