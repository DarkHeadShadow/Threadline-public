import { useEffect, useState } from 'react';
import { AddToReport } from './AddToReport';
import { apiGet } from '../api';
import { formatTs, PLATFORM_GLYPH, PLATFORM_LABEL } from '../format';
import { useStore } from '../store';
import { MarkToggle, setMarked } from './Marks';
import { useAction } from './PeopleOps';

interface PersonCount { person_id: number | null; person: string; count: number; by_owner: number; by_them: number }
interface Item {
  message_id: number; ts: number; conversation_id: number; conversation: string; platform: string; sender: string; by_owner: boolean;
  by_person_id: number | null; by_person: string; person_id: number | null; person: string; how: 'unsent' | 'deleted'; marked: boolean;
}
interface Burst { start_ts: number; end_ts: number; count: number; sender: string; by_owner: boolean; conversation: string; platform: string; first_message_id: number; person_id: number | null; person: string }
interface Page {
  total: number; by_owner: number; by_others: number; bursts: number; persons: PersonCount[]; months: { month: string; count: number }[];
  filtered: number; ids: number[]; burst_list: Burst[]; items: Item[];
}
interface Line { id: number; ts: number; direction: string; kind: string; sender: string; body: string }

const PAGE = 100;
const n = (v: number) => v.toLocaleString('hu-HU');
const MONTHS = ['jan.', 'febr.', 'márc.', 'ápr.', 'máj.', 'jún.', 'júl.', 'aug.', 'szept.', 'okt.', 'nov.', 'dec.'];
const monthLabel = (m: string) => `${m.slice(0, 4)}. ${MONTHS[Number(m.slice(5, 7)) - 1]}`;
const minutes = (ms: number) => Math.max(1, Math.round(ms / 60000));

/** What the take-back sits between: the messages right before and after it in the conversation. */
function Context({ id }: { id: number }) {
  const [data, setData] = useState<{ before: Line[]; after: Line[] } | null>(null);
  useEffect(() => { apiGet<{ before: Line[]; after: Line[] }>(`/unsent/${id}/context`).then(setData).catch(() => setData({ before: [], after: [] })); }, [id]);
  if (!data) return <p className="muted">Betöltés…</p>;
  const line = (l: Line) => (
    <li key={l.id} className={l.direction}><span className="muted">{formatTs(l.ts)} · {l.sender || '—'}:</span> {l.body || <em className="muted">({l.kind})</em>}</li>
  );
  return (
    <ol className="unsent-context">
      {data.before.map(line)}
      <li className="unsent-here">↶ itt a visszavont üzenet</li>
      {data.after.map(line)}
    </ol>
  );
}

