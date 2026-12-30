import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import { AddToReport, figureRef } from './AddToReport';
import { formatDay, PLATFORM_GLYPH, PLATFORM_LABEL } from '../format';
import type { TimelineFilter } from './Timeline';
import { isConversation, whoParams, type Who } from './who';
import { formatWait, niceStep, orderPlatforms } from './statsUtil';
import { useApi } from './Views';

export interface TimelineStats {
  total: number;
  directions: Record<string, number>;
  platforms: Record<string, number>;
  months: { month: string; counts: Record<string, number> }[];
  heatmap: number[][];
  first_ts: number | null;
  last_ts: number | null;
  active_days: number;
  span_days: number;
  longest_gap: { days: number; from_ts: number; to_ts: number } | null;
  reply_in: number | null;
  reply_out: number | null;
  replies_in: number;
  replies_out: number;
}

const WEEKDAYS = ['hétfő', 'kedd', 'szerda', 'csütörtök', 'péntek', 'szombat', 'vasárnap'];
const MONTHS = ['jan.', 'febr.', 'márc.', 'ápr.', 'máj.', 'jún.', 'júl.', 'aug.', 'szept.', 'okt.', 'nov.', 'dec.'];
const nf = (n: number) => n.toLocaleString('hu-HU');

const compact = (n: number) => (n >= 10_000 ? `${Math.round(n / 1000)}e` : nf(n));

function monthLabel(month: string): string {
  const [y, m] = month.split('-');
  return `${y}. ${MONTHS[Number(m) - 1]}`;
}

/** The element's width, kept current. A callback ref: when the element is replaced (e.g. after the Table view hides the
 *  chart and the Chart view brings it back), the observer moves to the new one instead of watching the removed one. */
function useWidth<T extends HTMLElement>(): [(el: T | null) => void, number] {
  const [width, setWidth] = useState(0);
  const observer = useRef<ResizeObserver | null>(null);
  const ref = useCallback((el: T | null) => {
    observer.current?.disconnect();
    observer.current = null;
    if (!el) return;
    setWidth(Math.floor(el.getBoundingClientRect().width));
    observer.current = new ResizeObserver(([entry]) => { if (entry.contentRect.width > 0) setWidth(Math.floor(entry.contentRect.width)); });
    observer.current.observe(el);
  }, []);
  useEffect(() => () => observer.current?.disconnect(), []);
  return [ref, width];
}

function Tile({ label, value, note }: { label: string; value: ReactNode; note?: ReactNode }) {
  return <div className="stat-tile"><div className="stat-label">{label}</div><div className="stat-value">{value}</div>{note && <div className="stat-note">{note}</div>}</div>;
}

function ChartCard({ title, sub, table, children, figure }: { title: string; sub?: string; table: ReactNode; children: ReactNode; figure?: Record<string, unknown> }) {
  const [asTable, setAsTable] = useState(false);
  return (
    <section className="chart-card">
      <header>
        <div><h3>{title}</h3>{sub && <p className="muted">{sub}</p>}</div>
        <span className="chart-tools">
          {figure && <AddToReport label="Ábra a jelentésbe" items={[{ kind: 'figure', ref: figureRef(figure) }]} />}
          <button type="button" className="link" aria-pressed={asTable} onClick={() => setAsTable(!asTable)}>{asTable ? 'Grafikon' : 'Táblázat'}</button>
        </span>
      </header>
      {asTable ? <div className="chart-table">{table}</div> : children}
    </section>
  );
}

function Legend({ platforms, totals }: { platforms: string[]; totals: Record<string, number> }) {
  return (
    <ul className="chart-legend">
      {platforms.map((p) => (
        <li key={p}><span className="swatch" style={{ background: `var(--p-${p}, var(--text-2))` }} aria-hidden="true" />{PLATFORM_GLYPH[p] ? `${PLATFORM_GLYPH[p]} ` : ''}{PLATFORM_LABEL[p] ?? p} <span className="muted">{nf(totals[p] ?? 0)}</span></li>
      ))}
    </ul>
  );
}

const H = 220, TOP = 10, BOTTOM = 26, LEFT = 44, GAP = 2;

