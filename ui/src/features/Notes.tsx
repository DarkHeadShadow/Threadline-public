import { useEffect, useRef, useState } from 'react';
import { AddToReport } from './AddToReport';
import { apiGet, apiPost } from '../api';
import { formatTs, PLATFORM_GLYPH, PLATFORM_LABEL } from '../format';
import { useStore } from '../store';
import { Modal, useAction } from './PeopleOps';
import { fold, linkIds, linkToken, noteParts, tagsOf } from './noteLinks';

/** What a [[üzenet:<id>]] link in a note points to. */
export interface NoteLink {
  message_id: number; exists: boolean; ts: number | null; sender: string; snippet: string; platform: string;
  conversation: string; person_id: number | null; person: string;
}
export interface Note {
  id: number; message_id: number | null; person_id: number | null; body: string; created_at: number; updated_at: number;
  revisions: number; person: string; message_ts: number | null; message_sender: string; message_snippet: string; platform: string;
  about_person_id: number | null; links: NoteLink[]; relation: '' | 'person' | 'message' | 'link';
}

/** After a change: refetch every notes list, and give the messages' bubbles their new counts. */
export function refreshNotes(...messageIds: (number | null)[]): void {
  const { notesChanged } = useStore.getState();
  const ids = [...new Set(messageIds.filter((id): id is number => id !== null))];
  if (!ids.length) { notesChanged(null); return; }
  for (const id of ids) {
    void apiGet<Note[]>('/notes', { message_id: id }).then((n) => notesChanged(id, n.length), () => notesChanged(null));
  }
}
interface NoteRevision { revision: number; action: 'create' | 'edit' | 'delete'; body: string; ts: number; sha256: string }

const ACTION_LABEL: Record<NoteRevision['action'], string> = { create: 'létrehozva', edit: 'módosítva', delete: 'törölve' };

