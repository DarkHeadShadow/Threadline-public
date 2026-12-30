import { useEffect, useMemo, useState } from 'react';
import { AddToReport } from './AddToReport';
import { apiGet, apiPost, downloadReport, type Person, type Report } from '../api';
import { formatBytes, formatTs, PLATFORM_GLYPH } from '../format';
import { useStore } from '../store';
import { fromLocalInput, PRECISION_LABEL, toLocalInput, whenText, type Precision } from './chronologyUtil';
import { ExportMenu } from './Export';
import { PdfButtons } from './Pdf';
import { Modal, useAction } from './PeopleOps';
import { useApi } from './Views';

interface LinkedMessage { message_id: number; exists: boolean; ts: number | null; sender: string; snippet: string; platform: string; conversation: string; person_id: number | null; person: string }
interface EventPerson { person_id: number; name: string; from_messages: boolean }
export interface ChronoEvent {
  id: number; ts: number; end_ts: number | null; precision: Precision; title: string; body: string; category: string;
  created_at: number; updated_at: number; revisions: number; messages: LinkedMessage[]; persons: EventPerson[];
}
interface Listing { events: ChronoEvent[]; categories: string[]; total: number }
interface Revision { revision: number; action: 'create' | 'edit' | 'delete'; ts: number; title: string; body: string; category: string; precision: Precision; message_ids: number[] }

const SUGGESTED = ['Találkozó', 'Pénzmozgás', 'Fenyegetés', 'Hívás', 'Utazás', 'Átadás', 'Megállapodás', 'Konfliktus'];
const ACTION_LABEL = { create: 'létrehozva', edit: 'módosítva', delete: 'törölve' };

interface Draft { ts: number; message_ids: number[]; title?: string }

