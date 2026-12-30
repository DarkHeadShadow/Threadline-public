import { useState } from 'react';
import { apiGet, apiPost } from '../api';
import { formatTs } from '../format';
import { useAction } from './PeopleOps';

export type ReviewKind = 'image' | 'audio';
export type ReviewStatus = '' | 'checked' | 'corrected';
export interface ReviewState { text: string; machine_text: string; review_status: ReviewStatus; reviewed_by: string; reviewed_at: number | null }
interface Step { id: number; action: string; status: ReviewStatus; text: string; previous_text: string; machine_text: string; reviewed_by: string; created_at: number }

export const REVIEW_LABEL: Record<ReviewStatus, string> = { '': 'gépi, nem ellenőrzött', checked: 'ellenőrzött', corrected: 'javított' };
const SIGN: Record<ReviewStatus, string> = { '': '⚙', checked: '✓', corrected: '✎' };
const ACTION_LABEL: Record<string, string> = { check: 'ellenőrizve, helyes', correct: 'javítva', revert: 'visszaállítva a gépire' };
const FILE: Record<ReviewKind, string> = { image: 'a képpel', audio: 'a felvétellel' };

/** The review state as a small label: never colour alone, a sign and a word. */
export function ReviewBadge({ status, by, at }: { status: ReviewStatus; by?: string; at?: number | null }) {
  return (
    <span className={`review-badge ${status || 'machine'}`} title={status && at ? `${by || 'a vizsgáló'}, ${formatTs(at)}` : 'Gépi szöveg: a fájl a mérvadó'}>
      <span aria-hidden="true">{SIGN[status]}</span> {REVIEW_LABEL[status]}
    </span>
  );
}

/** Check a machine-read text against the file, or correct it. The machine text is kept; every step is logged. */
export function ReviewPanel({ kind, sha, initial, onChange }: {
  kind: ReviewKind; sha: string; initial: Partial<ReviewState> & { text: string; review_status: ReviewStatus }; onChange?(state: ReviewState): void;
}) {
  // a voice message shows its machine transcript with the timestamps already (Speech.tsx), an image's is shown here
  const showMachine = kind === 'image';
  const [state, setState] = useState<Partial<ReviewState> & { text: string; review_status: ReviewStatus }>(initial);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState('');
  const [steps, setSteps] = useState<Step[] | null>(null);
  const { busy, error, run } = useAction();
  const act = (action: 'check' | 'correct' | 'revert', text?: string) => void run(async () => {
    const next = await apiPost<ReviewState>(`/read-text/${kind}/${sha}/review`, { action, text });
    if (!next) return;
    setState(next);
    setEditing(false);
    setSteps(null);
    onChange?.(next);
  });
  const showHistory = () => void run(async () => {
    const h = await apiGet<{ state: ReviewState; steps: Step[] }>(`/read-text/${kind}/${sha}/history`);
    setState(h.state);
    setSteps(h.steps);
  });
  const status = state.review_status;
  return (
    <div className="review-panel">
      <div className="review-row">
        <ReviewBadge status={status} by={state.reviewed_by} at={state.reviewed_at} />
        {status && state.reviewed_at ? <span className="muted">{state.reviewed_by || 'a vizsgáló'} · {formatTs(state.reviewed_at)}</span> : null}
        {!editing && <>
          {status === '' && <button type="button" disabled={busy} title={`A szöveget összevetettem ${FILE[kind]}, helyes`} onClick={() => act('check')}>✓ Ellenőriztem, helyes</button>}
          <button type="button" disabled={busy} onClick={() => { setDraft(state.text); setEditing(true); }}>✎ {status === 'corrected' ? 'Javítás módosítása' : 'Javítás'}</button>
          {status && <button type="button" className="link" disabled={busy}
            onClick={() => { if (status !== 'corrected' || window.confirm('Visszaállítod a gépi szöveget? A javítás az előzményekben megmarad.')) act('revert'); }}>
            {status === 'corrected' ? 'Vissza a gépi szövegre' : 'Ellenőrzés visszavonása'}</button>}
          <button type="button" className="link" disabled={busy} onClick={() => (steps ? setSteps(null) : showHistory())}>{steps ? 'Előzmények elrejtése' : 'Előzmények'}</button>
        </>}
      </div>
      {editing && (
        <form className="review-edit" onSubmit={(e) => { e.preventDefault(); act('correct', draft); }}>
          <label className="muted" htmlFor={`review-${sha}`}>A helyes szöveg ({FILE[kind]} összevetve). A gépi szöveg megmarad, a javítás naplózott.</label>
          <textarea id={`review-${sha}`} value={draft} rows={Math.min(12, Math.max(3, draft.split('\n').length + 1))} onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter' && e.ctrlKey) { e.preventDefault(); act('correct', draft); } if (e.key === 'Escape') setEditing(false); }} autoFocus />
          <div className="review-row">
            <button type="submit" className="primary" disabled={busy}>Mentés</button>
            <button type="button" disabled={busy} onClick={() => setEditing(false)}>Mégse</button>
            <span className="muted">Ctrl+Enter: mentés · Esc: mégse</span>
          </div>
        </form>
      )}
      {showMachine && status === 'corrected' && state.machine_text !== undefined && (
        <details className="review-machine"><summary>A gépi szöveg</summary><pre>{state.machine_text || '(üres)'}</pre></details>
      )}
      {error && <p className="notice error" role="alert">{error}</p>}
      {steps && (
        <ol className="review-history">
          {steps.length === 0 && <li className="muted">Még nem volt ellenőrzés.</li>}
          {steps.map((x) => (
            <li key={x.id}>
              <span className="muted">{formatTs(x.created_at)}</span> <strong>{ACTION_LABEL[x.action] ?? x.action}</strong>
              {x.reviewed_by && <span className="muted"> · {x.reviewed_by}</span>}
              {x.action === 'correct' && x.text !== x.previous_text && <div className="review-diff"><del>{x.previous_text}</del><ins>{x.text}</ins></div>}
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}

/** The filter of the lists: every text, or by review state; the counts from the page's overview. */
export function ReviewFilter({ value, counts, onChange }: {
  value: string; counts?: Record<ReviewStatus, number>; onChange(value: string): void;
}) {
  const c = counts ?? { '': 0, checked: 0, corrected: 0 };
  const options: [string, string][] = [
    ['', 'Mind'], ['unchecked', `Nem ellenőrzött (${c[''].toLocaleString('hu-HU')})`],
    ['checked', `Ellenőrzött (${c.checked.toLocaleString('hu-HU')})`], ['corrected', `Javított (${c.corrected.toLocaleString('hu-HU')})`],
  ];
  return (
    <label className="review-filter">Ellenőrzés
      <select value={value} onChange={(e) => onChange(e.target.value)}>
        {options.map(([v, label]) => <option key={v} value={v}>{label}</option>)}
      </select>
    </label>
  );
}