/** Notes for a message, a person (with the notes on and linking to the person's messages), or the whole case. */
export function useNotes(params: { message_id?: number; person_id?: number }): { notes: Note[] | null; error: string } {
  const revision = useStore((s) => s.notesRevision);
  const merges = useStore((s) => s.revision);
  const [state, setState] = useState<{ notes: Note[] | null; error: string }>({ notes: null, error: '' });
  const key = JSON.stringify([params, revision, merges]);
  useEffect(() => {
    const controller = new AbortController();
    apiGet<Note[]>('/notes', params, controller.signal)
      .then((notes) => setState({ notes, error: '' }))
      .catch((e: unknown) => { if (!controller.signal.aborted) setState({ notes: null, error: e instanceof Error ? e.message : String(e) }); });
    return () => controller.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  return state;
}

/** The context of links while writing (the note is not saved yet, so the server resolves them on request). */
function useLinkRefs(ids: number[]): Record<number, NoteLink> {
  const [refs, setRefs] = useState<Record<number, NoteLink>>({});
  const key = ids.join(',');
  useEffect(() => {
    const missing = ids.filter((id) => !(id in refs));
    if (!missing.length) return;
    const timer = setTimeout(() => {
      apiGet<NoteLink[]>('/notes/links', { ids: missing.map(String) })
        .then((found) => setRefs((r) => ({ ...r, ...Object.fromEntries(found.map((l) => [l.message_id, l])) })))
        .catch(() => undefined);
    }, 250);
    return () => clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  return refs;
}

/** A link to a message: who and when; a click opens the person's timeline at the message. */
export function MessageLinkChip({ link, id }: { link: NoteLink | undefined; id: number }) {
  const focus = useStore((s) => s.focusMessage);
  if (!link) return <span className="note-link pending">↪ üzenet #{id}</span>;
  if (!link.exists) return <span className="note-link missing" title="Ez az üzenet nincs az ügyben">↪ ismeretlen üzenet #{id}</span>;
  const title = `${link.sender} · ${link.ts !== null ? formatTs(link.ts) : ''} · ${PLATFORM_LABEL[link.platform] ?? link.platform} · ${link.conversation}\n${link.snippet || '(üres üzenet)'}\n\nKattints: megnyitás a beszélgetésben`;
  return (
    <button type="button" className="note-link" title={title} style={{ ['--p' as string]: `var(--p-${link.platform}, var(--accent))` }}
      onClick={(e) => { e.stopPropagation(); focus(link); }}>
      ↪ <span className="badge" aria-hidden="true">{PLATFORM_GLYPH[link.platform] ?? '?'}</span>
      <strong>{link.sender || '—'}</strong> {link.ts !== null ? formatTs(link.ts) : ''}
      {link.snippet && <span className="note-link-snippet">„{link.snippet.length > 60 ? `${link.snippet.slice(0, 60)}…` : link.snippet}”</span>}
    </button>
  );
}

/** The note's text, its links shown as message chips. Text stays text: never parsed as HTML. */
export function NoteBody({ body, links }: { body: string; links: NoteLink[] }) {
  const byId = Object.fromEntries(links.map((l) => [l.message_id, l]));
  const showTag = useStore((s) => s.showNoteTag);
  return (
    <div className="note-body">
      {noteParts(body).map((part, i) => {
        if (part.kind === 'text') return <span key={i}>{part.text}</span>;
        if (part.kind === 'message') return <MessageLinkChip key={i} id={part.id} link={byId[part.id]} />;
        if (part.kind === 'tag') return <button key={i} type="button" className="note-tag" title="A címkéjű jegyzetek" onClick={() => showTag(part.tag)}>{part.text}</button>;
        // Opens in the system browser (the desktop window never navigates away); the address is shown in full on hover.
        return <a key={i} className="note-url" href={part.url} target="_blank" rel="noopener noreferrer" title={part.url}>{part.url}</a>;
      })}
    </div>
  );
}

/** Inserts the selected message's link at the cursor of a textarea. */
function useLinkInserter(text: string, setText: (t: string) => void) {
  const area = useRef<HTMLTextAreaElement>(null);
  const selected = useStore((s) => s.selectedMessageId);
  const insert = () => {
    if (selected === null) return;
    const el = area.current;
    const token = linkToken(selected);
    const start = el?.selectionStart ?? text.length;
    const end = el?.selectionEnd ?? text.length;
    const before = text.slice(0, start);
    const spaced = `${before && !/\s$/.test(before) ? ' ' : ''}${token} `;
    setText(before + spaced + text.slice(end));
    requestAnimationFrame(() => { el?.focus(); const at = start + spaced.length; el?.setSelectionRange(at, at); });
  };
  return { area, insert, canInsert: selected !== null };
}

function LinkButton({ insert, canInsert }: { insert(): void; canInsert: boolean }) {
  return (
    <button type="button" onClick={insert} disabled={!canInsert}
      title={canInsert ? 'A kijelölt üzenetre mutató hivatkozás beszúrása a kurzorhoz (Ctrl+L)' : 'Előbb jelölj ki egy üzenetet az idővonalon'}>
      🔗 Kijelölt üzenet
    </button>
  );
}

function HistoryDialog({ noteId, onClose }: { noteId: number; onClose(): void }) {
  const [rows, setRows] = useState<NoteRevision[] | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    apiGet<NoteRevision[]>(`/notes/${noteId}/history`).then(setRows).catch((e: unknown) => setError(e instanceof Error ? e.message : String(e)));
  }, [noteId]);
  return (
    <Modal title="A jegyzet előzményei" onClose={onClose} wide>
      <p className="muted">Minden mentés megmarad. Az audit-naplóba mindegyiknek a SHA-256 hash-e került, így a jegyzet nem írható át nyomtalanul.</p>
      {error && <p className="notice error">{error}</p>}
      {rows?.map((r) => (
        <div key={r.revision} className="note-revision">
          <div className="note-meta">{r.revision}. változat · {ACTION_LABEL[r.action]} · {formatTs(r.ts)} · <span className="mono" title={r.sha256}>{r.sha256.slice(0, 16)}…</span></div>
          <div className="note-body">{r.body}</div>
        </div>
      ))}
    </Modal>
  );
}

function NoteCard({ note }: { note: Note }) {
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(note.body);
  const [history, setHistory] = useState(false);
  const { busy, error, run } = useAction();
  const { area, insert, canInsert } = useLinkInserter(text, setText);
  const changed = (body: string) => refreshNotes(note.message_id, ...note.links.map((l) => l.message_id), ...linkIds(body));
  return (
    <div className="note-card">
      {editing ? (
        <>
          <textarea ref={area} value={text} rows={Math.min(12, Math.max(3, text.split('\n').length + 1))} onChange={(e) => setText(e.target.value)} aria-label="A jegyzet szövege"
            onKeyDown={(e) => { if (e.key.toLowerCase() === 'l' && e.ctrlKey) { e.preventDefault(); insert(); } }} />
          <div className="note-actions">
            <LinkButton insert={insert} canInsert={canInsert} />
            <span className="spacer" />
            <button type="button" onClick={() => { setEditing(false); setText(note.body); }}>Mégse</button>
            <button type="button" className="primary" disabled={busy || !text.trim()} onClick={() => void run(async () => {
              await apiPost(`/notes/${note.id}/edit`, { body: text });
              setEditing(false);
              changed(text);
            })}>Mentés</button>
          </div>
        </>
      ) : (
        <NoteBody body={note.body} links={note.links} />
      )}
      <div className="note-meta">
        {formatTs(note.created_at)}{note.revisions > 1 && <> · módosítva {formatTs(note.updated_at)}</>}
        {!editing && <>
          <button type="button" className="link" onClick={() => setEditing(true)}>Szerkesztés</button>
          {note.revisions > 1 && <button type="button" className="link" onClick={() => setHistory(true)}>Előzmények ({note.revisions})</button>}
          <AddToReport items={[{ kind: 'note', ref: String(note.id) }]} />
          <button type="button" className="link danger" disabled={busy} onClick={() => {
            if (window.confirm('Törlöd a jegyzetet? Az előzményei megmaradnak, és a törlés az audit-naplóba kerül.')) {
              void run(async () => { await apiPost(`/notes/${note.id}/delete`); changed(''); });
            }
          }}>Törlés</button>
        </>}
      </div>
      {error && <p className="notice error">{error}</p>}
      {history && <HistoryDialog noteId={note.id} onClose={() => setHistory(false)} />}
    </div>
  );
}

type TargetKind = 'person' | 'message' | 'general';
const DRAFT_KEY = 'threadline.noteDraft';
const TARGET_KEY = 'threadline.noteTarget';
const OPEN_KEY = 'threadline.noteDockOpen';
const stored = (key: string, fallback: string) => { try { return localStorage.getItem(key) ?? fallback; } catch { return fallback; } };
const store = (key: string, value: string) => { try { localStorage.setItem(key, value); } catch { /* storage blocked: not kept */ } };

/** Always at the bottom of the right panel: write a note to the open person, the selected message or the case, and
 *  link messages into the text. The unsaved draft survives switching messages, persons and restarts. */
export function NoteDock() {
  const selected = useStore((s) => s.selectedMessageId);
  const activeTab = useStore((s) => s.activeTab);
  const tabs = useStore((s) => s.tabs);
  const tab = tabs.find((t) => t.id === activeTab);
  const person = tab?.kind === 'person' && tab.personId !== undefined ? { id: tab.personId, name: tab.title } : null;
  const [open, setOpen] = useState(() => stored(OPEN_KEY, '1') === '1');
  const [kind, setKind] = useState<TargetKind>(() => stored(TARGET_KEY, 'person') as TargetKind);
  // The draft belongs to the open case: loaded when the case is known, saved only after that.
  const caseKey = useStore((s) => s.caseKey);
  const draftOf = useRef<string | null>(null);
  const [text, setText] = useState('');
  useEffect(() => {
    if (!caseKey) return;
    setText(stored(`${DRAFT_KEY}.${caseKey}`, ''));
    draftOf.current = caseKey;
  }, [caseKey]);
  const [saved, setSaved] = useState('');
  const { busy, error, run } = useAction();
  const { area, insert, canInsert } = useLinkInserter(text, setText);
  const ids = linkIds(text);
  const refs = useLinkRefs(selected !== null ? [...ids, selected] : ids);
  useEffect(() => { if (caseKey && draftOf.current === caseKey) store(`${DRAFT_KEY}.${caseKey}`, text); }, [text, caseKey]);
  // J on the timeline: open, aim at the selected message, put the cursor at the end of the draft.
  const noteFocus = useStore((s) => s.noteFocus);
  useEffect(() => {
    if (!noteFocus) return;
    setOpen(true);
    store(OPEN_KEY, '1');
    if (useStore.getState().selectedMessageId !== null) { setKind('message'); store(TARGET_KEY, 'message'); }
    requestAnimationFrame(() => { const el = area.current; if (el) { el.focus(); el.setSelectionRange(el.value.length, el.value.length); } });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [noteFocus]);

  // The chosen kind when it is possible now, else the nearest one that is.
  const effective: TargetKind = kind === 'message' && selected !== null ? 'message' : kind !== 'general' && person ? 'person' : 'general';
  const selectedRef = selected !== null ? refs[selected] : undefined;
  const choose = (k: TargetKind) => { setKind(k); store(TARGET_KEY, k); };
  const toggle = () => setOpen((o) => { store(OPEN_KEY, o ? '0' : '1'); return !o; });

  const save = () => {
    if (!text.trim()) return;
    const target = effective === 'message' ? { message_id: selected } : effective === 'person' ? { person_id: person?.id } : {};
    void run(async () => {
      await apiPost('/notes', { ...target, body: text });
      refreshNotes(effective === 'message' ? selected : null, ...ids);
      setText('');
      setSaved(effective === 'message' ? 'Mentve az üzenethez.' : effective === 'person' ? `Mentve: ${person?.name}.` : 'Mentve az ügyhöz.');
      setTimeout(() => setSaved(''), 3000);
    });
  };

  return (
    <section className={`note-dock ${open ? 'open' : ''}`} aria-label="Jegyzet írása">
      <button type="button" className="note-dock-head" onClick={toggle} aria-expanded={open}>
        <span>📝 Jegyzet</span>
        {!open && text.trim() && <span className="muted">(piszkozat)</span>}
        <span className="muted">{open ? '▴' : '▾'}</span>
      </button>
      {open && <>
        <div className="note-target" role="radiogroup" aria-label="A jegyzet tárgya">
          <label className={!person ? 'disabled' : ''} title={person ? `Jegyzet a személyről: ${person.name}` : 'Nincs megnyitott személy'}>
            <input type="radio" name="note-target" checked={effective === 'person'} disabled={!person} onChange={() => choose('person')} />
            Személy{person ? `: ${person.name}` : ''}
          </label>
          <label className={selected === null ? 'disabled' : ''} title={selected === null ? 'Nincs kijelölt üzenet' : 'Jegyzet a kijelölt üzenethez'}>
            <input type="radio" name="note-target" checked={effective === 'message'} disabled={selected === null} onChange={() => choose('message')} />
            Üzenet{selectedRef?.exists ? `: ${selectedRef.sender}, ${selectedRef.ts !== null ? formatTs(selectedRef.ts) : ''}` : ''}
          </label>
          <label title="Általános jegyzet az ügyhöz">
            <input type="radio" name="note-target" checked={effective === 'general'} onChange={() => choose('general')} />
            Általános
          </label>
        </div>
        <textarea ref={area} value={text} rows={4} aria-label="Új jegyzet"
          placeholder={'Pl.: Itt Anna azt mondta: 🔗 (jelöld ki az üzenetet, majd Ctrl+L) …'}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); save(); }
            if (e.key.toLowerCase() === 'l' && e.ctrlKey) { e.preventDefault(); insert(); }
          }} />
        {ids.length > 0 && (
          <div className="note-dock-links" aria-label="Hivatkozások a jegyzetben">
            {ids.map((id) => <MessageLinkChip key={id} id={id} link={refs[id]} />)}
          </div>
        )}
        <div className="note-actions">
          <LinkButton insert={insert} canInsert={canInsert} />
          <span className="spacer" />
          <span className="muted">{saved || 'Ctrl+Enter: mentés'}</span>
          <button type="button" className="primary" disabled={busy || !text.trim()} onClick={save}>Mentés</button>
        </div>
        {error && <p className="notice error">{error}</p>}
      </>}
    </section>
  );
}