/** Messages per month, stacked by channel. Empty months stay on the axis: a silence is part of the record. */
function MonthlyChart({ stats, figure }: { stats: TimelineStats; figure: Record<string, unknown> }) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  const platforms = orderPlatforms(Object.keys(stats.platforms));
  const months = stats.months;
  const totals = months.map((m) => Object.values(m.counts).reduce((a, b) => a + b, 0));
  const step = niceStep(Math.max(1, ...totals));
  const top = Math.ceil(Math.max(1, ...totals) / step) * step;
  const plotW = Math.max(0, width - LEFT - 8);
  const band = months.length ? plotW / months.length : 0;
  const barW = Math.max(1, Math.min(24, band * 0.72));
  const y = (v: number) => TOP + (H - TOP - BOTTOM) * (1 - v / top);
  const ticks = Array.from({ length: Math.round(top / step) + 1 }, (_, i) => i * step);
  const yearEvery = Math.max(1, Math.ceil(54 / Math.max(1, band * 12)));   // keep year labels from colliding

  const table = (
    <table>
      <thead><tr><th>Hónap</th>{platforms.map((p) => <th key={p}>{PLATFORM_LABEL[p] ?? p}</th>)}<th>Összesen</th></tr></thead>
      <tbody>{months.map((m, i) => <tr key={m.month}><td>{monthLabel(m.month)}</td>{platforms.map((p) => <td key={p} className="num">{nf(m.counts[p] ?? 0)}</td>)}<td className="num">{nf(totals[i])}</td></tr>)}</tbody>
    </table>
  );

  // Years at January; the first month gets its own name ("2025. okt."), unless the next January is too close for both.
  const firstJanuary = months.findIndex((m) => m.month.endsWith('-01'));
  const axisLabel = (i: number): string | null => {
    const m = months[i].month;
    if (i === 0 && !m.endsWith('-01')) return firstJanuary < 0 || firstJanuary * band >= 70 ? monthLabel(m) : null;
    return m.endsWith('-01') && Number(m.slice(0, 4)) % yearEvery === 0 ? m.slice(0, 4) : null;
  };
  const hovered = hover === null ? null : months[hover];
  return (
    <ChartCard title="Üzenetek havonta" sub="csatornánként, budapesti idő szerint" table={table} figure={{ kind: 'months', ...figure }}>
      {platforms.length > 1 && <Legend platforms={platforms} totals={stats.platforms} />}
      <div ref={ref} className="chart-area" onMouseLeave={() => setHover(null)}>
        {width > 0 && (
          <svg width={width} height={H} role="img" aria-label={`Havi üzenetszám ${months.length} hónapra; a pontos értékek a Táblázat nézetben`}>
            {ticks.map((t) => (
              <g key={t}>
                <line className="grid" x1={LEFT} x2={width - 8} y1={y(t)} y2={y(t)} />
                <text className="axis" x={LEFT - 6} y={y(t)} dy="0.32em" textAnchor="end">{compact(t)}</text>
              </g>
            ))}
            {months.map((m, i) => {
              const x = LEFT + i * band + (band - barW) / 2;
              let base = 0;
              const parts = platforms.filter((p) => (m.counts[p] ?? 0) > 0);
              return (
                <g key={m.month}>
                  {parts.map((p, k) => {
                    const v = m.counts[p];
                    const y0 = y(base), y1 = y(base + v);
                    base += v;
                    const last = k === parts.length - 1;
                    const h = Math.max(0, y0 - y1 - (k > 0 ? GAP : 0));   // the surface gap between segments
                    const r = last ? Math.min(4, h, barW / 2) : 0;          // rounded data end, square at the baseline
                    const top0 = y0 - (k > 0 ? GAP : 0) - h;
                    return <path key={p} fill={`var(--p-${p}, var(--text-2))`} opacity={hover === null || hover === i ? 1 : 0.45}
                      d={`M${x},${y0 - (k > 0 ? GAP : 0)} V${top0 + r} Q${x},${top0} ${x + r},${top0} H${x + barW - r} Q${x + barW},${top0} ${x + barW},${top0 + r} V${y0 - (k > 0 ? GAP : 0)} Z`} />;
                  })}
                  {axisLabel(i) && <text className="axis" x={LEFT + i * band} y={H - 8}>{axisLabel(i)}</text>}
                  <rect x={LEFT + i * band} y={TOP} width={band} height={H - TOP - BOTTOM} fill="transparent" onMouseEnter={() => setHover(i)} />
                </g>
              );
            })}
            <line className="baseline" x1={LEFT} x2={width - 8} y1={y(0)} y2={y(0)} />
          </svg>
        )}
        {hovered && hover !== null && (
          <div className="chart-tip" style={{ left: Math.min(Math.max(LEFT + hover * band + band / 2, 80), width - 80), top: 4 }}>
            <strong>{monthLabel(hovered.month)}</strong>
            {platforms.filter((p) => hovered.counts[p]).map((p) => (
              <div key={p}><span className="swatch" style={{ background: `var(--p-${p}, var(--text-2))` }} />{PLATFORM_LABEL[p] ?? p}: {nf(hovered.counts[p])}</div>
            ))}
            <div className="muted">Összesen: {nf(totals[hover])}</div>
          </div>
        )}
      </div>
    </ChartCard>
  );
}

