import { formatRange, formatTs, PLATFORM_GLYPH, PLATFORM_LABEL } from '../format';
import { AddToReport, figureRef } from './AddToReport';
import { useStore, type Section } from '../store';
import { useApi } from './Views';

interface Contact { id: number; name: string; messages: number; first_ts: number | null; last_ts: number | null }
interface Source { id: number; kind: string; path: string; imported_at: number; messages: number }
interface Activity { ts: number; action: string; label: string; summary: string; actor: string }
interface OverviewData {
  messages: number; first_ts: number | null; last_ts: number | null; persons: number; owners: string[];
  platforms: Record<string, number>; sources: Source[]; attachments: number; attachments_missing: number; calls: number;
  marks: number; notes: number; keyword_lists: number; reports: number;
  audit_ok: boolean; audit_entries: number; audit_error: string;
  top: Contact[]; months: { month: string; messages: number }[]; recent: Activity[]; progress?: Step[];
}
type State = 'done' | 'partial' | 'todo' | 'warn' | 'info';
interface StepItem { label: string; value: string; section: Section; state: State; hint: string }
interface Step { key: string; title: string; section: Section; state: State; items: StepItem[] }

/** A state is never colour alone: a sign and a word go with it. */
const STEP_STATE: Record<State, { sign: string; word: string }> = {
  done: { sign: '✓', word: 'kész' },
  partial: { sign: '◐', word: 'folyamatban' },
  warn: { sign: '!', word: 'teendő' },
  todo: { sign: '○', word: 'még nincs' },
  info: { sign: '·', word: '' },
};
const ITEM_STATE: Record<State, string> = { done: '✓', partial: '◐', warn: '!', todo: '○', info: '' };

/** Where the investigation stands: the menu's steps, each with what the case shows of it; a click opens that page. */
function Progress({ steps, open }: { steps: Step[]; open(section: Section): void }) {
  return (
    <section className="ov-card ov-progress-card" aria-labelledby="ov-progress-title">
      <h3 id="ov-progress-title">Hol tart a vizsgálat</h3>
      <ol className="ov-progress">
        {steps.map((step) => (
          <li key={step.key} className={`ov-step st-${step.state}`}>
            <button type="button" className="ov-step-head" onClick={() => open(step.section)} title={`${step.title} – megnyitás`}>
              <span className="ov-step-sign" aria-hidden="true">{STEP_STATE[step.state].sign}</span>
              <span className="ov-step-title">{step.title}</span>
              {STEP_STATE[step.state].word && <span className="ov-step-word">{STEP_STATE[step.state].word}</span>}
            </button>
            <ul>
              {step.items.map((item) => (
                <li key={item.label} className={`it-${item.state}`}>
                  <button type="button" className="ov-step-item" onClick={() => open(item.section)} title={item.hint || undefined}>
                    <span className="ov-item-sign" aria-hidden="true">{ITEM_STATE[item.state]}</span>
                    <span className="ov-item-label">{item.label}</span>
                    <span className="ov-item-value">{item.value}</span>
                  </button>
                  {item.hint && item.state !== 'info' && item.state !== 'done' && <span className="ov-item-hint">{item.hint}</span>}
                </li>
              ))}
            </ul>
          </li>
        ))}
      </ol>
      <p className="muted ov-progress-note">
        A program csak azt mutatja, ami az ügyben és az audit-naplóban látszik (mi futott le, mi vár döntésre, mi készült el); azt nem tudja,
        ki mit nézett meg. A számozás a szokásos sorrend, nem kötelező.
      </p>
    </section>
  );
}

const n = (v: number) => v.toLocaleString('hu-HU');
const MONTHS = ['jan.', 'febr.', 'márc.', 'ápr.', 'máj.', 'jún.', 'júl.', 'aug.', 'szept.', 'okt.', 'nov.', 'dec.'];
const monthLabel = (m: string) => `${m.slice(0, 4)}. ${MONTHS[Number(m.slice(5, 7)) - 1]}`;