/** The notes of one message (on it, or linking to it), in the detail panel. */
export function MessageNotes({ messageId }: { messageId: number }) {
  const { notes, error } = useNotes({ message_id: messageId });
  if (!error && (!notes || notes.length === 0)) return null;
  return (
    <section className="detail-notes" aria-label="Vizsgálói jegyzetek">
      <h4>Vizsgálói jegyzetek ({notes?.length ?? 0})</h4>
      {error && <p className="notice error">{error}</p>}
      {notes?.map((n) => (
        <div key={`${n.id}:${n.revisions}`}>
          {n.message_id !== messageId && <div className="muted note-why">{n.person_id !== null ? `${n.person} személyről szóló jegyzet` : n.message_id !== null ? 'Másik üzenet jegyzete' : 'Általános jegyzet'}, hivatkozik erre az üzenetre:</div>}
          <NoteCard note={n} />
        </div>
      ))}
    </section>
  );
}

function MessageNoteLink({ note }: { note: Note }) {
  const select = useStore((s) => s.selectMessage);
  return (
    <button type="button" className="note-context" onClick={() => note.message_id !== null && select(note.message_id)} title="Az üzenet kiválasztása">
      <span className="badge" style={{ ['--p' as string]: `var(--p-${note.platform}, var(--accent))` }}>{PLATFORM_GLYPH[note.platform] ?? '?'}</span>
      <strong>{note.message_sender}</strong> · {note.message_ts !== null ? formatTs(note.message_ts) : ''} · {PLATFORM_LABEL[note.platform] ?? note.platform}
      <span className="note-snippet">{note.message_snippet || '(üres üzenet)'}</span>
    </button>
  );
}

