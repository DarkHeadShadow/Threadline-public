import { create } from 'zustand';
import { applyTheme, loadTheme, saveTheme } from './kit/themes';

export type Section = 'terms' | 'compare' | 'report-builder' | 'shared-ids' | 'groups' | 'unsent' | 'review' | 'speech' | 'ocr' | 'activity' | 'similar' | 'chronology' | 'images' | 'entities' | 'cases' | 'help' | 'changes' | 'network' | 'overview' | 'calls' | 'duplicates' | 'keywords' | 'marks' | 'persons' | 'timeline' | 'search' | 'sources' | 'import' | 'audit' | 'operations' | 'suggestions' | 'reports' | 'notes' | 'settings';
export interface Tab { id: string; kind: 'person' | 'search' | 'shared' | 'conversation'; title: string; personId?: number; personIds?: number[]; conversationId?: number; query?: string }

// Open tabs belong to a case (a person id means nothing in another case): they are kept under the case's key, which the
// server gives in /status. Until it is known nothing is saved, so one case can never overwrite another's tabs.
const LEGACY_TABS_KEY = 'threadline.tabs';          // before tabs were per case: adopted once by the first case opened
const LEGACY_CLAIMED = 'threadline.legacyClaimed';
let caseKey: string | null = null;
export const caseStorageKey = (name: string): string | null => (caseKey ? `threadline.${name}.${caseKey}` : null);

function parseTabs(text: string | null): Tab[] {
  try {
    const parsed: unknown = JSON.parse(text ?? '[]');
    return Array.isArray(parsed) ? parsed.filter((t): t is Tab => typeof t?.id === 'string' && typeof t?.title === 'string') : [];
  } catch {
    return [];
  }
}

function loadCaseTabs(): { tabs: Tab[]; active: string | null } {
  try {
    const key = caseStorageKey('tabs');
    if (!key) return { tabs: [], active: null };
    let saved = localStorage.getItem(key);
    if (saved === null && localStorage.getItem(LEGACY_CLAIMED) === null) {
      saved = localStorage.getItem(LEGACY_TABS_KEY);
      localStorage.setItem(LEGACY_CLAIMED, caseKey ?? '');
      localStorage.removeItem(LEGACY_TABS_KEY);
      const draft = localStorage.getItem('threadline.noteDraft');
      if (draft !== null) { localStorage.setItem(`threadline.noteDraft.${caseKey}`, draft); localStorage.removeItem('threadline.noteDraft'); }
      if (saved !== null) localStorage.setItem(key, saved);
    }
    const tabs = parseTabs(saved);
    const active = localStorage.getItem(caseStorageKey('activeTab') ?? '');
    return { tabs, active: tabs.some((t) => t.id === active) ? active : null };
  } catch {
    return { tabs: [], active: null };
  }
}

function saveTabs(tabs: Tab[]): void {
  try {
    const key = caseStorageKey('tabs');
    if (key) localStorage.setItem(key, JSON.stringify(tabs));
  } catch {
    // Storage may be blocked; tabs then simply do not survive a reload.
  }
}

function saveActive(id: string | null): void {
  try {
    const key = caseStorageKey('activeTab');
    if (key) { if (id) localStorage.setItem(key, id); else localStorage.removeItem(key); }
  } catch {
    // as above
  }
}

