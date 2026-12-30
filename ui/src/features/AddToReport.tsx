import { useEffect, useState } from 'react';
import { type Who, whoParams } from './who';
import { create } from 'zustand';
import { apiGet, apiPost } from '../api';
import { caseStorageKey, useStore } from '../store';

export type ItemKind = 'message' | 'person' | 'group' | 'data' | 'event' | 'note' | 'compare' | 'figure' | 'heading';

export { figureRef } from './figureRef';
export interface ItemRef { kind: ItemKind; ref: string }
interface DraftSummary { id: number; title: string; items: number; updated_at: number }
interface DraftItems { id: number; title: string; items: { kind: ItemKind; ref: string }[] }

const keyOf = (i: ItemRef) => `${i.kind}:${i.ref}`;
let creating: Promise<number> | null = null;   // the draft being started by the first "+ Jelentésbe"

interface ReportDraftState {
  /** The report being built that "+ Jelentésbe" adds to (kept per case); null until one exists. */
  draftId: number | null;
  title: string;
  keys: Set<string>;
  /** Bumped on every change: the builder page reloads on it. */
  rev: number;
  loadedFor: string | null;
  load(): Promise<void>;
  choose(id: number): Promise<void>;
  add(items: ItemRef[]): Promise<number>;
  changed(): Promise<void>;
}

const remembered = () => { const k = caseStorageKey('reportDraft'); return k ? Number(localStorage.getItem(k)) || null : null; };
const remember = (id: number | null) => { const k = caseStorageKey('reportDraft'); if (k) { if (id) localStorage.setItem(k, String(id)); else localStorage.removeItem(k); } };

export const useReportDraft = create<ReportDraftState>((set, get) => ({
  draftId: null, title: '', keys: new Set(), rev: 0, loadedFor: null,
  async load() {
    const { drafts } = await apiGet<{ drafts: DraftSummary[] }>('/report-drafts');
    const wanted = remembered();
    const pick = drafts.find((d) => d.id === wanted) ?? drafts[0] ?? null;
    if (!pick) { remember(null); set({ draftId: null, title: '', keys: new Set(), loadedFor: useStore.getState().caseKey }); return; }
    const d = await apiGet<DraftItems>(`/report-drafts/${pick.id}`);
    remember(d.id);
    set({ draftId: d.id, title: d.title, keys: new Set(d.items.map(keyOf)), loadedFor: useStore.getState().caseKey });
  },
  async choose(id) {
    remember(id);
    await get().load();
    set({ rev: get().rev + 1 });
  },
  async add(items) {
    let id = get().draftId;
    if (id === null) {                                   // the first pick starts the report – once, however fast the clicks come
      creating ??= apiPost<{ id: number }>('/report-drafts', {}).then((made) => { remember(made.id); set({ draftId: made.id }); return made.id; })
        .finally(() => { creating = null; });
      id = await creating;
    }
    const { added } = await apiPost<{ added: number }>(`/report-drafts/${id}/items`, { items });
    await get().load();
    set({ rev: get().rev + 1 });
    return added;
  },
  async changed() {
    await get().load();
    set({ rev: get().rev + 1 });
  },
}));

/** Loads the active report once per case (the button needs to know what is in it already). */
export function useDraftLoaded() {
  const caseKey = useStore((s) => s.caseKey);
  const loadedFor = useReportDraft((s) => s.loadedFor);
  useEffect(() => {
    if (!caseKey || loadedFor === caseKey) return;
    useReportDraft.setState({ loadedFor: caseKey });      // once per case: the request fills it
    void useReportDraft.getState().load().catch(() => useReportDraft.setState({ loadedFor: null }));
  }, [caseKey, loadedFor]);
}

/** The marked messages of a timeline view (its filters too) into the report: mark, then all of them in one go. */
export function MarkedToReport({ who, filter }: { who: Who; filter: { platforms: string[]; direction: string; attachmentsOnly: boolean } }) {
  const marksRevision = useStore((s) => s.marksRevision);
  const [ids, setIds] = useState<{ ids: number[]; more: boolean } | null>(null);
  const key = JSON.stringify([who, filter.platforms, filter.direction, filter.attachmentsOnly, marksRevision]);
  useEffect(() => {
    const controller = new AbortController();
    apiGet<{ ids: number[]; more: boolean }>('/marks/ids', {
      ...whoParams(who), platform: filter.platforms, direction: filter.direction || undefined, attachments_only: filter.attachmentsOnly ? 'true' : undefined,
    }, controller.signal).then(setIds).catch(() => setIds(null));
    return () => controller.abort();
  }, [key]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!ids || !ids.ids.length) return null;
  return <AddToReport label={`★ A megjelöltek a jelentésbe${ids.more ? ' (az első 1000)' : ''}`} items={ids.ids.map((id) => ({ kind: 'message' as const, ref: String(id) }))} />;
}

/** "+ Jelentésbe": puts this into the report being built ("Kijelölt anyag"); ✓ when it is in already. */
export function AddToReport({ items, label = 'Jelentésbe', compact = false }: { items: ItemRef[]; label?: string; compact?: boolean }) {
  useDraftLoaded();
  const keys = useReportDraft((s) => s.keys);
  const title = useReportDraft((s) => s.title);
  const add = useReportDraft((s) => s.add);
  const setSection = useStore((s) => s.setSection);
  const inside = items.length > 0 && items.every((i) => keys.has(keyOf(i)));
  if (inside) {
    return (
      <button type="button" className={`link add-report in${compact ? ' compact' : ''}`} title={`Benne van: ${title} – a Jelentésszerkesztő megnyitása`}
        onClick={(e) => { e.stopPropagation(); setSection('report-builder'); }}>✓ {compact ? '' : 'A jelentésben'}</button>
    );
  }
  return (
    <button type="button" className={`link add-report${compact ? ' compact' : ''}`} disabled={!items.length}
      title={title ? `Hozzáadás ehhez: ${title} (Kijelölt anyag)` : 'Új összefoglaló jelentés indul vele (Jelentésszerkesztő)'}
      onClick={(e) => { e.stopPropagation(); void add(items).catch((err: unknown) => window.alert(err instanceof Error ? err.message : String(err))); }}>
      + {compact ? '' : label}{items.length > 1 ? ` (${items.length.toLocaleString('hu-HU')})` : ''}
    </button>
  );
}
