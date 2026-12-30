import { useEffect, useState } from 'react';
import { AddToReport, figureRef } from './AddToReport';
import { formatDay, formatTs } from '../format';
import { useStore } from '../store';
import { useApi } from './Views';

interface Emerging { word: string; first_ts: number; first_message_id: number; first_person_id: number | null; first_person: string; count: number; persons: number; adopters: number }
interface EmergingData { start_ts: number | null; after_days: number; items: Emerging[] }
interface Spread { person_id: number | null; person: string; first_ts: number; first_message_id: number; first_conversation_person_id: number | null; count: number; messages: number }
interface Path { word: string; count: number; persons: number; leaders: { person_id: number | null; person: string }[]; months: { month: string; total: number; by: Record<string, number> }[]; spread: Spread[] }

const n = (v: number) => v.toLocaleString('hu-HU');
// six categorical slots (dark surface), checked for colour-blind separation; the rest of the users in grey
const COLORS = ['#338ced', '#e76624', '#00a888', '#d28e05', '#e24d8b', '#9887ef'];
const OTHERS = '#7d828c';

/** The word's use per month as stacked bars: its main users in colour, everyone else grey. */
function PathChart({ path }: { path: Path }) {
  const months = path.months;
  if (!months.length) return null;
  const W = 900, H = 200, L = 40, B = 22, T = 8;
  const top = Math.max(1, ...months.map((m) => m.total));
  const step = (W - L - 6) / months.length;
  const bar = Math.max(1, Math.min(step - 2, 26));
  const h = (v: number) => ((H - T - B) * v) / top;
  return (
    <figure className="path-chart">
      <div className="path-legend">
        {path.leaders.map((l, i) => <span key={String(l.person_id)}><i style={{ background: COLORS[i] }} />{l.person}</span>)}
        {path.persons > path.leaders.length && <span><i style={{ background: OTHERS }} />többiek ({n(path.persons - path.leaders.length)})</span>}
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`A(z) „${path.word}” szó havonta`}>
        {[0, 0.5, 1].map((f) => (
          <g key={f}>
            <line x1={L} x2={W - 6} y1={T + (H - T - B) * (1 - f)} y2={T + (H - T - B) * (1 - f)} className="cmp-grid" />
            <text x={L - 6} y={T + (H - T - B) * (1 - f) + 4} textAnchor="end" className="cmp-axis">{n(Math.round(top * f))}</text>
          </g>
        ))}
        {months.map((m, i) => {
          const x = L + i * step + (step - bar) / 2;
          let y = H - B;
          const parts = path.leaders.map((l, k) => ({ v: m.by[String(l.person_id)] ?? 0, c: COLORS[k] }));
          const rest = m.total - parts.reduce((a, p) => a + p.v, 0);
          return (
            <g key={m.month}>
              {[...parts, { v: rest, c: OTHERS }].filter((p) => p.v > 0).map((p, k) => {
                const hh = h(p.v);
                y -= hh;
                return <rect key={k} x={x} y={y} width={bar} height={Math.max(hh - 1, 0.8)} fill={p.c} />;
              })}
              <rect x={L + i * step} y={T} width={step} height={H - T - B} className="cmp-hit">
                <title>{`${m.month}: ${n(m.total)}\n${path.leaders.map((l) => `${l.person}: ${n(m.by[String(l.person_id)] ?? 0)}`).join('\n')}`}</title>
              </rect>
              {(m.month.endsWith('-01') || i === 0) && <text x={L + i * step} y={H - 6} className="cmp-axis">{m.month.slice(0, 4)}</text>}
            </g>
          );
        })}
      </svg>
    </figure>
  );
}