/** When the messages were written: weekday × hour, one hue from light to dark. */
function Heatmap({ stats, figure }: { stats: TimelineStats; figure: Record<string, unknown> }) {
  const [hover, setHover] = useState<[number, number] | null>(null);
  const max = Math.max(1, ...stats.heatmap.flat());
  const level = (v: number) => (v === 0 ? 0 : 1 + Math.min(4, Math.floor((v / max) * 5)));   // 0 = none, 1..5 = more
  const table = (
    <table>
      <thead><tr><th>Nap</th>{Array.from({ length: 24 }, (_, h) => <th key={h}>{h}</th>)}</tr></thead>
      <tbody>{stats.heatmap.map((row, d) => <tr key={d}><td>{WEEKDAYS[d]}</td>{row.map((v, h) => <td key={h} className="num">{v}</td>)}</tr>)}</tbody>
    </table>
  );
  return (
    <ChartCard title="Mikor születtek az üzenetek" sub="a hét napja és az óra szerint, budapesti idő" table={table} figure={{ kind: 'heatmap', ...figure }}>
      <div className="heatmap" role="img" aria-label="Üzenetek eloszlása a hét napjai és órái szerint; a pontos értékek a Táblázat nézetben" onMouseLeave={() => setHover(null)}>
        <span />
        {Array.from({ length: 24 }, (_, h) => <span key={h} className="axis heat-hour">{h % 3 === 0 ? h : ''}</span>)}
        {stats.heatmap.map((row, d) => (
          <div key={d} className="heat-row">
            <span className="axis heat-day">{WEEKDAYS[d].slice(0, 3)}</span>
            {row.map((v, h) => (
              <span key={h} className={`cell l${level(v)}${hover && hover[0] === d && hover[1] === h ? ' on' : ''}`} onMouseEnter={() => setHover([d, h])} />
            ))}
          </div>
        ))}
      </div>
      <div className="heat-foot">
        <span className="muted">{hover ? `${WEEKDAYS[hover[0]]} ${hover[1]}:00–${hover[1]}:59 · ${nf(stats.heatmap[hover[0]][hover[1]])} üzenet` : 'Vidd az egeret egy cellára a pontos számért.'}</span>
        <span className="heat-scale" aria-hidden="true">kevesebb {[1, 2, 3, 4, 5].map((l) => <span key={l} className={`cell l${l}`} />)} több</span>
      </div>
    </ChartCard>
  );
}

function DirectionBar({ stats }: { stats: TimelineStats }) {
  const parts = [['in', 'tőle'], ['out', 'tőled'], ['system', 'rendszer']] as const;
  const total = stats.total || 1;
  return (
    <div className="direction-bar" role="img" aria-label={parts.map(([k, l]) => `${l}: ${stats.directions[k] ?? 0}`).join(', ')}>
      {parts.filter(([k]) => stats.directions[k]).map(([k, l]) => (
        <span key={k} className={`seg ${k}`} style={{ flexGrow: stats.directions[k] / total }} title={`${l}: ${nf(stats.directions[k])} (${Math.round((stats.directions[k] / total) * 100)}%)`} />
      ))}
    </div>
  );
}

export function StatsView({ personId, filter }: { personId: Who; filter: TimelineFilter }) {
  const { data, error } = useApi<TimelineStats>('/timeline/stats', {
    ...whoParams(personId), platform: filter.platforms, direction: filter.direction || undefined,
    attachments_only: filter.attachmentsOnly ? 'true' : undefined, marked_only: filter.markedOnly ? 'true' : undefined,
  });
  if (error) return <p className="notice error">{error}</p>;
  if (!data) return <p className="notice">Számolás…</p>;
  if (data.total === 0) return <p className="notice">Ebben a nézetben nincs üzenet.</p>;
  const d = data.directions;
  const figure = {
    ...(isConversation(personId) ? { conversation_id: personId.conversation } : Array.isArray(personId) ? { person_ids: personId } : { person_id: personId }),
    platforms: filter.platforms, direction: filter.direction || undefined, attachments_only: filter.attachmentsOnly, marked_only: filter.markedOnly,
  };
  return (
    <div className="stats-view">
      <div className="stat-tiles">
        <Tile label="Üzenetek" value={nf(data.total)} note={data.first_ts !== null && data.last_ts !== null ? `${formatDay(data.first_ts)} – ${formatDay(data.last_ts)}` : undefined} />
        <Tile label="Tőle / tőled" value={<>{nf(d.in ?? 0)} <span className="muted">/</span> {nf(d.out ?? 0)}</>}
          note={<><DirectionBar stats={data} />{d.system ? `${nf(d.system)} rendszerüzenet` : null}</>} />
        <Tile label="Aktív napok" value={nf(data.active_days)} note={`${nf(data.span_days)} napos időszakból`} />
        <Tile label="Medián válaszidő" value={<>{formatWait(data.reply_out)} <span className="muted">/</span> {formatWait(data.reply_in)}</>}
          note={`te válaszolsz (${nf(data.replies_out)}) / ő válaszol (${nf(data.replies_in)}), beszélgetésen belül`} />
        <Tile label="Leghosszabb csend" value={data.longest_gap ? `${data.longest_gap.days.toLocaleString('hu-HU')} nap` : '—'}
          note={data.longest_gap ? `${formatDay(data.longest_gap.from_ts)} – ${formatDay(data.longest_gap.to_ts)}` : undefined} />
      </div>
      <MonthlyChart stats={data} figure={figure} />
      <Heatmap stats={data} figure={figure} />
    </div>
  );
}
