import { useEffect, useRef, useState } from 'react';
import { apiGet, apiPost, apiSend } from '../api';
import { formatTs } from '../format';
import { useStore } from '../store';
import { type ItemKind, useDraftLoaded, useReportDraft } from './AddToReport';
import { Modal, useAction } from './PeopleOps';

interface Section { key: string; on: boolean; title: string; text: string; context?: number }
interface Item { id: number; kind: ItemKind; ref: string; comment: string; label: string; detail: string; exists: boolean; added_at: number }
interface Draft { id: number; title: string; created_at: number; updated_at: number; sections: Section[]; items: Item[] }
interface CatalogEntry { key: string; title: string; on: boolean; about: string; text_only: boolean }
interface Drafts { drafts: { id: number; title: string; items: number; updated_at: number }[]; catalog: CatalogEntry[]; kinds: Record<ItemKind, string> }
interface Made { file: string; sha256: string; size: number; messages: number }

const KIND_ICON: Record<ItemKind, string> = { message: '💬', person: '👤', group: '👥', data: '🧾', event: '🗓', note: '📝', compare: '⚖', figure: '📊', heading: '§' };
const n = (v: number) => v.toLocaleString('hu-HU');

function move<T>(list: T[], i: number, by: number): T[] {
  const j = i + by;
  if (j < 0 || j >= list.length) return list;
  const out = [...list];
  [out[i], out[j]] = [out[j], out[i]];
  return out;
}

/** A text saved when the field is left (one audit entry per change, not per keystroke). */
function SavedText({ value, placeholder, rows = 3, onSave }: { value: string; placeholder: string; rows?: number; onSave(text: string): void }) {
  const [text, setText] = useState(value);
  useEffect(() => setText(value), [value]);
  return <textarea className="rb-text" rows={rows} value={text} placeholder={placeholder} onChange={(e) => setText(e.target.value)}
    onBlur={() => { if (text !== value) onSave(text); }} />;
}

