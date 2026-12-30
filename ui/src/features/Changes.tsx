import { useState } from 'react';
import { formatDay, PLATFORM_LABEL } from '../format';
import { useStore } from '../store';
import { useApi } from './Views';

interface Change {
  kind: 'silence' | 'surge' | 'night' | 'channel'; person_id: number; person: string; from_ts: number; to_ts: number | null; days: number;
  before: number; after: number; peak: number; usual: number; score: number; message_id: number;
  platform: string; others_before: Record<string, number>; moved: boolean;
}
interface Series { person_id: number; start: number; weeks: number[]; nights: number[] }
interface Data { people: number; case_end: number | null; changes: Change[]; series: Series[] }

const WEEK = 7 * 86_400_000;
const PAGE = 60;
const n = (v: number) => v.toLocaleString('hu-HU');
const days = (d: number) => `${n(Math.round(d))} nap`;
const KIND_LABEL: Record<Change['kind'], string> = { silence: '⏸ Elhallgatás', surge: '⤴ Megugrás', night: '🌙 Éjszakai aktivitás', channel: '⇄ Csatornaváltás' };
const OPEN_LABEL: Record<Change['kind'], string> = {
  silence: 'az utolsó üzenet a csend előtt', surge: 'a hét első üzenete', night: 'a hét első éjszakai üzenete', channel: 'az első üzenet az új csatornán',
};
const platform = (p: string) => PLATFORM_LABEL[p] ?? p;

/** The person's weeks as bars, the change's stretch marked. */
function Spark({ series, change, end }: { series: Series; change: Change; end: number | null }) {
  const weeks = change.kind === 'night' ? series.nights : series.weeks;
  const w = 300;
  const h = 40;
  const bar = w / Math.max(1, weeks.length);
  const top = Math.max(1, ...weeks);
  const x = (ts: number) => ((ts - series.start) / WEEK) * bar;
  const from = x(change.from_ts);
  const to = x(change.to_ts ?? end ?? change.from_ts);
  return (
    <svg className="spark" viewBox={`0 0 ${w} ${h}`} width={w} height={h} role="img"
      aria-label={`Heti ${change.kind === 'night' ? 'éjszakai ' : ''}üzenetszám ${weeks.length} héten át; a legtöbb ${n(top)} egy héten`}>
      <rect x={Math.max(0, from)} y={0} width={Math.max(2, to - from)} height={h} className={`spark-span ${change.kind}`} />
      {weeks.map((v, i) => v > 0 && <rect key={i} x={i * bar} y={h - (h - 2) * (v / top)} width={Math.max(1, bar - (bar > 3 ? 1 : 0))} height={(h - 2) * (v / top)} className="spark-bar" />)}
    </svg>
  );
}

