import { useState } from 'react';
import { AddToReport } from './AddToReport';
import { apiPost, type MarkedMessage } from '../api';
import { formatTs, PLATFORM_GLYPH, PLATFORM_LABEL } from '../format';
import { useStore } from '../store';
import { useAction } from './PeopleOps';
import { ReportDialog } from './Reports';
import { useApi } from './Views';
import { ExportMenu } from './Export';

/** Marks or unmarks messages on the server, then tells every view (bubbles, the details, the list) without a reload. */
export async function setMarked(ids: number[], marked: boolean): Promise<void> {
  await apiPost<{ changed: number[]; total: number }>('/marks', { message_ids: ids, marked });
  useStore.getState().marksChanged(ids, marked);
}

/** Whether a message is marked: a change made in this session wins over what the page was loaded with. */
export function useMarked(message: { id: number; marked?: boolean }): boolean {
  return useStore((s) => s.marks[message.id]) ?? message.marked ?? false;
}

/** ☆ / ★ toggle. Outside the bubble's own button (a button inside a button is not allowed). */
export function MarkToggle({ message, label = false }: { message: { id: number; marked?: boolean }; label?: boolean }) {
  const marked = useMarked(message);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const toggle = async () => {
    setBusy(true);
    setError('');
    try { await setMarked([message.id], !marked); } catch (e) { setError(e instanceof Error ? e.message : String(e)); } finally { setBusy(false); }
  };
  const title = error || (marked ? 'Megjelölve – kattints a jelölés levételéhez (M)' : 'Megjelölés relevánsként (M)');
  return (
    <button type="button" className={`mark-toggle${marked ? ' on' : ''}${label ? ' with-label' : ''}${error ? ' failed' : ''}`} aria-pressed={marked}
      aria-label={marked ? 'Jelölés levétele' : 'Megjelölés'} title={title} disabled={busy} onClick={() => void toggle()}>
      {marked ? '★' : '☆'}{label && <span>{marked ? ' Megjelölve' : ' Megjelölés'}</span>}
    </button>
  );
}

/** The investigator's selection across people, in time order, and the report made of it. */
export function MarksView() {
  const revision = useStore((s) => s.marksRevision);
  const { data, error } = useApi<MarkedMessage[]>('/marks', { r: revision });
  const focus = useStore((s) => s.focusMessage);
  const openPerson = useStore((s) => s.openPerson);
  const [reporting, setReporting] = useState(false);
  const { busy, error: actionError, run } = useAction();
  const persons = new Map<string, number>();
  for (const m of data ?? []) persons.set(m.person || '—', (persons.get(m.person || '—') ?? 0) + 1);
  return (
    <section className="panel-pad marks-view">
      <h2>Megjelölt üzenetek</h2>
      <p className="muted">
        A releváns üzenetek válogatása, személytől függetlenül. Megjelölni az idővonalon a buborék melletti ☆ jellel, a részletpanelen,
        vagy egy kijelölt üzenetnél az <kbd>M</kbd> billentyűvel lehet. A jelölés a vizsgáló munkája, nem a bizonyíték része; minden
        jelölés és levétel az audit-naplóba kerül. A megjelöltekből időrendi jelentés készíthető, forrásadatokkal és hash-ekkel.
      </p>
      {error && <p className="notice error">{error}</p>}
      {actionError && <p className="notice error" role="alert">{actionError}</p>}
      {data && data.length === 0 && <p className="notice">Még nincs megjelölt üzenet.</p>}
      {data && data.length > 0 && (
        <>
          <div className="marks-summary">
            <strong>{data.length.toLocaleString('hu-HU')} üzenet</strong>
            <span className="muted">{[...persons].map(([p, n]) => `${p}: ${n}`).join(' · ')}</span>
            <button type="button" className="primary" onClick={() => setReporting(true)}>Jelentés a megjelöltekből…</button>
            <ExportMenu request={{ kind: 'marks' }} />
            <AddToReport label="Mind a jelentésbe" items={data.map((m) => ({ kind: 'message' as const, ref: String(m.message_id) }))} />
            <button type="button" disabled={busy} onClick={() => {
              if (window.confirm(`Mind a(z) ${data.length} jelölés levétele? (Az audit-naplóba bekerül.)`)) void run(() => setMarked(data.map((m) => m.message_id), false));
            }}>Összes jelölés levétele</button>
          </div>
          <ol className="marks-list">
            {data.map((m) => (
              <li key={m.message_id} className={`marked-item ${m.direction}`} style={{ ['--p' as string]: `var(--p-${m.platform}, var(--accent))` }}>
                <MarkToggle message={{ id: m.message_id, marked: true }} />
                <button type="button" className="marked-open" title="Megnyitás az idővonalon"
                  onClick={() => focus({ message_id: m.message_id, ts: m.ts, person_id: m.person_id, person: m.person })}>
                  <span className="marked-head">
                    <span className="badge" aria-hidden="true">{PLATFORM_GLYPH[m.platform] ?? '?'}</span>
                    <strong>{m.sender || '—'}</strong>
                    <span className="muted">{m.ts !== null ? formatTs(m.ts) : ''} · {PLATFORM_LABEL[m.platform] ?? m.platform}{m.conversation ? ` · ${m.conversation}` : ''}</span>
                  </span>
                  <span className="marked-snippet">{m.snippet || '(üres üzenet vagy csak melléklet)'}</span>
                </button>
                {m.person_id !== null && <button type="button" className="link" onClick={() => openPerson(m.person_id as number, m.person)}>{m.person}</button>}
              </li>
            ))}
          </ol>
        </>
      )}
      {reporting && <ReportDialog personId={null} personName="megjelölt üzenetek" onClose={() => setReporting(false)} />}
    </section>
  );
}