function Items({ draft, kinds, reload }: { draft: Draft; kinds: Record<ItemKind, string>; reload(): Promise<void> }) {
  const { busy, error, run } = useAction();
  const [dragged, setDraggedState] = useState<number | null>(null);
  const draggedRef = useRef<number | null>(null);     // read in the drop handler: state there could still be the old value
  const setDragged = (id: number | null) => { draggedRef.current = id; setDraggedState(id); };
  const [over, setOver] = useState<number | null>(null);
  const [heading, setHeading] = useState('');
  const openPerson = useStore((s) => s.openPerson);
  const openConversation = useStore((s) => s.openConversation);
  if (!draft.items.length) {
    return <p className="muted">Még üres. A program bármely részén – üzenet részletei, személy adatlapja, csoport, kinyert vagy közös adat, kronológia,
      jegyzet, megjelölt üzenetek – a <strong>+ Jelentésbe</strong> gombbal adhatsz hozzá anyagot.</p>;
  }
  const reorder = (ids: number[]) => void run(async () => { await apiPost(`/report-drafts/${draft.id}/order`, { item_ids: ids }); await reload(); });
  const drop = (target: number) => {
    const dragged = draggedRef.current;
    if (dragged === null || dragged === target) return;
    const ids = draft.items.map((x) => x.id).filter((id) => id !== dragged);
    ids.splice(ids.indexOf(target) + (draft.items.findIndex((x) => x.id === dragged) < draft.items.findIndex((x) => x.id === target) ? 1 : 0), 0, dragged);
    setDragged(null);
    setOver(null);
    reorder(ids);
  };
  return (
    <>
      <ol className="rb-items">
        {draft.items.map((it, i) => (
          <li key={it.id} className={`${it.exists ? '' : 'gone'}${it.kind === 'heading' ? ' rb-heading' : ''}${over === it.id ? ' drop-here' : ''}${dragged === it.id ? ' dragging' : ''}`}
            draggable onDragStart={(e) => { setDragged(it.id); e.dataTransfer.effectAllowed = 'move'; }} onDragEnd={() => { setDragged(null); setOver(null); }}
            onDragOver={(e) => { if (draggedRef.current !== null) { e.preventDefault(); setOver(it.id); } }} onDrop={(e) => { e.preventDefault(); drop(it.id); }}>
            {it.kind === 'heading' ? (
              <div className="rb-item-head">
                <span className="rb-grip" aria-hidden="true" title="Húzással áthelyezhető">⠿</span>
                <SavedText value={it.comment} rows={1} placeholder="Alcím"
                  onSave={(comment) => comment.trim() && void run(async () => { await apiSend('PATCH', `/report-drafts/${draft.id}/items/${it.id}`, { comment }); await reload(); })} />
                <span className="rb-tools">
                  <button type="button" className="link" disabled={busy || i === 0} aria-label="Feljebb" onClick={() => reorder(move(draft.items, i, -1).map((x) => x.id))}>↑</button>
                  <button type="button" className="link" disabled={busy || i === draft.items.length - 1} aria-label="Lejjebb" onClick={() => reorder(move(draft.items, i, 1).map((x) => x.id))}>↓</button>
                  <button type="button" className="link" disabled={busy} aria-label="Az alcím törlése" title="Az alcím törlése"
                    onClick={() => void run(async () => { await apiSend('DELETE', `/report-drafts/${draft.id}/items/${it.id}`); await reload(); })}>✕</button>
                </span>
              </div>
            ) : <>
            <div className="rb-item-head">
              <span className="rb-grip" aria-hidden="true" title="Húzással áthelyezhető">⠿</span>
              <span className="rb-num">{draft.items.slice(0, i + 1).filter((x) => x.kind !== 'heading').length}.</span>
              <span className="rb-kind" title={kinds[it.kind]}>{KIND_ICON[it.kind]} {kinds[it.kind]}</span>
              {it.kind === 'person' ? <button type="button" className="link" onClick={() => openPerson(Number(it.ref), it.label)}>{it.label}</button>
                : it.kind === 'group' ? <button type="button" className="link" onClick={() => openConversation(Number(it.ref), it.label)}>{it.label}</button>
                  : <span className={it.kind === 'data' ? 'mono' : undefined}>{it.label}</span>}
              {it.detail && <span className="muted"> · {it.detail}</span>}
              {!it.exists && <span className="notice error"> azóta nincs meg (törölték vagy összevonták) – a jelentésben jelezve</span>}
              <span className="rb-tools">
                <button type="button" className="link" disabled={busy || i === 0} aria-label="Feljebb" onClick={() => reorder(move(draft.items, i, -1).map((x) => x.id))}>↑</button>
                <button type="button" className="link" disabled={busy || i === draft.items.length - 1} aria-label="Lejjebb" onClick={() => reorder(move(draft.items, i, 1).map((x) => x.id))}>↓</button>
                <button type="button" className="link" disabled={busy} aria-label="Eltávolítás a jelentésből" title="Eltávolítás a jelentésből"
                  onClick={() => void run(async () => { await apiSend('DELETE', `/report-drafts/${draft.id}/items/${it.id}`); await reload(); })}>✕</button>
              </span>
            </div>
            <SavedText value={it.comment} rows={2} placeholder="Megjegyzés ehhez a tételhez (a jelentésben „Vizsgálói megjegyzés” jelöléssel)"
              onSave={(comment) => void run(async () => { await apiSend('PATCH', `/report-drafts/${draft.id}/items/${it.id}`, { comment }); await reload(); })} />
            </>}
          </li>
        ))}
      </ol>
      <form className="rb-add-heading" onSubmit={(e) => {
        e.preventDefault();
        const text = heading.trim();
        if (!text) return;
        void run(async () => {
          await apiPost(`/report-drafts/${draft.id}/items`, { items: [{ kind: 'heading', ref: `h${Date.now()}`, comment: text }] });
          setHeading('');
          await reload();
        });
      }}>
        <input value={heading} maxLength={120} onChange={(e) => setHeading(e.target.value)} placeholder="Új alcím a tételek közé (pl. Pénzügyek)" aria-label="Új alcím" />
        <button type="submit" disabled={busy || !heading.trim()}>+ Alcím</button>
        <span className="muted">A végére kerül; húzással vagy a nyilakkal helyezhető a tételek közé.</span>
      </form>
      {error && <p className="notice error">{error}</p>}
    </>
  );
}