function Editor({ event, draft, categories, onClose, onSaved }: {
  event: ChronoEvent | null; draft: Draft | null; categories: string[]; onClose(): void; onSaved(): void;
}) {
  const [start, setStart] = useState(toLocalInput(event?.ts ?? draft?.ts ?? Date.now()));
  const [end, setEnd] = useState(event?.end_ts != null ? toLocalInput(event.end_ts) : '');
  const [precision, setPrecision] = useState<Precision>(event?.precision ?? 'time');
  const [title, setTitle] = useState(event?.title ?? draft?.title ?? '');
  const [category, setCategory] = useState(event?.category ?? '');
  const [body, setBody] = useState(event?.body ?? '');
  const [messages, setMessages] = useState<number[]>(event?.messages.map((m) => m.message_id) ?? draft?.message_ids ?? []);
  const [people, setPeople] = useState<number[]>(event?.persons.filter((p) => !p.from_messages).map((p) => p.person_id) ?? []);
  const [adding, setAdding] = useState('');
  const selected = useStore((s) => s.selectedMessageId);
  const { data: persons } = useApi<Person[]>('/persons');
  const { busy, error, run } = useAction();
  const [fetched, setFetched] = useState<Record<number, LinkedMessage>>({});
  const known = new Map<number, LinkedMessage>([...(event?.messages ?? []).map((m) => [m.message_id, m] as const), ...Object.entries(fetched).map(([k, v]) => [Number(k), v] as const)]);
  useEffect(() => {
    for (const id of messages) {
      if (known.has(id)) continue;
      apiGet<{ id: number; ts: number; sender: string; body: string; platform: string; conversation: string; person_id: number | null }>(`/messages/${id}`)
        .then((m) => setFetched((f) => ({ ...f, [id]: { message_id: id, exists: true, ts: m.ts, sender: m.sender, snippet: m.body.slice(0, 160), platform: m.platform, conversation: m.conversation, person_id: m.person_id, person: '' } })))
        .catch(() => { /* shown as unknown */ });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [messages.join(',')]);
  const ts = fromLocalInput(start);
  const endTs = end ? fromLocalInput(end) : null;
  const invalid = ts === null || (end !== '' && (endTs === null || endTs < ts)) || !title.trim();
  const save = () => void run(async () => {
    const payload = { ts, end_ts: endTs, precision, title, body, category, message_ids: messages, person_ids: people };
    await apiPost(event ? `/chronology/${event.id}/edit` : '/chronology', payload);
    onSaved();
  });
  const name = (id: number) => persons?.find((p) => p.id === id)?.name ?? `#${id}`;
  return (
    <Modal title={event ? 'Esemény szerkesztése' : 'Új esemény a kronológiában'} onClose={onClose} wide>
      <form className="chrono-editor" onSubmit={(e) => { e.preventDefault(); if (!invalid) save(); }}>
        <div className="chrono-when">
          <label className="field">Mikor<input type="datetime-local" value={start} onChange={(e) => setStart(e.target.value)} required /></label>
          <label className="field">Vége (ha időszak)<input type="datetime-local" value={end} onChange={(e) => setEnd(e.target.value)} /></label>
          <label className="field">Pontosság
            <select value={precision} onChange={(e) => setPrecision(e.target.value as Precision)}>
              {(Object.keys(PRECISION_LABEL) as Precision[]).map((p) => <option key={p} value={p}>{PRECISION_LABEL[p]}</option>)}
            </select>
          </label>
        </div>
        {ts !== null && <p className="muted">Így jelenik meg: <strong>{whenText(ts, precision, endTs)}</strong></p>}
        <label className="field">Megnevezés<input value={title} maxLength={200} onChange={(e) => setTitle(e.target.value)} placeholder="pl. Találkozó a garázsnál" autoFocus /></label>
        <label className="field">Kategória
          <input value={category} maxLength={60} list="chrono-categories" onChange={(e) => setCategory(e.target.value)} placeholder="pl. Találkozó, Pénzmozgás" />
          <datalist id="chrono-categories">{[...new Set([...categories, ...SUGGESTED])].map((c) => <option key={c} value={c} />)}</datalist>
        </label>
        <label className="field">Leírás (vizsgálói megállapítás)
          <textarea rows={5} value={body} maxLength={10000} onChange={(e) => setBody(e.target.value)} placeholder="Mi történt, és mire alapozod." />
        </label>
        <fieldset className="chrono-links">
          <legend>Alátámasztó üzenetek ({messages.length})</legend>
          {messages.length === 0 && <p className="muted">Még nincs üzenet. Jelölj ki egy üzenetet az idővonalon, majd add hozzá.</p>}
          <ul>
            {messages.map((id) => {
              const m = known.get(id);
              return (
                <li key={id}>
                  <span className="mono">#{id}</span> {m ? <><strong>{m.sender}</strong> <span className="muted">{m.ts ? formatTs(m.ts) : ''}</span> {m.snippet}</> : <span className="muted">(mentéskor betöltődik)</span>}
                  <button type="button" className="link" aria-label={`#${id} eltávolítása`} onClick={() => setMessages((x) => x.filter((i) => i !== id))}>eltávolítás</button>
                </li>
              );
            })}
          </ul>
          <button type="button" disabled={selected === null || messages.includes(selected ?? -1)} title={selected === null ? 'Előbb jelölj ki egy üzenetet' : undefined}
            onClick={() => selected !== null && setMessages((x) => [...x, selected])}>＋ A kijelölt üzenet{selected !== null ? ` (#${selected})` : ''}</button>
        </fieldset>
        <fieldset className="chrono-links">
          <legend>További érintettek</legend>
          <p className="muted">Az üzenetek személyei maguktól érintettek; itt azokat add meg, akik üzenet nélkül is érintettek.</p>
          <div className="chips">
            {people.map((id) => <span key={id} className="chip">{name(id)} <button type="button" className="link" aria-label={`${name(id)} eltávolítása`} onClick={() => setPeople((x) => x.filter((i) => i !== id))}>×</button></span>)}
          </div>
          <select value={adding} aria-label="Személy hozzáadása" onChange={(e) => { const v = Number(e.target.value); if (v && !people.includes(v)) setPeople((x) => [...x, v]); setAdding(''); }}>
            <option value="">＋ Személy hozzáadása…</option>
            {(persons ?? []).filter((p) => !people.includes(p.id)).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
        </fieldset>
        {error && <p className="notice error" role="alert">{error}</p>}
        <div className="actions">
          <button type="button" onClick={onClose}>Mégse</button>
          <button type="submit" className="primary" disabled={busy || invalid}>{busy ? 'Mentés…' : 'Mentés'}</button>
        </div>
      </form>
    </Modal>
  );
}

function History({ event, onClose }: { event: ChronoEvent; onClose(): void }) {
  const { data, error } = useApi<Revision[]>(`/chronology/${event.id}/history`);
  return (
    <Modal title={`Változatok – ${event.title}`} onClose={onClose} wide>
      {error && <p className="notice error">{error}</p>}
      <ol className="chrono-history">
        {(data ?? []).map((r) => (
          <li key={r.revision}>
            <div className="muted">{r.revision}. változat · {ACTION_LABEL[r.action]} · {formatTs(r.ts)}</div>
            <strong>{r.title}</strong>{r.category && <span className="chrono-cat">{r.category}</span>}
            {r.body && <div className="chrono-body">{r.body}</div>}
            <div className="muted">Üzenetek: {r.message_ids.length ? r.message_ids.map((i) => `#${i}`).join(', ') : '—'}</div>
          </li>
        ))}
      </ol>
    </Modal>
  );
}

function ReportDone({ report, onClose }: { report: Report; onClose(): void }) {
  const { busy, error, run } = useAction();
  return (
    <Modal title="Elkészült a kronológia-jelentés" onClose={onClose}>
      <p>{report.messages.toLocaleString('hu-HU')} alátámasztó üzenet, {formatBytes(report.size)}. A fájl az ügy <code>reports/</code> mappájába került, a SHA-256 hash-e az audit-naplóba; a Jelentések oldalon is megtalálod.</p>
      <dl className="report-facts">
        <div><dt>Fájl</dt><dd className="mono">{report.file}</dd></div>
        <div><dt>SHA-256</dt><dd className="mono">{report.sha256}</dd></div>
      </dl>
      {error && <p className="notice error" role="alert">{error}</p>}
      <div className="actions">
        <button type="button" onClick={onClose}>Bezárás</button>
        <PdfButtons report={report.file} />
        <button type="button" className="primary" disabled={busy} onClick={() => void run(() => downloadReport(report.file))}>Letöltés</button>
      </div>
    </Modal>
  );
}

/** The investigator's sequence of events, each resting on messages of the case. */
export function ChronologyView() {
  const [revision, setRevision] = useState(0);
  const [category, setCategory] = useState<string | null>(null);
  const [personId, setPersonId] = useState<number | null>(null);
  const { data, error } = useApi<Listing>('/chronology', { r: revision });
  const [editing, setEditing] = useState<ChronoEvent | 'new' | null>(null);
  const [history, setHistory] = useState<ChronoEvent | null>(null);
  const [report, setReport] = useState<Report | null>(null);
  const draft = useStore((s) => s.chronologyDraft);
  const takeDraft = useStore((s) => s.takeChronologyDraft);
  const bump = useStore((s) => s.bump);
  const focus = useStore((s) => s.focusMessage);
  const openPerson = useStore((s) => s.openPerson);
  const { busy, error: actionError, run } = useAction();
  useEffect(() => { if (draft) setEditing('new'); }, [draft]);

  const all = data?.events ?? [];
  const involved = useMemo(() => {
    const seen = new Map<number, string>();
    for (const e of all) for (const p of e.persons) seen.set(p.person_id, p.name);
    return [...seen].sort((a, b) => a[1].localeCompare(b[1], 'hu'));
  }, [all]);
  const shown = all.filter((e) => (category === null || e.category === category) && (personId === null || e.persons.some((p) => p.person_id === personId)));
  let lastYear = '';
  const close = () => { setEditing(null); if (draft) takeDraft(); };

  return (
    <section className="panel-pad chronology-view">
      <h2>Kronológia</h2>
      <p className="muted">
        A vizsgálat eseménysora: mi történt, mikor (amilyen pontosan tudható), és mely üzenetek támasztják alá. Az esemény a vizsgáló
        megállapítása, nem a bizonyíték része; minden változata megmarad, és minden módosítás az audit-naplóba kerül. Üzenetet az
        üzenet részleteinél a „＋ Kronológiába” gombbal, vagy itt a szerkesztőben a kijelölt üzenettel adhatsz hozzá.
      </p>
      <div className="chrono-tools">
        <button type="button" className="primary" onClick={() => setEditing('new')}>＋ Új esemény</button>
        <button type="button" disabled={busy || !shown.length} onClick={() => void run(async () => {
          setReport(await apiPost<Report>('/chronology/report', {
            person_id: personId ?? undefined, category: category ?? undefined,
          }));
        })}>Jelentés a kronológiából{category || personId !== null ? ' (szűrt)' : ''}…</button>
        <ExportMenu disabled={!shown.length} request={{ kind: 'chronology', person_id: personId ?? undefined, search: category ?? undefined }} />
        {shown.length > 0 && <AddToReport label={shown.length === all.length ? 'Mind a jelentésbe' : 'A szűrt események a jelentésbe'}
          items={shown.map((e) => ({ kind: 'event' as const, ref: String(e.id) }))} />}
        {actionError && <span className="notice error" role="alert">{actionError}</span>}
      </div>
      {(data?.categories.length ?? 0) > 0 && (
        <div className="chips" aria-label="Kategóriák">
          <button type="button" className={`chip${category === null ? ' on' : ''}`} onClick={() => setCategory(null)}>Minden kategória</button>
          {data?.categories.map((c) => (
            <button key={c} type="button" className={`chip${category === c ? ' on' : ''}`} onClick={() => setCategory(category === c ? null : c)}>
              {c} <span className="count">{all.filter((e) => e.category === c).length}</span>
            </button>
          ))}
        </div>
      )}
      {involved.length > 0 && (
        <label className="chrono-person">Személy:{' '}
          <select value={personId ?? ''} onChange={(e) => setPersonId(e.target.value ? Number(e.target.value) : null)}>
            <option value="">mindenki</option>
            {involved.map(([id, name]) => <option key={id} value={id}>{name}</option>)}
          </select>
        </label>
      )}
      {error && <p className="notice error">{error}</p>}
      {data && data.total === 0 && <p className="notice">Még nincs esemény. Kezdd az „＋ Új esemény” gombbal, vagy egy üzenetnél a „＋ Kronológiába” gombbal.</p>}
      {data && data.total > 0 && !shown.length && <p className="notice">Ezzel a szűréssel nincs esemény.</p>}
      <ol className="chrono-list">
        {shown.map((e) => {
          const year = whenText(e.ts, 'month').slice(0, 4);
          const head = year !== lastYear ? <li key={`y${year}`} className="chrono-year" aria-hidden="true">{year}</li> : null;
          lastYear = year;
          return [head, (
            <li key={e.id} className="chrono-event">
              <div className="chrono-dot" aria-hidden="true" />
              <div className="chrono-card">
                <div className="chrono-when-text">{whenText(e.ts, e.precision, e.end_ts)}{e.category && <span className="chrono-cat">{e.category}</span>}</div>
                <h3>{e.title}</h3>
                {e.persons.length > 0 && (
                  <div className="chrono-persons">
                    {e.persons.map((p) => (
                      <button key={p.person_id} type="button" className="link" title={p.from_messages ? 'Egy hozzá kötött üzenet szerint érintett' : 'Kézzel megadva'}
                        onClick={() => openPerson(p.person_id, p.name)}>{p.name}</button>
                    ))}
                  </div>
                )}
                {e.body && <div className="chrono-body">{e.body}</div>}
                {e.messages.length > 0 && (
                  <ul className="chrono-messages">
                    {e.messages.map((m) => (
                      <li key={m.message_id}>
                        {m.exists ? (
                          <button type="button" className="link" title="Megnyitás az idővonalon" onClick={() => focus({ message_id: m.message_id, ts: m.ts, person_id: m.person_id, person: m.person })}>
                            <span className="badge" aria-hidden="true">{PLATFORM_GLYPH[m.platform] ?? '?'}</span> <strong>{m.sender || '—'}</strong>{' '}
                            <span className="muted">{m.ts ? formatTs(m.ts) : ''}</span> {m.snippet}
                          </button>
                        ) : <span className="notice error">#{m.message_id}: az üzenet nincs az ügyben</span>}
                      </li>
                    ))}
                  </ul>
                )}
                <div className="chrono-actions">
                  <button type="button" className="link" onClick={() => setEditing(e)}>Szerkesztés</button>
                  {e.revisions > 1 && <button type="button" className="link" onClick={() => setHistory(e)}>Változatok ({e.revisions})</button>}
                  <AddToReport items={[{ kind: 'event', ref: String(e.id) }]} />
                  <button type="button" className="link danger" disabled={busy} onClick={() => {
                    if (window.confirm(`Törlöd ezt az eseményt? „${e.title}” (Elrejtődik; a változatai és az audit-bejegyzés megmaradnak.)`)) {
                      void run(async () => { await apiPost(`/chronology/${e.id}/delete`); setRevision((r) => r + 1); bump(); });
                    }
                  }}>Törlés</button>
                </div>
              </div>
            </li>
          )];
        })}
      </ol>
      {editing && (
        <Editor key={editing === 'new' ? `new-${draft?.message_ids.join(',') ?? ''}` : editing.id} event={editing === 'new' ? null : editing}
          draft={editing === 'new' ? draft : null} categories={data?.categories ?? []} onClose={close}
          onSaved={() => { close(); setRevision((r) => r + 1); bump(); }} />
      )}
      {history && <History event={history} onClose={() => setHistory(null)} />}
      {report && <ReportDone report={report} onClose={() => setReport(null)} />}
    </section>
  );
}

/** In the message details: the events this message is part of, and adding it to the chronology. */
export function MessageChronology({ messageId, ts }: { messageId: number; ts: number }) {
  const [events, setEvents] = useState<{ id: number; title: string; ts: number; precision: Precision; end_ts: number | null }[]>([]);
  const start = useStore((s) => s.startChronology);
  const revision = useStore((s) => s.revision);
  useEffect(() => {
    const controller = new AbortController();
    apiGet<typeof events>(`/chronology/by-message/${messageId}`, {}, controller.signal).then(setEvents).catch(() => setEvents([]));
    return () => controller.abort();
  }, [messageId, revision]);
  return (
    <section className="detail-attachments" aria-label="Kronológia">
      <h4>Kronológia</h4>
      {events.map((e) => <div key={e.id} className="muted">🗓 {whenText(e.ts, e.precision, e.end_ts)} – {e.title}</div>)}
      <button type="button" className="link" onClick={() => start({ ts, message_ids: [messageId] })}>＋ Kronológiába</button>
    </section>
  );
}