/** A person's notes: on the person, on the person's messages, and the ones linking to them. */
export function PersonNotes({ personId }: { personId: number }) {
  const { notes, error } = useNotes({ person_id: personId });
  const onPerson = notes?.filter((n) => n.relation === 'person') ?? [];
  const onMessages = notes?.filter((n) => n.relation === 'message') ?? [];
  const linking = notes?.filter((n) => n.relation === 'link') ?? [];
  return (
    <div className="notes-view">
      <p className="muted">A vizsgáló saját megjegyzései. Nem részei a bizonyítékoknak: külön tárolódnak, minden módosításuk megmarad, és az audit-naplóba kerül. A jelentésbe jelölve kerülnek be. Új jegyzetet a jobb oldali sáv tetején lehet írni.</p>
      {error && <p className="notice error">{error}</p>}
      <section>
        <h3>A személyről ({onPerson.length})</h3>
        {onPerson.length === 0 && <p className="muted">Még nincs. A jobb oldali sáv tetején, „Személy” tárggyal írható.</p>}
        {onPerson.map((n) => <NoteCard key={`${n.id}:${n.revisions}`} note={n} />)}
      </section>
      <section>
        <h3>Az üzeneteihez ({onMessages.length})</h3>
        {onMessages.length === 0 && <p className="muted">Jelölj ki egy üzenetet az idővonalon, és a jobb oldali sáv tetején „Üzenet” tárggyal írj hozzá.</p>}
        {onMessages.map((n) => (
          <div key={n.id} className="note-with-context">
            <MessageNoteLink note={n} />
            <NoteCard key={`${n.id}:${n.revisions}`} note={n} />
          </div>
        ))}
      </section>
      {linking.length > 0 && (
        <section>
          <h3>Más jegyzetek, amelyek az üzeneteire hivatkoznak ({linking.length})</h3>
          {linking.map((n) => (
            <div key={n.id} className="note-with-context">
              <div className="muted note-why">{n.person_id !== null ? `${n.person} személyről` : n.message_id !== null ? 'Egy másik üzenethez' : 'Általános jegyzet'}</div>
              <NoteCard key={`${n.id}:${n.revisions}`} note={n} />
            </div>
          ))}
        </section>
      )}
    </div>
  );
}