export function ChangesView() {
  const [silenceDays, setSilenceDays] = useState(30);
  const [minBefore, setMinBefore] = useState(50);
  const [factor, setFactor] = useState(5);
  const [minSurge, setMinSurge] = useState(50);
  const [minMessages, setMinMessages] = useState(100);
  const [nightFactor, setNightFactor] = useState(4);
  const [minNight, setMinNight] = useState(20);
  const [minChannel, setMinChannel] = useState(20);
  const [kind, setKind] = useState<'all' | Change['kind']>('all');
  const [order, setOrder] = useState<'weight' | 'time'>('weight');
  const [shown, setShown] = useState(PAGE);
  const { data, error } = useApi<Data>('/changes', {
    silence_days: silenceDays, min_before: minBefore, factor, min_surge: minSurge, min_messages: minMessages,
    night_factor: nightFactor, min_night: minNight, min_channel: minChannel,
  });
  const focus = useStore((s) => s.focusMessage);
  const openPerson = useStore((s) => s.openPerson);
  if (error) return <p className="notice error">{error}</p>;

  const series = new Map((data?.series ?? []).map((s) => [s.person_id, s]));
  const all = data?.changes ?? [];
  const count = (k: Change['kind']) => all.filter((c) => c.kind === k).length;
  const list = all.filter((c) => kind === 'all' || c.kind === kind)
    .sort((a, b) => (order === 'time' ? a.from_ts - b.from_ts : b.score - a.score));
  const num = (label: string, value: number, set: (v: number) => void, min: number, max: number, step = 1) => (
    <label className="field-inline">{label}
      <input type="number" value={value} min={min} max={max} step={step} onChange={(e) => { const v = Number(e.target.value); if (v >= min && v <= max) { set(v); setShown(PAGE); } }} />
    </label>
  );

  return (
    <section className="panel-pad changes-view">
      <h2>Kommunikációs változások</h2>
      <p className="muted">
        Személyenként: ahol a beszélgetés hirtelen elhallgatott, egy héten feltűnően megugrott, szokatlanul sok volt éjjel (0–6 óra), vagy új
        csatornán folytatódott (pl. Messenger után Telegram – csak ha a két fiók egy személyhez tartozik). Egyszerű, kézzel ellenőrizhető szabályok
        (lent állíthatók); a talált pont egy kattintással megnyílik az idővonalon. A program nem ítél: azt mutatja, hol érdemes megnézni.
      </p>
      <details className="changes-rules">
        <summary>Küszöbök</summary>
        <div className="notes-tools">
          {num('Csend legalább (nap)', silenceDays, setSilenceDays, 7, 365)}
          {num('előtte 30 napban legalább (üzenet)', minBefore, setMinBefore, 1, 10000)}
        </div>
        <div className="notes-tools">
          {num('Megugrás: a szokásos hét legalább', factor, setFactor, 1.5, 50, 0.5)}<span className="muted">-szerese,</span>
          {num('és legalább (üzenet/hét)', minSurge, setMinSurge, 1, 10000)}
        </div>
        <div className="notes-tools">
          {num('Éjjel (0–6 óra): a szokásos legalább', nightFactor, setNightFactor, 1.5, 50, 0.5)}<span className="muted">-szerese,</span>
          {num('és legalább (éjszakai üzenet/hét)', minNight, setMinNight, 1, 10000)}
        </div>
        <div className="notes-tools">{num('Új csatorna: legalább ennyi üzenet ott', minChannel, setMinChannel, 1, 100000)}<span className="muted">(legalább 30 nappal az első üzenet után)</span></div>
        <div className="notes-tools">{num('Csak akivel legalább ennyi üzenet volt', minMessages, setMinMessages, 10, 100000)}</div>
        <p className="muted">A szokásos hét: azoknak a heteknek a mediánja, amelyekben volt üzenet; a szokásos éjszakai forgalom: az éjszakai üzenetek
          átlaga az aktív heteken. A hetek hétfőtől vasárnapig tartanak (Europe/Budapest). Csatornaváltás: ha az új csatorna indulása utáni 30 napban a régiek
          forgalma legfeljebb a fele az előtte lévő 30 napénak, „átköltözés”, különben „új csatorna a régi mellett”.</p>
      </details>
      {!data && <p className="notice">Számolás…</p>}
      {data && (
        <>
          <div className="notes-tools">
            <div className="seg-switch" role="tablist" aria-label="Fajta">
              {([['all', 'Mind', all.length], ['silence', 'Elhallgatás', count('silence')], ['surge', 'Megugrás', count('surge')],
                ['night', 'Éjszaka', count('night')], ['channel', 'Csatornaváltás', count('channel')]] as const).map(([id, label, c]) => (
                <button key={id} type="button" role="tab" aria-selected={kind === id} className={kind === id ? 'on' : ''} onClick={() => { setKind(id); setShown(PAGE); }}>
                  {label} <span className="count">{n(c)}</span>
                </button>
              ))}
            </div>
            <select value={order} aria-label="Sorrend" onChange={(e) => setOrder(e.target.value as typeof order)}>
              <option value="weight">A legjelentősebbek elöl</option>
              <option value="time">Időrendben</option>
            </select>
            <span className="muted">{n(data.people)} személy vizsgálva</span>
          </div>
          {!list.length && <p className="notice">Ezekkel a küszöbökkel nincs találat.</p>}
          <ol className="change-list">
            {list.slice(0, shown).map((c) => {
              const s = series.get(c.person_id);
              return (
                <li key={`${c.kind}-${c.person_id}-${c.from_ts}`} className={`change ${c.kind}`}>
                  <div className="change-text">
                    <div className="change-head">
                      <span className={`change-kind ${c.kind}`}>{KIND_LABEL[c.kind]}</span>
                      <button type="button" className="link" onClick={() => openPerson(c.person_id, c.person)}><strong>{c.person}</strong></button>
                      <span className="muted">{c.kind === 'channel' ? `kezdete: ${formatDay(c.from_ts)}` : <>{formatDay(c.from_ts)}{c.to_ts ? ` – ${formatDay(c.kind === 'silence' ? c.to_ts : c.to_ts - 1)}` : ' óta'}</>}</span>
                    </div>
                    <p>
                      {c.kind === 'silence'
                        ? <>{days(c.days)} csend, előtte 30 nap alatt <strong>{n(c.before)}</strong> üzenet; {c.to_ts ? <>utána 30 nap alatt {n(c.after)}.</> : <>azóta nincs üzenet (a bizonyíték végéig).</>}</>
                        : c.kind === 'surge'
                          ? <><strong>{n(c.peak)}</strong> üzenet egy héten – a szokásos {n(c.usual)}/hét {(c.peak / Math.max(c.usual, 1)).toFixed(1).replace('.', ',')}-szerese; előtte 30 napban {n(c.before)}, utána {n(c.after)}.</>
                          : c.kind === 'night'
                            ? <><strong>{n(c.peak)}</strong> éjszakai (0–6 óra) üzenet egy héten – a szokásos {n(c.usual)}/hét {(c.peak / Math.max(c.usual, 1)).toFixed(1).replace('.', ',')}-szerese; az előtte lévő 4 héten {n(c.before)}, utána {n(c.after)} éjszakai.</>
                            : <><strong>{c.moved ? 'Átköltözés' : 'Új csatorna a régi mellett'}: {platform(c.platform)}</strong> – az első 30 napban {n(c.peak)} üzenet ott;
                              a többi csatornán ({Object.keys(c.others_before).map(platform).join(', ') || '—'}) előtte 30 nap alatt {n(c.before)}, utána {n(c.after)}.</>}
                    </p>
                    <button type="button" className="link" onClick={() => focus({ message_id: c.message_id, ts: c.from_ts, person_id: c.person_id, person: c.person })}>
                      Megnyitás az idővonalon ({OPEN_LABEL[c.kind]})
                    </button>
                  </div>
                  {s && <Spark series={s} change={c} end={data.case_end} />}
                </li>
              );
            })}
          </ol>
          {list.length > shown && <button type="button" onClick={() => setShown((v) => v + PAGE)}>Továbbiak ({n(list.length - shown)})</button>}
        </>
      )}
    </section>
  );
}
