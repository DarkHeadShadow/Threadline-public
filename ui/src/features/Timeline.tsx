import { useVirtualizer } from '@tanstack/react-virtual';
import { AddToReport, MarkedToReport, useReportDraft } from './AddToReport';
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { apiGet, type Message, type TimelineFacets, type TimelinePage } from '../api';
import { AttachmentChip, AttachmentLightbox } from './Attachments';
import { ReactionSummary } from './Reactions';
import { budapestDayStart, dayKey, formatDay, formatTime, PLATFORM_GLYPH, PLATFORM_LABEL } from '../format';
import { useStore } from '../store';
import { StatsView } from './Stats';
import { PersonNotes } from './Notes';
import { MediaGallery } from './Media';
import { ReportDialog } from './Reports';
import { useApi } from './Views';
import { isConversation, whoParams, type Who } from './who';
import { CallsView } from './Calls';
import { MarkToggle, setMarked } from './Marks';
import { ExportMenu } from './Export';
import { PersonProfile } from './Profile';

const PAGE = 100;

export function MessageBubble({ message, onSelect, selected, showConversation = false }: { message: Message; onSelect(): void; selected: boolean; showConversation?: boolean }) {
  const system = message.direction === 'system';
  const [lightbox, setLightbox] = useState<number | null>(null);
  const shown = message.attachments.filter((a) => a.name !== 'eredeti.html');
  const notes = useStore((s) => s.noteCounts[message.id]) ?? message.notes ?? 0;
  // Message text is always rendered as a React text node: never as HTML.
  return (
    <div className={`msg-row ${message.direction}`}>
      {!system && <MarkToggle message={message} />}
      {!system && <AddToReport compact items={[{ kind: 'message', ref: String(message.id) }]} />}
      <button type="button" className={`msg ${selected ? 'selected' : ''}`} style={{ ['--p' as string]: `var(--p-${message.platform}, var(--accent))` }} onClick={onSelect}>
        {!system && <span className="msg-sender">{message.sender}</span>}
        {message.subject && <span className="msg-subject">{message.subject}</span>}
        <span className="msg-body">{message.body}</span>
        {shown.length > 0 && (
          <span className="msg-atts">
            {shown.map((a, i) => <AttachmentChip key={a.id} attachment={a} onOpen={() => setLightbox(i)} />)}
          </span>
        )}
        <ReactionSummary reactions={message.reactions ?? []} />
        <span className="msg-meta">
          <span className="badge" title={PLATFORM_LABEL[message.platform] ?? message.platform}>{PLATFORM_GLYPH[message.platform] ?? '?'}</span>
          {PLATFORM_LABEL[message.platform] ?? message.platform} · {formatTime(message.ts)}
          {showConversation && message.conversation && <span className="msg-conv" title="Beszélgetés">· {message.conversation}</span>}
          {notes > 0 && <span className="msg-note" title={`${notes} vizsgálói jegyzet`}>📝{notes > 1 ? ` ${notes}` : ''}</span>}
        </span>
      </button>
      {lightbox !== null && <AttachmentLightbox items={shown} start={lightbox} onClose={() => setLightbox(null)} />}
    </div>
  );
}

export interface TimelineFilter { platforms: string[]; direction: '' | 'in' | 'out'; attachmentsOnly: boolean; markedOnly?: boolean }
export const NO_FILTER: TimelineFilter = { platforms: [], direction: '', attachmentsOnly: false, markedOnly: false };
/** Where to show the timeline: the newest end, the oldest end, or the first message at/after a moment (UTC ms). */
export interface JumpTarget { to: 'end' | 'start' | number; seq: number }

const FROM_START = '0,0';
const atOrAfter = (ts: number): string => `${ts - 1},9999999999999`; // keyset cursor: every message with ts >= the moment