/** Every note of the case, for the rail's "Jegyzetek" section. */
type NoteKind = 'all' | 'person' | 'message' | 'general';
const NOTE_KINDS: { id: NoteKind; label: string }[] = [
  { id: 'all', label: 'Mind' }, { id: 'person', label: 'Személyről' }, { id: 'message', label: 'Üzenethez' }, { id: 'general', label: 'Általános' },
];
const kindOfNote = (n: Note): NoteKind => (n.message_id !== null ? 'message' : n.person_id !== null ? 'person' : 'general');

export function NotesView() {
  const { notes, error } = useNotes({});
  const [filter, setFilter] = useState('');
  const [kind, setKind] = useState<NoteKind>('all');
  const tag = useStore((s) => s.noteTag);
  const setTag = useStore((s) => s.showNoteTag);
  const openPerson = useStore((s) => s.openPerson);
  const focus = useStore((s) => s.focusMessage);
  const all = notes ?? [];
  // Every word must appear somewhere: in the note, the person's name, the message it is on or the messages it links to.
  const words = fold(filter).split(/\s+/).filter(Boolean);
  const haystack = (n: Note) => fold(`${n.body} ${n.person} ${n.message_sender} ${n.message_snippet} ${n.links.map((l) => `${l.sender} ${l.snippet}`).join(' ')}`);
  const tagCounts = new Map<string, number>();
  const tagShown = new Map<string, string>();     // the tag as first written ("#fenyegetés"), not its folded key
  for (const n of all) {
    for (const t of tagsOf(n.body)) tagCounts.set(t, (tagCounts.get(t) ?? 0) + 1);
    for (const part of noteParts(n.body)) if (part.kind === 'tag' && !tagShown.has(part.tag)) tagShown.set(part.tag, part.text);
  }
  const tags = [...tagCounts].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0], 'hu'));
  const shown = all.filter((n) => (kind === 'all' || kindOfNote(n) === kind)
    && (!tag || tagsOf(n.body).includes(tag))
    && (!words.length || ((h) => words.every((w) => h.includes(w)))(haystack(n))));
  const filtered = Boolean(words.length || tag || kind !== 'all');
  return (
    <section className="panel-pad notes-view">
      <h2>Vizsgálói jegyzetek</h2>
      <p className="muted">Az ügy összes jegyzete. A személy nevére kattintva megnyílik az idővonala; egy üzenetre vagy hivatkozásra kattintva az idővonal az üzenetnél nyílik meg. Címkét a jegyzet szövegébe írt <code>#szó</code> ad (pl. #fenyegetés).</p>
      <div className="notes-tools">
        {shown.length > 0 && <AddToReport label={shown.length === all.length ? 'Mind a jelentésbe' : 'A szűrt jegyzetek a jelentésbe'}
          items={shown.slice(0, 1000).map((x) => ({ kind: 'note' as const, ref: String(x.id) }))} />}
        <input type="search" className="notes-filter" placeholder="Keresés a jegyzetekben (ékezet nélkül is)…" value={filter} onChange={(e) => setFilter(e.target.value)} aria-label="Keresés a jegyzetekben" />
        <div className="seg-switch" role="tablist" aria-label="Jegyzet fajtája">
          {NOTE_KINDS.map((k) => (
            <button key={k.id} type="button" role="tab" aria-selected={kind === k.id} className={kind === k.id ? 'on' : ''} onClick={() => setKind(k.id)}>
              {k.label} <span className="count">{(k.id === 'all' ? all.length : all.filter((n) => kindOfNote(n) === k.id).length).toLocaleString('hu-HU')}</span>
            </button>
          ))}
        </div>
      </div>
      {tags.length > 0 && (
        <div className="note-tags" aria-label="Címkék">
          {tags.map(([t, n]) => (
            <button key={t} type="button" className={`note-tag${tag === t ? ' on' : ''}`} aria-pressed={tag === t} onClick={() => setTag(tag === t ? null : t)}>
              {tagShown.get(t) ?? `#${t}`} <span className="count">{n}</span>
            </button>
          ))}
        </div>
      )}
      {error && <p className="notice error">{error}</p>}
      {notes && notes.length === 0 && <p className="notice">Még nincs jegyzet. A jobb oldali sáv tetején írhatsz: egy személyről, egy kijelölt üzenethez vagy általánosan az ügyhöz.</p>}
      {filtered && notes && notes.length > 0 && (
        <p className="muted notes-count">
          {shown.length.toLocaleString('hu-HU')} / {all.length.toLocaleString('hu-HU')} jegyzet{' '}
          <button type="button" className="link" onClick={() => { setFilter(''); setKind('all'); setTag(null); }}>Szűrés törlése</button>
        </p>
      )}
      {shown.map((n) => (
        <div key={n.id} className="note-with-context">
          <div className="note-context-line">
            {n.message_id === null && n.person_id === null
              ? <span className="muted">Általános jegyzet az ügyhöz</span>
              : n.about_person_id !== null
                ? <button type="button" className="link" onClick={() => openPerson(n.about_person_id as number, n.person)}>{n.person}</button>
                : <span className="muted">csoportos beszélgetés</span>}
            {(n.message_id !== null || n.person_id !== null) && <span className="muted">{n.person_id !== null ? ' · a személyről' : ' · üzenethez'}</span>}
          </div>
          {n.message_id !== null && <button type="button" className="note-context" onClick={() => focus({ message_id: n.message_id as number, ts: n.message_ts, person_id: n.about_person_id, person: n.person })}>
            <strong>{n.message_sender}</strong> · {n.message_ts !== null ? formatTs(n.message_ts) : ''} · {PLATFORM_LABEL[n.platform] ?? n.platform}
            <span className="note-snippet">{n.message_snippet || '(üres üzenet)'}</span>
          </button>}
          <NoteCard key={`${n.id}:${n.revisions}`} note={n} />
        </div>
      ))}
    </section>
  );
}