/** The case at a glance: what is in it, who matters most, what has been done. */
export function OverviewView() {
  const revision = useStore((s) => s.marksRevision + s.notesRevision);
  const { data, error } = useApi<OverviewData>('/overview', { r: revision });
  const openPerson = useStore((s) => s.openPerson);
  const setSection = useStore((s) => s.setSection);
  if (error) return <p className="notice error">{error}</p>;
  if (!data) return <p className="notice">Betöltés…</p>;
  if (!data.messages) {
    return (
      <section className="panel-pad overview">
        <h2>Az ügy áttekintése</h2>
        <p className="notice">Az ügy még üres. Az <button type="button" className="link" onClick={() => setSection('import')}>Importálás</button> oldalon tölthetsz be egy mentést.</p>
      </section>
    );
  }
  const topMonth = Math.max(1, ...data.months.map((m) => m.messages));
  const topContact = Math.max(1, ...data.top.map((c) => c.messages));
  const busiest = data.months.reduce((a, b) => (b.messages > a.messages ? b : a), data.months[0]);
  return (
    <section className="panel-pad overview">
      <h2>Az ügy áttekintése</h2>
      {data.owners.length > 0 && <p className="muted">A mentés tulajdonosa: <strong>{data.owners.join(', ')}</strong></p>}

      <div className="call-tiles">
        <div><span>Üzenet</span><strong>{n(data.messages)}</strong></div>
        <div><span>Személy</span><strong>{n(data.persons)}</strong></div>
        <div><span>Időszak</span><strong className="ov-range">{formatRange(data.first_ts, data.last_ts)}</strong></div>
        <div title={data.attachments_missing ? `${n(data.attachments_missing)} fájlt az export csak megemlít` : undefined}>
          <span>Melléklet</span><strong>{n(data.attachments)}</strong>{data.attachments_missing > 0 && <em className="muted">ebből hiányzik {n(data.attachments_missing)}</em>}
        </div>

        {data.calls > 0 && <div><span>Hívás</span><strong>{n(data.calls)}</strong></div>}
        <div><span>Forrás</span><strong>{n(data.sources.length)}</strong></div>
      </div>
      {data.progress && data.progress.length > 0 && <Progress steps={data.progress} open={setSection} />}

      <div className="ov-chips" aria-label="Csatornák">
        {Object.entries(data.platforms).map(([p, count]) => (
          <span key={p} className="chip" style={{ ['--p' as string]: `var(--p-${p}, var(--accent))` }}>
            <span className="badge" aria-hidden="true">{PLATFORM_GLYPH[p] ?? '?'}</span>{PLATFORM_LABEL[p] ?? p} <span className="count">{n(count)}</span>
          </span>
        ))}
      </div>

      <div className="ov-grid">
        <section className="ov-card">
          <h3>Üzenetek havonta <AddToReport label="Ábra a jelentésbe" items={[{ kind: 'figure', ref: figureRef({ kind: 'months' }) }]} /></h3>
          <div className="ov-months" role="img" aria-label={`Üzenetek havonta, ${monthLabel(data.months[0].month)} – ${monthLabel(data.months[data.months.length - 1].month)}; a legtöbb ${monthLabel(busiest.month)}: ${n(busiest.messages)}`}>
            {data.months.map((m) => (
              <div key={m.month} className="ov-month" title={`${monthLabel(m.month)}: ${n(m.messages)} üzenet`}>
                <div className="ov-month-bar" style={{ height: `${(100 * m.messages) / topMonth}%` }} />
              </div>
            ))}
          </div>
          <div className="ov-axis muted"><span>{monthLabel(data.months[0].month)}</span><span>legtöbb: {monthLabel(busiest.month)} ({n(busiest.messages)})</span><span>{monthLabel(data.months[data.months.length - 1].month)}</span></div>
        </section>

        <section className="ov-card">
          <h3>Legaktívabb kapcsolatok</h3>
          <ol className="ov-top">
            {data.top.map((c) => (
              <li key={c.id}>
                <button type="button" className="link" onClick={() => openPerson(c.id, c.name)}>{c.name}</button>
                <span className="ov-top-bar"><span style={{ width: `${(100 * c.messages) / topContact}%` }} /></span>
                <span className="num">{n(c.messages)}</span>
                <span className="muted ov-top-range">{formatRange(c.first_ts, c.last_ts)}</span>
              </li>
            ))}
          </ol>
        </section>

        <section className="ov-card">
          <h3>Legutóbbi műveletek</h3>
          <ol className="ov-recent">
            {data.recent.map((a, i) => (
              <li key={i}><span className="muted">{formatTs(a.ts)}</span> <strong>{a.label}</strong>{a.summary && <span className="muted"> · {a.summary}</span>}</li>
            ))}
          </ol>
        </section>
      </div>

      <section className="ov-card">
        <h3>Források</h3>
        <table className="ov-sources">
          <thead><tr><th>#</th><th>Típus</th><th>Útvonal</th><th className="num">Üzenet</th><th>Importálva</th></tr></thead>
          <tbody>
            {data.sources.map((s) => (
              <tr key={s.id}><td>{s.id}</td><td>{s.kind}</td><td className="mono">{s.path}</td><td className="num">{n(s.messages)}</td><td>{formatTs(s.imported_at)}</td></tr>
            ))}
          </tbody>
        </table>
      </section>
    </section>
  );
}