function Generate({ draft }: { draft: Draft }) {
  const [embed, setEmbed] = useState(false);
  const [made, setMade] = useState<Made | null>(null);
  const [preview, setPreview] = useState<string | null>(null);
  const { busy, error, run } = useAction();
  const setSection = useStore((s) => s.setSection);
  const bump = useStore((s) => s.bump);
  return (
    <div className="rb-generate">
      <label className="check-inline"><input type="checkbox" checked={embed} onChange={(e) => setEmbed(e.target.checked)} /> a kijelölt és megjelölt üzenetek képei, hangjai, videói beágyazva (nagyobb fájl)</label>
      <button type="button" className="primary" disabled={busy} onClick={() => void run(async () => {
        setMade(await apiPost<Made>(`/report-drafts/${draft.id}/generate`, { embed_media: embed }));
        bump();
      })}>{busy ? 'A jelentés készül…' : 'A jelentés elkészítése'}</button>
      <button type="button" disabled={busy} title="Így nézne ki most – nem ment fájlt, nem kerül az audit-naplóba" onClick={() => void run(async () => {
        setPreview((await apiPost<{ html: string }>(`/report-drafts/${draft.id}/preview`, { embed_media: embed })).html);
      })}>Előnézet</button>
      {preview !== null && (
        <Modal title={`Előnézet – ${draft.title}`} wide onClose={() => setPreview(null)}>
          <p className="muted">Így nézne ki a jelentés most. Ez nem jelentés: nincs elmentve, nincs ujjlenyomata, nem kerül az audit-naplóba.
            A nyomtatott (PDF) változatban a fejléc és a lábléc minden oldalon, oldalszámmal jelenik meg.</p>
          <iframe className="original-frame preview-frame" title="A jelentés előnézete" sandbox="" referrerPolicy="no-referrer" srcDoc={preview} />
        </Modal>
      )}
      {made && (
        <p className="notice">Elkészült: <span className="mono">{made.file}</span> ({n(Math.round(made.size / 1024))} KB). Az ujjlenyomata az audit-naplóba került.{' '}
          <button type="button" className="link" onClick={() => setSection('reports')}>Megnyitás, PDF, ellenőrzés a Jelentések között →</button></p>
      )}
      {error && <p className="notice error">{error}</p>}
    </div>
  );
}

/** One large report of the case: the program's chapters fill themselves when it is made; the picked material and the
 * investigator's own text go where they are put. */