interface State {
  theme: string;
  section: Section;
  tabs: Tab[];
  activeTab: string | null;
  /** The open case's key (from /status): tabs, the active tab and the note draft are kept per case. */
  caseKey: string | null;
  setCaseKey(key: string): void;
  selectedMessageId: number | null;
  revision: number;
  bump(): void;
  /** Notes change without reloading the timeline: lists refetch on notesRevision, bubbles read the fresh counts here. */
  notesRevision: number;
  noteCounts: Record<number, number>;
  notesChanged(messageId: number | null, count?: number): void;
  retitleTab(personId: number, name: string): void;
  replaceTab(oldId: number, newId: number, name: string): void;
  setTheme(id: string): void;
  setSection(section: Section): void;
  openPerson(id: number, name: string): void;
  openSearch(query: string): void;
  /** Several people's timelines together, in one tab. */
  openShared(people: { id: number; name: string }[]): void;
  openConversation(id: number, title: string): void;
  /** The two persons the comparison page shows (from the person list, a profile, the shared data page). */
  comparePair: [number, number] | null;
  openCompare(a: number, b: number): void;
  /** The word the "Kifejezések időben" page shows. */
  termWord: string | null;
  openTerm(word: string): void;
  closeTab(id: string): void;
  activateTab(id: string): void;
  selectMessage(id: number | null): void;
  /** A request to show a message in its person's timeline (from a note link); PersonTimeline takes it. */
  pendingJump: { personId: number; messageId: number; ts: number; seq: number } | null;
  focusMessage(target: { message_id: number; ts: number | null; person_id: number | null; person: string }): void;
  takeJump(seq: number): void;
  /** The tag the notes page filters on; clicking a #tag anywhere opens the notes page with it. */
  noteTag: string | null;
  /** A new chronology event started elsewhere (a message's details): the chronology opens its editor with it. */
  chronologyDraft: { ts: number; message_ids: number[]; title?: string } | null;
  startChronology(draft: { ts: number; message_ids: number[]; title?: string }): void;
  takeChronologyDraft(): void;
  showNoteTag(tag: string | null): void;
  /** Marks changed in this session (message id -> marked); bubbles and the details read them, lists refetch on marksRevision. */
  marks: Record<number, boolean>;
  marksRevision: number;
  marksChanged(ids: number[], marked: boolean): void;
  /** A file whose occurrences the "Azonos fájlok" page shows on top (from the message details). */
  duplicateSha: string | null;
  showDuplicate(sha: string | null): void;
  /** J: open the note editor on the selected message; the editor watches this counter. */
  noteFocus: number;
  focusNoteEditor(): void;
  /** ?: the keyboard shortcuts dialog. */
  shortcutsOpen: boolean;
  setShortcutsOpen(open: boolean): void;
}

