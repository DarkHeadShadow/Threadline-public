import { type ReactNode, useEffect, useState } from 'react';
import { apiSend } from '../api';
import { useStore } from '../store';
import { useAction } from './PeopleOps';
import { useApi } from './Views';

type Part = 'left' | 'center' | 'right';
interface Layout { organization: string; header: Record<Part, string>; footer: Record<Part, string> }
interface LayoutState { program: Layout; case: Layout | null; fields: string[]; unknown: string[]; sample: Record<string, string> }

const PARTS: [Part, string][] = [['left', 'bal'], ['center', 'közép'], ['right', 'jobb']];
const FIELD_HELP: Record<string, string> = {
  szervezet: 'a szervezet neve (fent)', ügy: 'az ügy megnevezése', ügyszám: 'az ügyszám', készítő: 'a vizsgálatot készítő', szerep: 'vizsgáló / elemző',
  jelentés: 'a jelentés címe', dátum: 'a készítés napja', oldal: 'az oldal száma (PDF)', oldalak: 'az oldalak száma (PDF)',
};

/** The parts with the fields filled in, as a report would show them (page numbers as "3 / 12"). */
function fill(text: string, sample: Record<string, string>): string {
  return text.replace(/\{([^{}]+)\}/g, (all, name: string) => (name === 'oldal' ? '3' : name === 'oldalak' ? '12' : sample[name] ?? all));
}

function Editor({ value, sample, onSave, busy }: { value: Layout; sample: Record<string, string>; onSave(l: Layout): void; busy: boolean }) {
  const [draft, setDraft] = useState(value);
  useEffect(() => setDraft(value), [value]);
  const filled = { ...sample, szervezet: draft.organization };
  const part = (where: 'header' | 'footer', p: Part, v: string) => setDraft({ ...draft, [where]: { ...draft[where], [p]: v } });
  const dirty = JSON.stringify(draft) !== JSON.stringify(value);
  return (
    <div className="rl-editor">
      <label className="field">Szervezet <input value={draft.organization} maxLength={200} placeholder="pl. a hivatal, osztály neve"
        onChange={(e) => setDraft({ ...draft, organization: e.target.value })} /></label>
      {(['header', 'footer'] as const).map((where) => (
        <fieldset key={where} className="rl-parts">
          <legend>{where === 'header' ? 'Fejléc' : 'Lábléc'}</legend>
          {PARTS.map(([p, label]) => (
            <label key={p} className="field">{label} <input value={draft[where][p]} maxLength={200} onChange={(e) => part(where, p, e.target.value)} /></label>
          ))}
        </fieldset>
      ))}
      <div className="rl-preview" aria-label="Előnézet">
        <div className="rl-line">{PARTS.map(([p]) => <span key={p}>{fill(draft.header[p], filled)}</span>)}</div>
        <div className="rl-page muted">… a jelentés oldala …</div>
        <div className="rl-line">{PARTS.map(([p]) => <span key={p}>{fill(draft.footer[p], filled)}</span>)}</div>
      </div>
      <button type="button" className="primary" disabled={busy || !dirty} onClick={() => onSave(draft)}>Mentés</button>
    </div>
  );
}

/** Settings: the reports' header and footer – the program's own, and this case's when it needs another. */
export function ReportLayoutPanel() {
  const { data, error } = useApi<LayoutState>('/report-layout');
  const [state, setState] = useState<LayoutState | null>(null);
  const { busy, error: saveError, run } = useAction();
  const bump = useStore((s) => s.bump);
  useEffect(() => { if (data) setState(data); }, [data]);
  if (error) return <p className="notice error">{error}</p>;
  if (!state) return null;
  const save = (path: string, body: unknown) => void run(async () => { setState(await apiSend<LayoutState>('PUT', path, body)); bump(); });
  return (
    <section className="settings-block report-layout">
      <h3>Jelentések fejléce és lábléce</h3>
      <p className="muted">
        A jelentésszerkesztő jelentéseinek minden nyomtatott (PDF) oldalán megjelenik; a képernyőn a jelentés elején és végén. Mezők kapcsos
        zárójelben: {state.fields.map((f) => <code key={f} title={FIELD_HELP[f]}>{`{${f}}`}</code>).reduce<ReactNode[]>((a, c) => (a.length ? [...a, ' ', c] : [c]), [])}.
        Az ügyszám, a megnevezés és a készítő az <em>Ügyek → Ez az ügy</em> adataiból jön.
      </p>
      {state.unknown.length > 0 && <p className="notice error">Ismeretlen mező: {state.unknown.map((f) => `{${f}}`).join(', ')} – így, változatlanul kerülne a jelentésbe.</p>}
      <h4>A program beállítása (minden ügyhöz)</h4>
      <Editor value={state.program} sample={state.sample} busy={busy} onSave={(l) => save('/report-layout', l)} />
      <h4>Ennél az ügynél</h4>
      <label className="check-inline">
        <input type="checkbox" checked={state.case !== null} disabled={busy}
          onChange={(e) => save('/report-layout/case', { layout: e.target.checked ? state.program : null })} />
        {' '}eltérő fejléc és lábléc ebben az ügyben (az ügyben tárolva, naplózva)
      </label>
      {state.case !== null && <Editor value={state.case} sample={state.sample} busy={busy} onSave={(l) => save('/report-layout/case', { layout: l })} />}
      {saveError && <p className="notice error">{saveError}</p>}
    </section>
  );
}
