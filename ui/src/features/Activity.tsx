import { useMemo, useState } from 'react';
import { AddToReport, figureRef } from './AddToReport';
import { type Person } from '../api';
import { budapestDayStart, formatDay } from '../format';
import { useApi } from './Views';

interface Grid {
  grid: number[][]; total: number; first_ts: number | null; last_ts: number | null; peak_day: number | null; peak_hour: number | null;
  peak_cell: [number, number] | null; night_share: number; weekend_share: number;
}
interface Data { days: string[]; case: Grid; persons: (Grid & { person_id: number; name: string })[] }

const STEPS = 6;                                   // shades of one hue, light → dark
const n = (v: number) => v.toLocaleString('hu-HU');
const pct = (v: number) => `${(v * 100).toLocaleString('hu-HU', { maximumFractionDigits: 1 })}%`;

/** One 7 × 24 heatmap; the shade is relative to this map's own busiest cell (stated in the legend). */
function Heatmap({ title, data, days, compact = false, figure }: { title: string; data: Grid; days: string[]; compact?: boolean; figure: Record<string, unknown> }) {
  const [hover, setHover] = useState<[number, number] | null>(null);
  const max = Math.max(1, ...data.grid.flat());
  const shade = (v: number) => (v === 0 ? 0 : Math.max(1, Math.ceil((v / max) * STEPS)));
  const cell = hover ?? data.peak_cell;
  return (
    <figure className={`heat${compact ? ' compact' : ''}`}>
      <figcaption>
        <strong>{title}</strong> <span className="muted">· {n(data.total)} üzenet{data.first_ts ? ` · ${formatDay(data.first_ts)} – ${formatDay(data.last_ts ?? data.first_ts)}` : ''}</span>
        {' '}<AddToReport compact={compact} label="Ábra a jelentésbe" items={[{ kind: 'figure', ref: figureRef({ kind: 'heatmap', ...figure }) }]} />
      </figcaption>
      {data.total === 0 ? <p className="notice">Nincs üzenet.</p> : <>
        <div className="heat-grid" role="img" aria-label={`${title}: üzenetek a hét napjai és órái szerint`} onMouseLeave={() => setHover(null)}>
          <span />
          {Array.from({ length: 24 }, (_, h) => <span key={h} className="heat-hour">{h % 3 === 0 ? h : ''}</span>)}
          {data.grid.map((row, d) => [
            <span key={`d${d}`} className="heat-day">{compact ? days[d].slice(0, 2) : days[d]}</span>,
            ...row.map((v, h) => (
              <span key={`${d}-${h}`} className={`heat-cell s${shade(v)}${hover && hover[0] === d && hover[1] === h ? ' on' : ''}`}
                title={`${days[d]} ${h}–${h + 1} óra: ${n(v)} üzenet`} onMouseEnter={() => setHover([d, h])} />
            )),
          ])}
        </div>
        <div className="heat-facts">
          {cell && <span className="heat-readout">{hover ? '' : 'Legtöbb: '}<strong>{days[cell[0]]} {cell[1]}–{cell[1] + 1} óra</strong>: {n(data.grid[cell[0]][cell[1]])} üzenet</span>}
          {data.peak_day !== null && <span>Legaktívabb nap: <strong>{days[data.peak_day]}</strong></span>}
          {data.peak_hour !== null && <span>Legaktívabb óra: <strong>{data.peak_hour}–{data.peak_hour + 1}</strong></span>}
          <span>Éjjel (0–6 h): <strong>{pct(data.night_share)}</strong></span>
          <span>Hétvége: <strong>{pct(data.weekend_share)}</strong></span>
        </div>
      </>}
    </figure>
  );
}

function HeatTable({ data, days }: { data: Grid; days: string[] }) {
  return (
    <div className="heat-table">
      <table className="table">
        <thead><tr><th>Nap</th>{Array.from({ length: 24 }, (_, h) => <th key={h} className="num">{h}</th>)}<th className="num">Össz.</th></tr></thead>
        <tbody>{data.grid.map((row, d) => (
          <tr key={d}><th>{days[d]}</th>{row.map((v, h) => <td key={h} className="num">{v || ''}</td>)}<td className="num"><strong>{n(row.reduce((a, b) => a + b, 0))}</strong></td></tr>
        ))}</tbody>
      </table>
    </div>
  );
}