/** Unsent (Messenger) and deleted (WhatsApp) messages: who took messages back, how many, when, and in bursts. */
export function UnsentView() {
  const [by, setBy] = useState<'owner' | 'others' | null>(null);
  const [person, setPerson] = useState<PersonCount | null>(null);
  const [page, setPage] = useState<Page | null>(null);
  const [more, setMore] = useState<Item[]>([]);
  const [open, setOpen] = useState<number | null>(null);
  const [error, setError] = useState('');
  const focus = useStore((s) => s.focusMessage);
  const { busy, error: actionError, run } = useAction();
  const params = (offset: number) => ({ by: by ?? undefined, person_id: person?.person_id ?? undefined, offset, limit: PAGE });
  useEffect(() => {
    const controller = new AbortController();
    apiGet<Page>('/unsent', params(0), controller.signal).then((p) => { setPage(p); setMore([]); setOpen(null); })
      .catch((e: unknown) => { if (!controller.signal.aborted) setError(e instanceof Error ? e.message : String(e)); });
    return () => controller.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [by, person]);

  if (error) return <p className="notice error">{error}</p>;
  if (!page) return <p className="notice">Az üzenetek átnézése…</p>;
  const items = [...page.items, ...more];
  const top = Math.max(1, ...page.months.map((m) => m.count));
  const openAt = (id: number, ts: number, pid: number | null, name: string) => focus({ message_id: id, ts, person_id: pid, person: name });
  return (
    <section className="panel-pad unsent-view">
      <h2>Visszavont üzenetek</h2>
      <p className="muted">
        Az export a visszavont (Messenger) és a törölt (WhatsApp) üzenetnek csak a nyomát őrzi meg, a szövegét nem: azt, hogy ki, mikor és melyik
        beszélgetésben vont vissza üzenetet. Ez maga is támpont – különösen, ha valaki egy rövid idő alatt sok üzenetet vont vissza (<em>hullám</em>:
        legalább 3 visszavonás ugyanabban a beszélgetésben, legfeljebb 10 perces közökkel). Ki vonta vissza: a küldő neve alapján, a beszélgetés
        többi üzenetéhez igazítva.
      </p>
      {page.total === 0 ? <p className="notice">Az ügyben nincs visszavont vagy törölt üzenet.</p> : (
        <>
          <div className="call-tiles">
            <div><span>Visszavont / törölt</span><strong>{n(page.total)}</strong></div>
            <div><span>a tulajdonos vonta vissza</span><strong>{n(page.by_owner)}</strong></div>
            <div><span>mások vonták vissza</span><strong>{n(page.by_others)}</strong></div>
            <div><span>Hullám</span><strong>{n(page.bursts)}</strong></div>
          </div>

          <section className="ov-card">
            <h3>Havonta</h3>
            <div className="ov-months" role="img" aria-label="Visszavont üzenetek havonta">
              {page.months.map((m) => (
                <div key={m.month} className="ov-month" title={`${monthLabel(m.month)}: ${n(m.count)}`}>
                  <div className="ov-month-bar" style={{ height: `${(m.count / top) * 100}%` }} />
                </div>
              ))}
            </div>
            {page.months.length > 0 && <div className="ov-axis muted"><span>{monthLabel(page.months[0].month)}</span><span>{monthLabel(page.months[page.months.length - 1].month)}</span></div>}
          </section>

          <div className="notes-tools">
            <div className="seg-switch" role="tablist" aria-label="Ki vonta vissza">
              {([[null, 'Mind'], ['owner', 'A tulajdonos'], ['others', 'Mások']] as const).map(([v, label]) => (
                <button key={label} type="button" role="tab" aria-selected={by === v} className={by === v ? 'on' : ''} onClick={() => setBy(v)}>{label}</button>
              ))}
            </div>
            {person && <span className="chip on">{person.person} <button type="button" className="link" onClick={() => setPerson(null)}>✕</button></span>}
          </div>
          {!person && (
            <div className="kw-chips" aria-label="Személyek">
              {page.persons.slice(0, 24).map((p) => (
                <button key={String(p.person_id)} type="button" className="chip" title={`a tulajdonos: ${n(p.by_owner)} · ő / mások: ${n(p.by_them)}`} onClick={() => setPerson(p)}>
                  {p.person} <span className="count">{n(p.count)}</span>
                </button>
              ))}
              {page.persons.length > 24 && <span className="muted">+{n(page.persons.length - 24)} további személy</span>}
            </div>
          )}

          {page.burst_list.length > 0 && (
            <section className="ov-card">
              <h3>Hullámok ({n(page.burst_list.length)})</h3>
              <ol className="unsent-bursts">
                {page.burst_list.map((b) => (
                  <li key={`${b.first_message_id}`}>
                    <button type="button" className="link" title="Megnyitás az idővonalon" onClick={() => openAt(b.first_message_id, b.start_ts, b.person_id, b.person)}>
                      <strong>{n(b.count)} visszavonás {minutes(b.end_ts - b.start_ts)} perc alatt</strong>
                    </button>
                    {' · '}{b.by_owner ? 'a tulajdonos' : b.sender} <span className="muted">· {formatTs(b.start_ts)} · {PLATFORM_LABEL[b.platform] ?? b.platform}{b.conversation ? ` · ${b.conversation}` : ''}</span>
                  </li>
                ))}
              </ol>
            </section>
          )}

          <div className="kw-actions">
            <strong>{n(page.filtered)}</strong> <span className="muted">visszavont üzenet a szűréssel</span>
            <button type="button" disabled={busy || !page.ids.length} title="A szűrt visszavonások megjelölése; a megjelöltekből jelentés készíthető"
              onClick={() => void run(() => setMarked(page.ids, true))}>★ Mind megjelölése ({n(page.ids.length)})</button>
            {actionError && <span className="notice error">{actionError}</span>}
          </div>
          <ol className="kw-hits">
            {items.map((x) => (
              <li key={x.message_id} className="marked-item system" style={{ ['--p' as string]: `var(--p-${x.platform}, var(--accent))` }}>
                <MarkToggle message={{ id: x.message_id, marked: x.marked }} />
                <AddToReport compact items={[{ kind: 'message', ref: String(x.message_id) }]} />
                <div className="unsent-row">
                  <button type="button" className="marked-open" title="Megnyitás az idővonalon" onClick={() => openAt(x.message_id, x.ts, x.person_id, x.person)}>
                    <span className="marked-head">
                      <span className="badge" aria-hidden="true">{PLATFORM_GLYPH[x.platform] ?? '?'}</span>
                      <strong>↶ {x.by_owner ? 'a tulajdonos' : (x.by_person || x.sender || '—')}</strong>
                      <span className="muted">{formatTs(x.ts)} · {PLATFORM_LABEL[x.platform] ?? x.platform}{x.conversation ? ` · ${x.conversation}` : ''}{x.how === 'deleted' ? ' · törölt' : ''}</span>
                    </span>
                  </button>
                  <button type="button" className="link" onClick={() => setOpen(open === x.message_id ? null : x.message_id)}>{open === x.message_id ? 'Környezet elrejtése' : 'Előtte / utána'}</button>
                  {open === x.message_id && <Context id={x.message_id} />}
                </div>
              </li>
            ))}
          </ol>
          {items.length < page.filtered && (
            <button type="button" disabled={busy} onClick={() => void run(async () => {
              const next = await apiGet<Page>('/unsent', params(items.length));
              setMore((m) => [...m, ...next.items]);
            })}>Továbbiak ({n(page.filtered - items.length)})</button>
          )}
        </>
      )}
    </section>
  );
}