export function Timeline({ personId, filter = NO_FILTER, jump }: { personId: Who; filter?: TimelineFilter; jump?: JumpTarget }) {
  const whoKey = JSON.stringify(personId);
  const shared = Array.isArray(personId);
  const [items, setItems] = useState<Message[]>([]); // ascending by time
  const [older, setOlder] = useState<string | null>(null);   // cursor of the page before items[0]
  const [newer, setNewer] = useState<string | null>(null);   // cursor of the page after the last item (after a jump)
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const scroller = useRef<HTMLDivElement>(null);
  const pendingPrepend = useRef(0);
  const anchor = useRef<'end' | 'start' | null>('end');
  const request = useRef(0); // only the newest request may change the list: filters can change while one is in flight
  const selected = useStore((s) => s.selectedMessageId);
  const selectMessage = useStore((s) => s.selectMessage);
  const revision = useStore((s) => s.revision); // a merge, split or undo changes whose messages these are
  const filterKey = JSON.stringify(filter);
  const marks = useStore((s) => s.marks);
  const focusNoteEditor = useStore((s) => s.focusNoteEditor);
  const keyRef = useRef<(e: KeyboardEvent) => void>(() => undefined);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => keyRef.current(e);
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  const fetchPage = useCallback(async (cursor: { before?: string; after?: string }): Promise<TimelinePage | null> => {
    const id = ++request.current;
    const f = JSON.parse(filterKey) as TimelineFilter;
    setLoading(true);
    try {
      const page = await apiGet<TimelinePage>('/timeline', {
        ...whoParams(JSON.parse(whoKey) as Who), platform: f.platforms, direction: f.direction || undefined,
        attachments_only: f.attachmentsOnly || undefined, marked_only: f.markedOnly || undefined, limit: PAGE, ...cursor,
      });
      return id === request.current ? page : null;
    } catch (e) {
      if (id === request.current) setError(e instanceof Error ? e.message : String(e));
      return null;
    } finally {
      if (id === request.current) setLoading(false);
    }
  }, [whoKey, filterKey]);

  const showLatest = useCallback(async (message = '') => {
    const page = await fetchPage({});
    if (!page) return;
    anchor.current = 'end';
    setItems([...page.items].reverse());
    setOlder(page.next_before);
    setNewer(null);
    setNotice(message);
  }, [fetchPage]);

  const showFrom = useCallback(async (after: string) => {
    const page = await fetchPage({ after });
    if (!page) return;
    if (!page.items.length) {
      void showLatest('A választott időpont után nincs üzenet; a legutolsók látszanak.');
      return;
    }
    anchor.current = 'start';
    setItems(page.items);
    setOlder(after === FROM_START ? null : `${page.items[0].ts},${page.items[0].id}`);
    setNewer(page.next_after ?? null);
    setNotice('');
  }, [fetchPage, showLatest]);

  const loadOlder = async () => {
    if (!older) return;
    const page = await fetchPage({ before: older });
    if (!page) return;
    const rows = [...page.items].reverse();
    pendingPrepend.current = rows.length;
    setItems((current) => [...rows, ...current]);
    setOlder(page.next_before);
  };

  const loadNewer = async () => {
    if (!newer) return;
    const page = await fetchPage({ after: newer });
    if (!page) return;
    setItems((current) => [...current, ...page.items]);
    setNewer(page.next_after ?? null);
  };

  // A new person, new filters or a person operation: start again at the newest end.
  useEffect(() => {
    setItems([]); setOlder(null); setNewer(null); setError(''); setNotice('');
    void showLatest();
  }, [showLatest, revision]);

  // Only a new jump request (seq) moves the view.
  useEffect(() => {
    if (!jump) return;
    if (jump.to === 'end') void showLatest();
    else void showFrom(jump.to === 'start' ? FROM_START : atOrAfter(jump.to));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [jump?.seq]);

  const virtualizer = useVirtualizer({
    count: items.length,
    getScrollElement: () => scroller.current,
    estimateSize: () => 76,
    overscan: 10,
    getItemKey: (index) => items[index]?.id ?? index,
  });

  // After a load show the requested end; when older messages are added above, keep the reader's place.
  useLayoutEffect(() => {
    if (!items.length) return;
    if (anchor.current === 'end') virtualizer.scrollToIndex(items.length - 1, { align: 'end' });
    else if (anchor.current === 'start') virtualizer.scrollToIndex(0, { align: 'start' });
    else if (pendingPrepend.current) virtualizer.scrollToIndex(pendingPrepend.current, { align: 'start' });
    anchor.current = null;
    pendingPrepend.current = 0;
  }, [items, virtualizer]);

  /** Moves the selection to a message: in the loaded list it scrolls there, else the timeline reloads from its time. */
  const reveal = (message: Message) => {
    const index = items.findIndex((m) => m.id === message.id);
    selectMessage(message.id);
    if (index >= 0) virtualizer.scrollToIndex(index, { align: 'auto' });
    else void showFrom(atOrAfter(message.ts));
  };

  /** The next / previous marked message of this view (under its filters), wherever it is in time. */
  const toMarked = async (forward: boolean) => {
    const current = items.find((m) => m.id === selected) ?? (forward ? null : items[items.length - 1]);
    const f = JSON.parse(filterKey) as TimelineFilter;
    const cursor = current ? `${current.ts},${current.id}` : FROM_START;
    try {
      const page = await apiGet<TimelinePage>('/timeline', {
        ...whoParams(JSON.parse(whoKey) as Who), platform: f.platforms, direction: f.direction || undefined,
        attachments_only: f.attachmentsOnly || undefined, marked_only: true, limit: 1,
        ...(forward ? { after: cursor } : current ? { before: cursor } : {}),
      });
      const target = page.items[0];
      if (target && target.id !== current?.id) { setNotice(''); reveal(target); }
      else setNotice(forward ? 'Nincs több megjelölt üzenet ezután.' : 'Nincs korábbi megjelölt üzenet.');
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  keyRef.current = (e: KeyboardEvent) => {
    if (e.ctrlKey || e.altKey || e.metaKey) return;
    const target = e.target;
    if (target instanceof Element && target.closest('input, textarea, select, [contenteditable="true"], dialog')) return;
    if (document.querySelector('dialog[open]')) return;
    const index = items.findIndex((m) => m.id === selected);
    const key = e.key;
    if (key === 'ArrowDown' || key === 'ArrowUp') {
      if (!items.length) return;
      e.preventDefault();
      const next = index < 0 ? items.length - 1 : key === 'ArrowDown' ? index + 1 : index - 1;
      if (next < 0) { if (older) void loadOlder(); return; }
      if (next >= items.length) { if (newer) void loadNewer(); return; }
      reveal(items[next]);
    } else if (key === 'n' || key === 'N') {
      e.preventDefault();
      void toMarked(!e.shiftKey);
    } else if ((key === 'm' || key === 'M') && index >= 0) {
      const message = items[index];
      if (message.direction === 'system') return;
      e.preventDefault();
      void setMarked([message.id], !(marks[message.id] ?? message.marked ?? false)).catch(() => undefined);
    } else if ((key === 'r' || key === 'R') && index >= 0) {
      const message = items[index];
      if (message.direction === 'system') return;
      e.preventDefault();
      void useReportDraft.getState().add([{ kind: 'message', ref: String(message.id) }]).catch(() => undefined);
    } else if ((key === 'j' || key === 'J') && index >= 0) {
      e.preventDefault();
      focusNoteEditor();
    } else if (key === 'Escape' && selected !== null) {
      selectMessage(null);
    }
  };

  const onScroll = () => {
    const el = scroller.current;
    if (!el || loading) return;
    if (el.scrollTop < 300 && older) void loadOlder();
    else if (el.scrollHeight - el.scrollTop - el.clientHeight < 300 && newer) void loadNewer();
  };

  if (error) return <p className="notice error" role="alert">{error}</p>;
  if (!items.length && !loading) return <p className="notice">Nincs a szűrőknek megfelelő üzenet.</p>;
  return (
    <div className="timeline" ref={scroller} onScroll={onScroll}>
      {notice && <div className="more-hint">{notice}</div>}
      {older && <div className="more-hint">{loading ? 'Betöltés…' : 'Görgess feljebb a régebbi üzenetekhez'}</div>}
      <div style={{ height: virtualizer.getTotalSize(), position: 'relative' }}>
        {virtualizer.getVirtualItems().map((row) => {
          const message = items[row.index];
          const newDay = row.index === 0 || dayKey(items[row.index - 1].ts) !== dayKey(message.ts);
          return (
            <div key={row.key} data-index={row.index} ref={virtualizer.measureElement} className="vrow" style={{ transform: `translateY(${row.start}px)` }}>
              {newDay && <div className="day">{formatDay(message.ts)}</div>}
              <MessageBubble message={message} showConversation={shared} selected={selected === message.id} onSelect={() => selectMessage(message.id)} />
            </div>
          );
        })}
      </div>
      {newer && <div className="more-hint">{loading ? 'Betöltés…' : 'Görgess lejjebb az újabb üzenetekhez'}</div>}
    </div>
  );
}

/** The person view's timeline with its filter bar: channels with counts, direction, attachments only, jump to a date. */
export function PersonTimeline({ personId, personName = '' }: { personId: Who; personName?: string }) {
  const shared = typeof personId !== 'number';
  const conversation = isConversation(personId);       // a group chat: timeline, media, statistics (no calls, notes, report)
  const setShortcutsOpen = useStore((s) => s.setShortcutsOpen);
  const [filter, setFilter] = useState<TimelineFilter>(NO_FILTER);
  const marksRevision = useStore((s) => s.marksRevision);
  const [reporting, setReporting] = useState(false);
  const [mode, setMode] = useState<'timeline' | 'media' | 'stats' | 'calls' | 'notes' | 'profile'>('timeline');
  const selectMessage = useStore((s) => s.selectMessage);
  const [jump, setJump] = useState<JumpTarget | undefined>(undefined);
  const [day, setDay] = useState('');
  const { data: facets } = useApi<TimelineFacets>('/timeline/facets', {
    ...whoParams(personId), direction: filter.direction || undefined, attachments_only: filter.attachmentsOnly ? 'true' : undefined,
    marked_only: filter.markedOnly ? 'true' : undefined, r: filter.markedOnly ? marksRevision : 0,
  });
  const go = (to: JumpTarget['to']) => setJump((j) => ({ to, seq: (j?.seq ?? 0) + 1 }));
  // A note link asked to show a message of this person: the timeline, unfiltered (the message must be in it), at the message.
  const pendingJump = useStore((s) => s.pendingJump);
  const takeJump = useStore((s) => s.takeJump);
  useEffect(() => {
    if (!pendingJump || shared || pendingJump.personId !== personId) return;
    setMode('timeline');
    setFilter(NO_FILTER);
    go(pendingJump.ts);
    selectMessage(pendingJump.messageId);
    takeJump(pendingJump.seq);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pendingJump?.seq, personId]);
  const togglePlatform = (platform: string) => setFilter((f) => ({
    ...f, platforms: f.platforms.includes(platform) ? f.platforms.filter((p) => p !== platform) : [...f.platforms, platform],
  }));
  const platforms = Object.entries(facets?.platforms ?? {}).sort((a, b) => b[1] - a[1]);
  const shown = filter.platforms.length ? filter.platforms.reduce((n, p) => n + (facets?.platforms[p] ?? 0), 0) : facets?.total ?? 0;
  const active = filter.platforms.length > 0 || filter.direction !== '' || filter.attachmentsOnly || Boolean(filter.markedOnly);

  return (
    <>
      <div className="timeline-filters" role="toolbar" aria-label="Idővonal-szűrők">
        <div className="filter-group seg-switch" role="group" aria-label="Nézet">
          <button type="button" aria-pressed={mode === 'timeline'} className={mode === 'timeline' ? 'on' : ''} onClick={() => setMode('timeline')}>Idővonal</button>
          <button type="button" aria-pressed={mode === 'media'} className={mode === 'media' ? 'on' : ''} onClick={() => setMode('media')}>Média</button>
          <button type="button" aria-pressed={mode === 'stats'} className={mode === 'stats' ? 'on' : ''} onClick={() => setMode('stats')}>Statisztika</button>
          {!conversation && <button type="button" aria-pressed={mode === 'calls'} className={mode === 'calls' ? 'on' : ''} onClick={() => setMode('calls')}>Hívások</button>}
          {!shared && <button type="button" aria-pressed={mode === 'notes'} className={mode === 'notes' ? 'on' : ''} onClick={() => setMode('notes')}>Jegyzetek</button>}
          {!shared && <button type="button" aria-pressed={mode === 'profile'} className={mode === 'profile' ? 'on' : ''} onClick={() => setMode('profile')}>Adatlap</button>}
        </div>
        {mode !== 'notes' && mode !== 'calls' && mode !== 'profile' && <>
        <div className="filter-group" role="group" aria-label="Csatornák">
          <button type="button" className={filter.platforms.length === 0 ? 'chip on' : 'chip'} aria-pressed={filter.platforms.length === 0}
            onClick={() => setFilter((f) => ({ ...f, platforms: [] }))}>Mind <span className="count">{facets?.total ?? '…'}</span></button>
          {platforms.map(([p, n]) => (
            <button key={p} type="button" className={filter.platforms.includes(p) ? 'chip on' : 'chip'} aria-pressed={filter.platforms.includes(p)}
              style={{ ['--p' as string]: `var(--p-${p}, var(--accent))` }} onClick={() => togglePlatform(p)}>
              <span className="badge" aria-hidden="true">{PLATFORM_GLYPH[p] ?? '?'}</span>{PLATFORM_LABEL[p] ?? p} <span className="count">{n}</span>
            </button>
          ))}
        </div>
        <div className="filter-group">
          <select value={filter.direction} aria-label="Irány" onChange={(e) => setFilter((f) => ({ ...f, direction: e.target.value as TimelineFilter['direction'] }))}>
            <option value="">Mindkét irány</option>
            <option value="in">Csak kapott</option>
            <option value="out">Csak küldött</option>
          </select>
          {mode !== 'media' && <label className="check-inline">
            <input type="checkbox" checked={filter.attachmentsOnly} onChange={(e) => setFilter((f) => ({ ...f, attachmentsOnly: e.target.checked }))} /> Csak mellékletek
          </label>}
          <label className="check-inline">
            <input type="checkbox" checked={Boolean(filter.markedOnly)} onChange={(e) => setFilter((f) => ({ ...f, markedOnly: e.target.checked }))} /> ★ Csak megjelöltek
          </label>
          {active && <button type="button" className="link" onClick={() => setFilter(NO_FILTER)}>Szűrők törlése</button>}
          {!conversation && <button type="button" className="link" onClick={() => setReporting(true)}>Jelentés ebből a nézetből</button>}
          <MarkedToReport who={personId} filter={filter} />
          {mode === 'timeline' && !conversation && <ExportMenu label="⤓ Táblázat" request={{
            kind: 'timeline', ...(Array.isArray(personId) ? { person_ids: personId } : { person_id: personId as number }), platforms: filter.platforms,
            direction: filter.direction || undefined, attachments_only: filter.attachmentsOnly || undefined, marked_only: filter.markedOnly || undefined,
          }} />}
          <button type="button" className="link" title="Gyorsbillentyűk (?)" onClick={() => setShortcutsOpen(true)}>⌨ Billentyűk</button>
        </div>
        {mode === 'timeline' && <form className="filter-group" onSubmit={(e) => { e.preventDefault(); if (day) go(budapestDayStart(day)); }}>
          <button type="button" onClick={() => go('start')} title={facets?.first_ts ? formatDay(facets.first_ts) : undefined}>⇤ Elejére</button>
          <input type="date" value={day} aria-label="Ugrás dátumra" onChange={(e) => setDay(e.target.value)} />
          <button type="submit" disabled={!day}>Ugrás</button>
          <button type="button" onClick={() => go('end')} title={facets?.last_ts ? formatDay(facets.last_ts) : undefined}>Végére ⇥</button>
        </form>}
        {mode !== 'media' && <span className="muted filter-summary" aria-live="polite">
          {shown.toLocaleString('hu-HU')} üzenet{active ? ' felel meg a szűrőknek' : ''}
          {facets?.first_ts ? ` · ${formatDay(facets.first_ts)} – ${formatDay(facets.last_ts ?? facets.first_ts)}` : ''}
        </span>}
        </>}
      </div>
      {mode === 'timeline' && <Timeline personId={personId} filter={filter} jump={jump} />}
      {mode === 'media' && <MediaGallery personId={personId} filter={filter} onGoToMessage={(item) => {
        setMode('timeline');
        go(item.ts);
        selectMessage(item.message_id);
      }} />}
      {mode === 'stats' && <StatsView personId={personId} filter={filter} />}
      {mode === 'calls' && !conversation && <div className="panel-pad"><CallsView personId={personId} /></div>}
      {mode === 'notes' && typeof personId === 'number' && <PersonNotes personId={personId} />}
      {mode === 'profile' && typeof personId === 'number' && <PersonProfile personId={personId} />}
      {reporting && !conversation && (Array.isArray(personId)
        ? <ReportDialog personId={null} personIds={personId} personName={personName} filter={filter} onClose={() => setReporting(false)} />
        : <ReportDialog personId={personId as number} personName={personName} filter={filter} onClose={() => setReporting(false)} />)}
    </>
  );
}