/** When people write: the whole case and chosen people side by side, by weekday and hour. */
export function ActivityView() {
  const { data: persons } = useApi<Person[]>('/persons');
  const [chosen, setChosen] = useState<number[]>([]);
  const [direction, setDirection] = useState<'' | 'in' | 'out'>('');
  const [from, setFrom] = useState('');
  const [to, setTo] = useState('');
  const [table, setTable] = useState(false);
  const params = useMemo(() => ({
    person_ids: chosen.map(String), direction: direction || undefined,
    from_ts: from ? budapestDayStart(from) : undefined, to_ts: to ? budapestDayStart(to) + 86_400_000 : undefined,
  }), [chosen, direction, from, to]);
  const figBase = { direction: direction || undefined, from_ts: params.from_ts, to_ts: params.to_ts };
  const { data, error } = useApi<Data>('/activity', params);
  const options = (persons ?? []).filter((p) => !p.is_owner && !chosen.includes(p.id)).slice(0, 300);
  return (
    <section className="panel-pad activity-view">
      <h2>Aktivitási térkép</h2>
      <p className="muted">
        Mikor írnak: az üzenetek a hét napjai és az órák szerint, budapesti idővel (hívások és rendszerüzenetek nélkül). Minél erősebb egy
        cella színe, annál több üzenet; minden térkép a saját legforgalmasabb cellájához mérve színeződik, így a ritmus hasonlítható össze, nem a
        mennyiség. Személyenként a vele folytatott beszélgetések (mindkét irány), legfeljebb 6 személy egymás mellett.
      </p>
      <div className="activity-tools">
        <select value="" aria-label="Személy hozzáadása" disabled={chosen.length >= 6}
          onChange={(e) => { const v = Number(e.target.value); if (v) setChosen((c) => [...c, v]); }}>
          <option value="">{chosen.length >= 6 ? 'Legfeljebb 6 személy' : '＋ Személy hozzáadása…'}</option>
          {options.map((p) => <option key={p.id} value={p.id}>{p.name} ({n(p.messages)})</option>)}
        </select>
        {chosen.map((id) => {
          const name = persons?.find((p) => p.id === id)?.name ?? `#${id}`;
          return <span key={id} className="chip">{name} <button type="button" className="link" aria-label={`${name} eltávolítása`} onClick={() => setChosen((c) => c.filter((x) => x !== id))}>×</button></span>;
        })}
        <select value={direction} aria-label="Irány" onChange={(e) => setDirection(e.target.value as typeof direction)}>
          <option value="">Mindkét irány</option><option value="in">Csak kapott</option><option value="out">Csak küldött (a tulajdonos írta)</option>
        </select>
        <label>Ettől <input type="date" value={from} onChange={(e) => setFrom(e.target.value)} /></label>
        <label>Eddig <input type="date" value={to} onChange={(e) => setTo(e.target.value)} /></label>
        <div className="seg-switch" role="tablist" aria-label="Nézet">
          <button type="button" role="tab" aria-selected={!table} className={!table ? 'on' : ''} onClick={() => setTable(false)}>Térkép</button>
          <button type="button" role="tab" aria-selected={table} className={table ? 'on' : ''} onClick={() => setTable(true)}>Táblázat</button>
        </div>
      </div>
      <div className="heat-legend" aria-hidden="true">
        <span className="muted">kevés</span>{Array.from({ length: STEPS + 1 }, (_, i) => <span key={i} className={`heat-cell s${i}`} />)}<span className="muted">sok (a térkép saját maximumához mérve)</span>
      </div>
      {error && <p className="notice error">{error}</p>}
      {!data && !error && <p className="notice">Betöltés…</p>}
      {data && (table
        ? <>
          <h3>Az egész ügy</h3><HeatTable data={data.case} days={data.days} />
          {data.persons.map((p) => <div key={p.person_id}><h3>{p.name}</h3><HeatTable data={p} days={data.days} /></div>)}
        </>
        : <>
          <Heatmap title="Az egész ügy" data={data.case} days={data.days} figure={figBase} />
          {data.persons.length > 0 && (
            <div className="heat-multiples">
              {data.persons.map((p) => <Heatmap key={p.person_id} title={p.name} data={p} days={data.days} compact figure={{ ...figBase, person_id: p.person_id }} />)}
            </div>
          )}
        </>)}
    </section>
  );
}