export function ReportBuilderView() {
  useDraftLoaded();
  const draftId = useReportDraft((s) => s.draftId);
  const rev = useReportDraft((s) => s.rev);
  const changed = useReportDraft((s) => s.changed);
  const choose = useReportDraft((s) => s.choose);
  const setSection = useStore((s) => s.setSection);
  const [list, setList] = useState<Drafts | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [error, setError] = useState('');
  const [openText, setOpenText] = useState<Set<string>>(new Set());
  const { busy, error: actionError, run } = useAction();

  const reload = async () => {
    const l = await apiGet<Drafts>('/report-drafts');
    setList(l);
    const id = useReportDraft.getState().draftId;
    setDraft(id !== null && l.drafts.some((d) => d.id === id) ? await apiGet<Draft>(`/report-drafts/${id}`) : null);
  };
  useEffect(() => { reload().catch((e: unknown) => setError(e instanceof Error ? e.message : String(e))); }, [draftId, rev]); // eslint-disable-line react-hooks/exhaustive-deps

  const saveSections = (sections: Section[]) => void run(async () => {
    setDraft((d) => (d ? { ...d, sections } : d));
    await apiSend('PUT', `/report-drafts/${draft!.id}`, { sections });
    await changed();
  });
  if (error) return <p className="notice error">{error}</p>;
  if (!list) return <p className="notice">Betöltés…</p>;
  const about = Object.fromEntries(list.catalog.map((c) => [c.key, c]));
  const start = () => void run(async () => { const d = await apiPost<{ id: number }>('/report-drafts', {}); await choose(d.id); });

  return (
    <section className="panel-pad report-builder">
      <h2>Jelentésszerkesztő</h2>
      <p className="muted">
        Egy nagy, összefoglaló jelentés az ügyről. Az alapséma fejezetei (források, a feldolgozás menete folyamatábrával, statisztikák, személyek,
        csoportok, közös adatok, megjelölt üzenetek, kronológia, hitelesség) elkészítéskor maguktól töltődnek ki az ügy adataiból; a fejezetek ki-
        és bekapcsolhatók, átrendezhetők, mindegyik elé írhatsz saját szöveget, és saját fejezet is felvehető. A <strong>Kijelölt anyag</strong> fejezetbe
        a program bármely részéről a <strong>+ Jelentésbe</strong> gombbal kerül anyag. A fejléc és a lábléc a{' '}
        <button type="button" className="link" onClick={() => setSection('settings')}>Beállításokban</button> állítható. Az elkészült jelentés ugyanúgy hiteles
        HTML-fájl (ujjlenyomata az audit-naplóban), mint a többi, és PDF-be nyomtatható.
      </p>
      <div className="notes-tools">
        {list.drafts.length > 0 && (
          <label>Jelentés
            <select value={draft?.id ?? ''} onChange={(e) => void choose(Number(e.target.value))}>
              {list.drafts.map((d) => <option key={d.id} value={d.id}>{d.title} ({n(d.items)} tétel)</option>)}
            </select>
          </label>
        )}
        <button type="button" disabled={busy} onClick={start}>+ Új jelentés</button>
        {draft && <button type="button" className="link danger" disabled={busy} onClick={() => {
          if (!window.confirm(`Törlöd a(z) „${draft.title}” jelentéstervet? (Az elkészült jelentésfájlok megmaradnak.)`)) return;
          void run(async () => { await apiSend('DELETE', `/report-drafts/${draft.id}`); await changed(); });
        }}>A terv törlése</button>}
      </div>
      {actionError && <p className="notice error">{actionError}</p>}
      {!draft ? (
        <div className="notice">Még nincs jelentésterv ebben az ügyben. <button type="button" className="primary" disabled={busy} onClick={start}>Összefoglaló jelentés indítása az alapsémával</button></div>
      ) : (
        <>
          <label className="field rb-title">A jelentés címe
            <SavedText value={draft.title} rows={1} placeholder="Összefoglaló jelentés"
              onSave={(title) => void run(async () => { await apiSend('PUT', `/report-drafts/${draft.id}`, { title }); await changed(); })} />
          </label>
          <ol className="rb-sections">
            {draft.sections.map((s, i) => {
              const info = about[s.key];
              const custom = s.key.startsWith('custom-');
              const textOnly = custom || info?.text_only;
              const showText = textOnly || s.text !== '' || openText.has(s.key);
              const set = (patch: Partial<Section>) => saveSections(draft.sections.map((x) => (x.key === s.key ? { ...x, ...patch } : x)));
              return (
                <li key={s.key} className={s.on ? 'on' : 'off'}>
                  <div className="rb-section-head">
                    <label className="check-inline"><input type="checkbox" checked={s.on} disabled={busy} onChange={(e) => set({ on: e.target.checked })} /></label>
                    {custom ? <SavedText value={s.title} rows={1} placeholder="A fejezet címe" onSave={(title) => title.trim() && set({ title })} />
                      : <strong>{s.title}</strong>}
                    {s.key === 'items' && <span className="count">{n(draft.items.filter((x) => x.kind !== 'heading').length)}</span>}
                    <span className="rb-tools">
                      {!textOnly && !showText && <button type="button" className="link" onClick={() => setOpenText(new Set([...openText, s.key]))}>+ saját szöveg</button>}
                      <button type="button" className="link" disabled={busy || i === 0} aria-label="Feljebb" onClick={() => saveSections(move(draft.sections, i, -1))}>↑</button>
                      <button type="button" className="link" disabled={busy || i === draft.sections.length - 1} aria-label="Lejjebb" onClick={() => saveSections(move(draft.sections, i, 1))}>↓</button>
                      {custom && <button type="button" className="link" disabled={busy} aria-label="A fejezet törlése"
                        onClick={() => saveSections(draft.sections.filter((x) => x.key !== s.key))}>✕</button>}
                    </span>
                  </div>
                  {info && <p className="muted rb-about">{info.about}</p>}
                  {custom && <p className="muted rb-about">Saját fejezet: csak a szöveged (üresen kimarad).</p>}
                  {showText && s.on && (
                    <SavedText value={s.text} rows={textOnly ? 6 : 3}
                      placeholder={textOnly ? 'A fejezet szövege' : 'Saját szöveg a fejezet elejére (pl. értékelés, megállapítás) – a jelentésben jelölve'}
                      onSave={(text) => set({ text })} />
                  )}
                  {s.key === 'items' && s.on && (
                    <label className="field-inline rb-context">Az üzenetek környezete a jelentésben:
                      <select value={s.context ?? 0} disabled={busy} onChange={(e) => set({ context: Number(e.target.value) })}>
                        <option value={0}>nincs, csak a kijelölt üzenet</option>
                        <option value={2}>±2 üzenet</option>
                        <option value={5}>±5 üzenet</option>
                        <option value={10}>±10 üzenet</option>
                      </select>
                      <span className="muted">ugyanabból a beszélgetésből, halványabban; a kijelölt kiemelve</span>
                    </label>
                  )}
                  {s.key === 'items' && s.on && <Items draft={draft} kinds={list.kinds} reload={async () => { await reload(); await changed(); }} />}
                </li>
              );
            })}
          </ol>
          <button type="button" disabled={busy} onClick={() => {
            const used = draft.sections.filter((s) => s.key.startsWith('custom-')).map((s) => Number(s.key.slice(7)));
            const key = `custom-${Math.max(0, ...used) + 1}`;
            const at = draft.sections.findIndex((s) => s.key === 'summary');
            const sections = [...draft.sections];
            sections.splice(at < 0 ? sections.length : at, 0, { key, on: true, title: 'Saját fejezet', text: '' });
            saveSections(sections);
          }}>+ Saját fejezet</button>
          <p className="muted">Utoljára módosítva: {formatTs(draft.updated_at)}</p>
          <Generate draft={draft} />
        </>
      )}
    </section>
  );
}