export const useStore = create<State>((set, get) => ({
  theme: applyTheme(loadTheme()),
  section: 'overview',
  tabs: [],
  caseKey: null,
  setCaseKey(key) {
    if (key === caseKey) return;
    caseKey = key;
    const { tabs, active } = loadCaseTabs();
    set({ caseKey: key, tabs, activeTab: active });
  },
  activeTab: null,
  selectedMessageId: null,
  revision: 0,
  notesRevision: 0,
  noteCounts: {},
  notesChanged: (messageId, count) => set({
    notesRevision: get().notesRevision + 1,
    noteCounts: messageId === null || count === undefined ? get().noteCounts : { ...get().noteCounts, [messageId]: count },
  }),
  bump: () => set({ revision: get().revision + 1 }),
  retitleTab(personId, name) {
    const tabs = get().tabs.map((t) => t.personId === personId ? { ...t, title: name } : t);
    saveTabs(tabs);
    set({ tabs, revision: get().revision + 1 });
  },
  replaceTab(oldId, newId, name) {
    const without = get().tabs.filter((t) => t.id !== `person:${oldId}`);
    const tabs = without.some((t) => t.id === `person:${newId}`) ? without : [...without, { id: `person:${newId}`, kind: 'person' as const, title: name, personId: newId }];
    saveTabs(tabs);
    set({ tabs, activeTab: `person:${newId}`, revision: get().revision + 1 });
  },
  setTheme(id) {
    saveTheme(applyTheme(id));
    set({ theme: id });
  },
  setSection: (section) => set({ section }),
  openPerson(id, name) {
    const tabId = `person:${id}`;
    const tabs = get().tabs.some((t) => t.id === tabId) ? get().tabs : [...get().tabs, { id: tabId, kind: 'person' as const, title: name, personId: id }];
    saveTabs(tabs);
    set({ tabs, activeTab: tabId, section: 'timeline', selectedMessageId: null });
  },
  openShared(people) {
    const ids = people.map((p) => p.id);
    const tabId = `shared:${[...ids].sort((a, b) => a - b).join(',')}`;
    const title = people.map((p) => p.name).join(' + ');
    const tabs = get().tabs.some((t) => t.id === tabId) ? get().tabs : [...get().tabs, { id: tabId, kind: 'shared' as const, title, personIds: ids }];
    saveTabs(tabs);
    set({ tabs, activeTab: tabId, section: 'timeline', selectedMessageId: null });
  },
  termWord: null,
  openTerm(word) {
    set({ termWord: word, section: 'terms' });
  },
  comparePair: null,
  openCompare(a, b) {
    set({ comparePair: [a, b], section: 'compare' });
  },
  openConversation(id, title) {
    const tabId = `conversation:${id}`;
    const tabs = get().tabs.some((t) => t.id === tabId) ? get().tabs : [...get().tabs, { id: tabId, kind: 'conversation' as const, title, conversationId: id }];
    saveTabs(tabs);
    set({ tabs, activeTab: tabId, section: 'timeline', selectedMessageId: null });
  },
  openSearch(query) {
    const tabId = `search:${query}`;
    const tabs = get().tabs.some((t) => t.id === tabId) ? get().tabs : [...get().tabs, { id: tabId, kind: 'search' as const, title: `„${query}”`, query }];
    saveTabs(tabs);
    set({ tabs, activeTab: tabId, section: 'search', selectedMessageId: null });
  },
  closeTab(id) {
    const tabs = get().tabs.filter((t) => t.id !== id);
    saveTabs(tabs);
    set({ tabs, activeTab: get().activeTab === id ? (tabs.at(-1)?.id ?? null) : get().activeTab });
  },
  activateTab: (id) => set({ activeTab: id, selectedMessageId: null }),
  selectMessage: (id) => set({ selectedMessageId: id }),
  pendingJump: null,
  focusMessage(target) {
    // No person (e.g. a group message nobody owns): the detail panel still shows it.
    if (target.person_id === null || target.ts === null) { set({ selectedMessageId: target.message_id }); return; }
    get().openPerson(target.person_id, target.person);
    set({
      selectedMessageId: target.message_id,
      pendingJump: { personId: target.person_id, messageId: target.message_id, ts: target.ts, seq: (get().pendingJump?.seq ?? 0) + 1 },
    });
  },
  noteTag: null,
  chronologyDraft: null,
  startChronology: (draft) => set({ chronologyDraft: draft, section: 'chronology' }),
  takeChronologyDraft: () => set({ chronologyDraft: null }),
  marks: {},
  duplicateSha: null,
  noteFocus: 0,
  focusNoteEditor: () => set({ noteFocus: get().noteFocus + 1 }),
  shortcutsOpen: false,
  setShortcutsOpen: (open) => set({ shortcutsOpen: open }),
  showDuplicate: (sha) => set(sha === null ? { duplicateSha: null } : { duplicateSha: sha, section: 'duplicates' }),
  marksRevision: 0,
  marksChanged: (ids, marked) => set({
    marks: { ...get().marks, ...Object.fromEntries(ids.map((i) => [i, marked])) },
    marksRevision: get().marksRevision + 1,
  }),
  showNoteTag: (tag) => set(tag === null ? { noteTag: null } : { noteTag: tag, section: 'notes' }),
  takeJump: (seq) => { if (get().pendingJump?.seq === seq) set({ pendingJump: null }); },
}));

// The active tab is remembered per case, whichever action changed it.
useStore.subscribe((state, previous) => { if (state.activeTab !== previous.activeTab) saveActive(state.activeTab); });