function WordPath({ word }: { word: string }) {
  const { data, error } = useApi<Path>('/terms/path', { word });
  const focus = useStore((s) => s.focusMessage);
  const openPerson = useStore((s) => s.openPerson);
  const openSearch = useStore((s) => s.openSearch);
  if (error) return <p className="notice error">{error}</p>;
  if (!data) return <p className="notice">Számolás…</p>;
  if (!data.count) return <p className="notice">A(z) „{word}” szó nem fordul elő az üzenetekben (töltelékszó vagy rendszerszöveg nem számít).</p>;
  return (
    <section className="ov-card">
      <h3>„{data.word}” – {n(data.count)}× · {n(data.persons)} írója <button type="button" className="link" onClick={() => openSearch(data.word)}>🔎 Keresés</button>
        {' '}<AddToReport label="Ábra a jelentésbe" items={[{ kind: 'figure', ref: figureRef({ kind: 'word', word: data.word }) }]} /></h3>
      <PathChart path={data} />
      <h4>Ahogy terjedt</h4>
      <p className="muted">Ki írta le először, és ki mikor utána (saját üzenetben). Az első előfordulás egy kattintással megnyílik.</p>
      <table className="entities">
        <thead><tr><th>#</th><th>Ki</th><th>Először</th><th className="num">Hányszor</th><th className="num">Üzenet</th></tr></thead>
        <tbody>
          {data.spread.map((s, i) => (
            <tr key={String(s.person_id)}>
              <td className="num">{i + 1}.</td>
              <td>{s.person_id !== null ? <button type="button" className="link" onClick={() => openPerson(s.person_id as number, s.person)}>{s.person}</button> : s.person}</td>
              <td><button type="button" className="link" onClick={() => focus({ message_id: s.first_message_id, ts: s.first_ts, person_id: s.first_conversation_person_id, person: s.person })}>{formatTs(s.first_ts)}</button></td>
              <td className="num">{n(s.count)}</td><td className="num">{n(s.messages)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {data.persons > data.spread.length && <p className="muted">Az első {n(data.spread.length)} a {n(data.persons)}-ból.</p>}
    </section>
  );
}

/** Words in time: the ones that appeared during the case and spread, and the path of any one word. */
export function TermsView() {
  const termWord = useStore((s) => s.termWord);
  const openTerm = useStore((s) => s.openTerm);
  const [text, setText] = useState(termWord ?? '');
  useEffect(() => { if (termWord) setText(termWord); }, [termWord]);
  const { data, error } = useApi<EmergingData>('/terms/emerging');
  const go = () => { const w = text.trim().toLowerCase(); if (w.length >= 3) openTerm(w); };
  return (
    <section className="panel-pad terms-view">
      <h2>Kifejezések időben</h2>
      <p className="muted">
        Mikor bukkan fel egy szó, és hogyan terjed: ki írta le először, és kik vették át. Egy új becenév, fedőszó, egy új téma (egy cég, egy hely,
        egy hatóság) így időben is látszik. A szavak a jellemző kifejezésekkel azonos módon számítanak (legalább három betű, töltelékszavak és
        rendszerszövegek nélkül), a személyek a saját üzeneteik szerint.
      </p>
      <form className="term-search" onSubmit={(e) => { e.preventDefault(); go(); }}>
        <input type="search" value={text} onChange={(e) => setText(e.target.value)} placeholder="Egy szó útja (legalább 3 betű)" aria-label="Szó" />
        <button type="submit" className="primary" disabled={text.trim().length < 3}>Mutasd</button>
      </form>
      {termWord && <WordPath word={termWord} />}

      <h3>Új, terjedő kifejezések</h3>
      <p className="muted">
        Szavak, amelyek az ügy első {data ? n(data.after_days) : '60'} napja után jelentek meg, és <strong>átvették</strong> őket: olyan személyek kezdték
        használni, akik előtte már sokat írtak, és akkori szóhasználatuk szerint legalább háromszor leírták volna, ha már a szavuk lett volna – mégsem.
        Így kimaradnak azok a köznapi szavak, amelyek csak azért tűnnek újnak, mert a használóik később kerültek az ügybe. Nyom, nem megállapítás.
      </p>
      {error && <p className="notice error">{error}</p>}
      {!data && !error && <p className="notice">Számolás…</p>}
      {data && data.items.length === 0 && <p className="notice">Nincs ilyen szó.</p>}
      {data && data.items.length > 0 && (
        <table className="entities">
          <thead><tr><th>Szó</th><th>Először</th><th>Ki írta először</th><th className="num">Átvette</th><th className="num">Írója</th><th className="num">Összesen</th></tr></thead>
          <tbody>
            {data.items.map((i) => (
              <tr key={i.word} className="ent-row" tabIndex={0} onClick={() => openTerm(i.word)} onKeyDown={(e) => { if (e.key === 'Enter') openTerm(i.word); }}>
                <td><strong>{i.word}</strong></td><td>{formatDay(i.first_ts)}</td><td>{i.first_person || '—'}</td>
                <td className="num">{n(i.adopters)}</td><td className="num">{n(i.persons)}</td><td className="num">{n(i.count)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}
