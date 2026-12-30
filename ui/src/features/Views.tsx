import { useEffect, useMemo, useState, type FormEvent } from 'react';
import { AddToReport } from './AddToReport';
import { ReportLayoutPanel } from './ReportLayout';
import {
  apiGet, apiPost, type Message, type MessageDetail, type Person, type SearchFacets,
  type Source, type SourceCheck, type Status, type QueryValue,
} from '../api';
import { DIRECTION_LABEL, formatRange, formatTs, formatUtc, KIND_LABEL, PLATFORM_LABEL } from '../format';
import { THEMES } from '../kit/themes';
import { useStore } from '../store';
import { MessageBubble } from './Timeline';
import { AttachmentList } from './Attachments';
import { ReactionList } from './Reactions';
import { EmailThreadDialog } from './EmailThread';
import { MessageNotes, NoteDock } from './Notes';
import { OriginalHtmlDialog } from './OriginalHtml';
import { MergeDialog, Modal, OwnerPanel, useAction } from './PeopleOps';
import { MarkToggle } from './Marks';
import { BackupsPanel } from './Backups';
import { AttachmentExif } from './ImageMeta';
import { AttachmentOcr } from './Ocr';
import { AttachmentTranscript } from './Speech';
import { MessageChronology } from './Chronology';
import { ExportMenu } from './Export';

export function useApi<T>(path: string | null, params: Record<string, QueryValue> = {}): { data: T | null; error: string } {
  const [state, setState] = useState<{ data: T | null; error: string }>({ data: null, error: '' });
  const revision = useStore((s) => s.revision); // reload after any person operation
  const key = JSON.stringify([path, params, revision]);
  useEffect(() => {
    const controller = new AbortController();
    setState({ data: null, error: '' });
    if (path === null) return;
    apiGet<T>(path, params, controller.signal)
      .then((data) => setState({ data, error: '' }))
      .catch((e: unknown) => { if (!controller.signal.aborted) setState({ data: null, error: e instanceof Error ? e.message : String(e) }); });
    return () => controller.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  return state;
}

const MAX_SHARED = 6;

export function PeopleSidebar() {
  const { data, error } = useApi<Person[]>('/persons');
  const [filter, setFilter] = useState('');
  const [picked, setPicked] = useState<number[]>([]);
  const openShared = useStore((s) => s.openShared);
  const openCompare = useStore((s) => s.openCompare);
  const [merging, setMerging] = useState(false);
  const openPerson = useStore((s) => s.openPerson);
  const activeTab = useStore((s) => s.activeTab);
  const shown = useMemo(() => {
    const needle = filter.trim().toLocaleLowerCase('hu-HU');
    return (data ?? []).filter((p) => !p.is_owner && p.name.toLocaleLowerCase('hu-HU').includes(needle));
  }, [data, filter]);
  return (
    <aside className="sidebar" aria-label="Személyek">
      <input type="search" placeholder="Személy keresése" value={filter} onChange={(e) => setFilter(e.target.value)} aria-label="Személy keresése" />
      {error && <p className="notice error">{error}</p>}
      {data && !shown.length && <p className="notice">Még nincs betöltött személy.</p>}
      {picked.length >= 2 && data && (
        <div className="picked-actions">
          <button type="button" className="primary" title="A kijelölt személyek üzenetei egy idővonalon, időrendben"
            onClick={() => { openShared(picked.map((id) => ({ id, name: data.find((p) => p.id === id)?.name ?? `#${id}` }))); setPicked([]); }}>
            Közös idővonal ({picked.length})
          </button>
          {picked.length === 2 && <button type="button" title="A két személy egymás mellett: forgalom, közös csoportok, közös adatok, említések"
            onClick={() => { openCompare(picked[0], picked[1]); setPicked([]); }}>Összevetés</button>}
          {picked.length === 2 && <button type="button" onClick={() => setMerging(true)}>Összevonás…</button>}
          <button type="button" className="link" onClick={() => setPicked([])}>Kijelölés törlése</button>
        </div>
      )}
      {merging && data && picked.length === 2 && (
        <MergeDialog pair={[data.find((p) => p.id === picked[0])!, data.find((p) => p.id === picked[1])!]} onClose={() => { setMerging(false); setPicked([]); }} />
      )}
      <ul className="person-list">
        {shown.map((p) => (
          <li key={p.id}>
            <input type="checkbox" aria-label={`${p.name} kijelölése (közös idővonal, összevonás)`} checked={picked.includes(p.id)}
              title="Kijelölés közös idővonalhoz (legfeljebb 6) vagy összevonáshoz (2)"
              onChange={(e) => setPicked((cur) => e.target.checked ? [...cur.slice(-(MAX_SHARED - 1)), p.id] : cur.filter((id) => id !== p.id))} />
            <button type="button" className={activeTab === `person:${p.id}` ? 'active' : ''} onClick={() => openPerson(p.id, p.name)}>
              <strong>{p.name}</strong>
              <span>{p.messages.toLocaleString('hu-HU')} üzenet · {formatRange(p.first_ts, p.last_ts)}</span>
            </button>
          </li>
        ))}
      </ul>
    </aside>
  );
}

const PAGE_SIZE = 50;

interface SearchFilters {
  q: string;
  personId: string; // '' = any
  conversationId: string;
  platform: string; // '' = any
  direction: string; // '' = any
  kind: string; // '' = any
  dateFrom: string; // yyyy-mm-dd, '' = no bound
  dateTo: string;
  hasAttachment: boolean;
  attachmentName: string;
  attachmentMime: string;
  sort: 'relevance' | 'time';
  inImages: boolean;
}

const EMPTY_FILTERS: SearchFilters = {
  q: '', personId: '', conversationId: '', platform: '', direction: '', kind: '', dateFrom: '', dateTo: '',
  hasAttachment: false, attachmentName: '', attachmentMime: '', sort: 'relevance', inImages: false,
};

function hasAnyCriteria(f: SearchFilters): boolean {
  return !!(f.q.trim() || f.personId || f.conversationId || f.platform || f.direction || f.kind || f.dateFrom || f.dateTo
    || f.hasAttachment || f.attachmentName.trim() || f.attachmentMime.trim());
}

function searchParams(f: SearchFilters, offset: number): Record<string, string | number | boolean | undefined> {
  return {
    q: f.q.trim() || undefined,
    person_id: f.personId || undefined,
    conversation_id: f.conversationId || undefined,
    platform: f.platform || undefined,
    direction: f.direction || undefined,
    kind: f.kind || undefined,
    ts_from: f.dateFrom ? new Date(`${f.dateFrom}T00:00:00`).getTime() : undefined,
    ts_to: f.dateTo ? new Date(`${f.dateTo}T23:59:59.999`).getTime() : undefined,
    has_attachment: f.hasAttachment || undefined,
    attachment_name: f.attachmentName.trim() || undefined,
    attachment_mime: f.attachmentMime.trim() || undefined,
    sort: f.sort, in_images: f.inImages || undefined, in_audio: f.inImages || undefined, limit: PAGE_SIZE, offset,
  };
}

/** The "Keresés" rail section: a filterable keyword search, reachable without the global Ctrl+K bar.
 * `initialQuery` seeds the text box (from the Ctrl+K bar or a reopened search tab) and fires the first search. */
export function SearchView({ initialQuery }: { initialQuery: string }) {
  const [filters, setFilters] = useState<SearchFilters>({ ...EMPTY_FILTERS, q: initialQuery });
  const [narrow, setNarrow] = useState(''); // instant client-side filter over the results already fetched
  const [items, setItems] = useState<Message[]>([]);
  const [hasMore, setHasMore] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [ran, setRan] = useState(false);
  const [ranWith, setRanWith] = useState<SearchFilters | null>(null);
  const { data: persons } = useApi<Person[]>('/persons');
  const { data: facets } = useApi<SearchFacets>('/search/facets');
  const openSearch = useStore((s) => s.openSearch);
  const selected = useStore((s) => s.selectedMessageId);
  const select = useStore((s) => s.selectMessage);

  const run = (f: SearchFilters, offset: number) => {
    if (!hasAnyCriteria(f)) { setItems([]); setHasMore(false); setRan(false); return; }
    setLoading(true);
    setError('');
    if (!offset) setRanWith(f);
    apiGet<{ items: Message[]; has_more: boolean }>('/search', searchParams(f, offset))
      .then((page) => { setItems((cur) => (offset ? [...cur, ...page.items] : page.items)); setHasMore(page.has_more); setRan(true); })
      .catch((e: unknown) => setError(e instanceof Error ? e.message : String(e)))
      .finally(() => setLoading(false));
  };

  useEffect(() => {
    if (initialQuery) run({ ...EMPTY_FILTERS, q: initialQuery }, 0);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialQuery]);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (filters.q.trim()) openSearch(filters.q.trim());
    setNarrow('');
    run(filters, 0);
  };

  const shown = useMemo(() => {
    const needle = narrow.trim().toLocaleLowerCase('hu-HU');
    if (!needle) return items;
    return items.filter((m) => [m.body, m.sender, m.conversation].some((s) => s.toLocaleLowerCase('hu-HU').includes(needle)));
  }, [items, narrow]);

  return (
    <div className="search-results">
      <form className="panel-pad search-head" onSubmit={submit}>
        <div className="search-box">
          <input type="search" value={filters.q} onChange={(e) => setFilters((f) => ({ ...f, q: e.target.value }))}
            placeholder='Kulcsszó(ak), vagy "pontos kifejezés" idézőjelben' aria-label="Kulcsszavas keresés" autoFocus />
          <button type="submit" className="primary" disabled={!hasAnyCriteria(filters)}>Keresés</button>
        </div>
        <div className="search-filters">
          <label>Személy
            <select value={filters.personId} onChange={(e) => setFilters((f) => ({ ...f, personId: e.target.value }))}>
              <option value="">bárki</option>
              {(persons ?? []).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </select>
          </label>
          <label>Beszélgetés
            <select value={filters.conversationId} onChange={(e) => setFilters((f) => ({ ...f, conversationId: e.target.value }))}>
              <option value="">bármelyik</option>
              {(facets?.conversations ?? []).map((c) => <option key={c.id} value={c.id}>{c.title || `#${c.id}`} ({PLATFORM_LABEL[c.platform] ?? c.platform})</option>)}
            </select>
          </label>
          <label>Platform
            <select value={filters.platform} onChange={(e) => setFilters((f) => ({ ...f, platform: e.target.value }))}>
              <option value="">bármelyik</option>
              {Object.entries(PLATFORM_LABEL).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
            </select>
          </label>
          <label>Irány
            <select value={filters.direction} onChange={(e) => setFilters((f) => ({ ...f, direction: e.target.value }))}>
              <option value="">bármelyik</option>
              {Object.entries(DIRECTION_LABEL).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
            </select>
          </label>
          <label>Üzenet típusa
            <select value={filters.kind} onChange={(e) => setFilters((f) => ({ ...f, kind: e.target.value }))}>
              <option value="">bármelyik</option>
              {(facets?.kinds ?? []).map((k) => <option key={k} value={k}>{KIND_LABEL[k] ?? k}</option>)}
            </select>
          </label>
          <label>Ettől
            <input type="date" value={filters.dateFrom} onChange={(e) => setFilters((f) => ({ ...f, dateFrom: e.target.value }))} />
          </label>
          <label>Eddig
            <input type="date" value={filters.dateTo} onChange={(e) => setFilters((f) => ({ ...f, dateTo: e.target.value }))} />
          </label>
          <label>Melléklet neve
            <input type="text" value={filters.attachmentName} onChange={(e) => setFilters((f) => ({ ...f, attachmentName: e.target.value }))} placeholder="pl. szerződés.pdf" />
          </label>
          <label>Melléklet típusa
            <input type="text" value={filters.attachmentMime} onChange={(e) => setFilters((f) => ({ ...f, attachmentMime: e.target.value }))} placeholder="pl. image/" />
          </label>
          <label className="checkbox-field">
            <input type="checkbox" checked={filters.hasAttachment} onChange={(e) => setFilters((f) => ({ ...f, hasAttachment: e.target.checked }))} />
            csak amihez van melléklet
          </label>
          <label className="checkbox-field" title="A képeken felismert szövegben és a hangüzenetek átiratában is keres (Szöveg a képeken, Hangüzenetek átirata oldal); ilyenkor a találatok idő szerint rendeződnek">
            <input type="checkbox" checked={filters.inImages} onChange={(e) => setFilters((f) => ({ ...f, inImages: e.target.checked }))} />
            mellékletek szövegében is (képek, hangüzenetek)
          </label>
          <label>Rendezés
            <select value={filters.sort} onChange={(e) => setFilters((f) => ({ ...f, sort: e.target.value as SearchFilters['sort'] }))}>
              <option value="relevance">relevancia szerint</option>
              <option value="time">idő szerint</option>
            </select>
          </label>
        </div>
      </form>
      {error && <p className="notice error" role="alert">{error}</p>}
      {loading && !items.length && <p className="notice">Keresés…</p>}
      {!loading && ran && !items.length && !error && <p className="notice">Nincs találat. Az ékezetek nem számítanak.</p>}
      {!ran && !loading && !error && <p className="notice">Add meg a keresési feltételeket, és nyomj Keresés gombot.</p>}
      {items.length > 0 && (
        <div className="results">
          <div className="panel-pad narrow-box">
            <input type="search" value={narrow} onChange={(e) => setNarrow(e.target.value)}
              placeholder={`Szűkítés a ${items.length} betöltött találat között…`} aria-label="Találatok szűkítése" />
            {ranWith && (() => {
              const p = searchParams(ranWith, 0);
              return <ExportMenu label="⤓ Összes találat táblázatba" request={{
                kind: 'search', q: p.q, person_id: p.person_id, conversation_id: p.conversation_id, platform: p.platform, direction: p.direction,
                message_kind: p.kind, from_ts: p.ts_from, to_ts: p.ts_to, has_attachment: p.has_attachment, attachment_name: p.attachment_name,
                attachment_mime: p.attachment_mime, in_images: p.in_images, in_audio: p.in_audio,
              }} />;
            })()}
          </div>
          {shown.length > 0 && <div className="panel-pad"><AddToReport label={narrow.trim() ? 'A szűkített találatok a jelentésbe' : 'A betöltött találatok a jelentésbe'}
            items={shown.slice(0, 1000).map((m) => ({ kind: 'message' as const, ref: String(m.id) }))} /></div>}
          {narrow.trim() && !shown.length && <p className="notice">Nincs a betöltött találatok közt ilyen.</p>}
          {shown.map((m) => <MessageBubble key={m.id} message={m} selected={selected === m.id} onSelect={() => select(m.id)} />)}
          {hasMore && <button type="button" className="link" disabled={loading} onClick={() => run(filters, items.length)}>
            {loading ? 'Betöltés…' : 'További találatok'}
          </button>}
        </div>
      )}
    </div>
  );
}

const CHECK_LABEL: Record<SourceCheck['status'], string> = { ok: '✓ egyezik', changed: '✗ MEGVÁLTOZOTT', missing: '✗ nem található', partial: '◐ részben ellenőrizhető' };

function CheckResult({ check }: { check: SourceCheck }) {
  const detail = check.method === 'files-in-folder'
    ? `mappa: ${check.checked_files} fájl újraszámolva${check.changed_files.length ? `, eltér: ${check.changed_files.join(', ')}` : ''}${check.missing_files.length ? `, hiányzik: ${check.missing_files.length}` : ''}`
    : check.status === 'missing' ? `hiányzik: ${check.missing_files.join(', ')}` : check.status === 'ok' ? `${check.checked_files} fájl újraszámolva` : `most: ${check.current}`;
  return (
    <div className={`source-check ${check.status}`}>
      <strong>{CHECK_LABEL[check.status]}</strong> <span className="muted">· {formatTs(check.checked_at)} · {check.seconds.toLocaleString('hu-HU')} mp</span>
      <div className="mono muted">{detail}</div>
    </div>
  );
}

export function SourcesView() {
  const [revision, setRevision] = useState(0);
  const { data, error } = useApi<Source[]>('/sources', { r: revision });
  const setSection = useStore((s) => s.setSection);
  const [running, setRunning] = useState<number | 'all' | null>(null);
  const [fresh, setFresh] = useState<Record<number, SourceCheck>>({});
  const [failure, setFailure] = useState('');
  const [removing, setRemoving] = useState<Source | null>(null);
  const [relocating, setRelocating] = useState<Source | null>(null);
  const bump = useStore((s) => s.bump);
  const verify = async (ids: number[], label: number | 'all') => {
    setRunning(label);
    setFailure('');
    try {
      for (const id of ids) {
        const result = await apiPost<SourceCheck>(`/sources/${id}/verify`);
        setFresh((f) => ({ ...f, [id]: { ...result, checked_at: Date.now() } }));
      }
      setRevision((r) => r + 1);
    } catch (e) {
      setFailure(e instanceof Error ? e.message : String(e));
    } finally {
      setRunning(null);
    }
  };
  if (error) return <p className="notice error">{error}</p>;
  if (!data) return <p className="notice">Betöltés…</p>;
  if (!data.length) return <p className="notice">Még nincs betöltött forrás. <button type="button" className="link" onClick={() => setSection('import')}>Importálás indítása</button></p>;
  return (
    <section className="panel-pad sources-view">
      <h2>Források</h2>
      <p className="muted">
        A betöltött bizonyítékok. Az <em>Ellenőrzés</em> újra kiszámolja a forrásfájl SHA-256 lenyomatát, és összeveti az importáláskor
        rögzítettel; mappánál az üzenetek forrásfájljait egyenként. A bizonyítékot csak olvassa; az eredmény az audit-naplóba kerül.
        Nagy fájlnál ez percekig is tarthat.
      </p>
      <div className="backups-actions">
        <button type="button" className="primary" disabled={running !== null} onClick={() => void verify(data.map((s) => s.id), 'all')}>
          {running === 'all' ? 'Ellenőrzés folyamatban…' : 'Mind ellenőrzése'}
        </button>
        {failure && <span className="notice error" role="alert">{failure}</span>}
      </div>
      <table className="table">
        <thead><tr><th>#</th><th>Típus</th><th>Útvonal</th><th>Rögzített SHA-256</th><th>Betöltve</th><th>Utolsó ellenőrzés</th><th /></tr></thead>
        <tbody>{data.map((s) => {
          const check = fresh[s.id] ?? s.last_check ?? null;
          return (
            <tr key={s.id}>
              <td>{s.id}</td><td>{s.kind}</td><td className="mono">{s.path}</td><td className="mono">{s.sha256 ?? '— (mappa)'}</td><td>{formatTs(s.imported_at)}</td>
              <td>{check ? <CheckResult check={check} /> : <span className="muted">még nem volt</span>}</td>
              <td><button type="button" disabled={running !== null} onClick={() => void verify([s.id], s.id)}>{running === s.id ? 'Ellenőrzés…' : 'Ellenőrzés'}</button>{' '}
                <button type="button" className="link" disabled={running !== null} title="Ha a fájlt áthelyezték vagy átnevezték: csak ugyanazt fogadja el (ujjlenyomat)"
                  onClick={() => setRelocating(s)}>Új hely…</button>{' '}
                <button type="button" className="link danger" disabled={running !== null} onClick={() => setRemoving(s)}>Eltávolítás…</button></td>
            </tr>
          );
        })}</tbody>
      </table>
      {relocating && <RelocateSourceDialog source={relocating} onClose={(done) => { setRelocating(null); if (done) { setRevision((r) => r + 1); bump(); } }} />}
      {removing && <RemoveSourceDialog source={removing} onClose={(done) => { setRemoving(null); if (done) { setRevision((r) => r + 1); bump(); } }} />}
    </section>
  );
}

/** The evidence was moved or renamed: point to it; only the very same file (its recorded SHA-256) is accepted. */
function RelocateSourceDialog({ source, onClose }: { source: Source; onClose(done: boolean): void }) {
  const { data: status } = useApi<Status>('/status');
  const [path, setPath] = useState('');
  const [browsing, setBrowsing] = useState(false);
  const [done, setDone] = useState<{ new_path: string; seconds: number } | null>(null);
  const { busy, error, run } = useAction();
  const setSection = useStore((s) => s.setSection);
  const folder = !source.sha256;
  const pick = () => {
    if (!status?.native_picker) { setBrowsing(true); return; }
    void apiPost<{ paths: string[] }>('/pick', { mode: folder ? 'folder' : 'files' }).then((r) => { if (r.paths[0]) setPath(r.paths[0]); }).catch(() => setBrowsing(true));
  };
  return (
    <Modal title={`A(z) #${source.id} forrás új helye`} onClose={() => onClose(done !== null)}>
      {done ? (
        <>
          <p className="notice">Elfogadva: ugyanaz a bizonyíték ({done.seconds.toLocaleString('hu-HU')} mp ujjlenyomat-számolás). Az új hely az audit-naplóba került.</p>
          <p className="mono">{done.new_path}</p>
          {source.kind === 'messenger' && <p>A csoportok taglistája innen most már pótolható: <button type="button" className="link" onClick={() => { onClose(true); setSection('groups'); }}>Csoportok →</button></p>}
          <button type="button" className="primary" onClick={() => onClose(true)}>Bezárás</button>
        </>
      ) : <>
        <p>Ha a bizonyítékot áthelyezték vagy átnevezték, itt adható meg az új helye. A program kiszámolja az ujjlenyomatát (SHA-256), és csak akkor fogadja el,
          ha pontosan egyezik az importáláskor rögzítettel{folder ? ' (mappánál: minden fájl, amelyből üzenet jött)' : ''} – másik fájl így nem kerülhet a helyére.
          Nagy fájlnál ez percekig is tarthat.</p>
        <p className="muted">Eddigi hely: <span className="mono">{source.path}</span></p>
        <div className="term-search">
          <input value={path} onChange={(e) => setPath(e.target.value)} placeholder={folder ? 'Az új mappa útvonala' : 'Az új fájl útvonala'} aria-label="Új hely" style={{ flex: 1, minWidth: 320 }} />
          <button type="button" onClick={pick}>Tallózás…</button>
        </div>
        {error && <p className="notice error">{error}</p>}
        <div className="note-actions">
          <button type="button" onClick={() => onClose(false)}>Mégse</button>
          <button type="button" className="primary" disabled={busy || !path.trim()}
            onClick={() => void run(async () => { setDone(await apiPost<{ new_path: string; seconds: number }>(`/sources/${source.id}/relocate`, { path })); })}>
            {busy ? 'Ujjlenyomat számolása…' : 'Ellenőrzés és elfogadás'}</button>
        </div>
        {browsing && <BrowseDialog onClose={() => setBrowsing(false)} onPick={(paths) => { if (paths[0]) setPath(paths[0]); }} />}
      </>}
    </Modal>
  );
}

interface Removal { source_id: number; kind: string; path: string; conversations: number; messages: number; attachments: number; calls: number;
  accounts: number; accounts_kept: number; address_book: number; persons: { id: number; name: string; is_owner: boolean }[]; notes: number; marks: number;
  chronology_links: number; report_items: number; read_texts: number; backup?: string }

/** Taking a source that got in by mistake out of the case: what it would remove, the reason, the source's number typed again. */
function RemoveSourceDialog({ source, onClose }: { source: Source; onClose(done: boolean): void }) {
  const { data, error } = useApi<Removal>(`/sources/${source.id}/removal`);
  const [reason, setReason] = useState('');
  const [confirm, setConfirm] = useState('');
  const [done, setDone] = useState<Removal | null>(null);
  const { busy, error: failure, run } = useAction();
  const n = (v: number) => v.toLocaleString('hu-HU');
  return (
    <Modal title={`A(z) #${source.id} forrás eltávolítása az ügyből`} onClose={() => onClose(done !== null)}>
      {done ? (
        <>
          <p className="notice">Eltávolítva: {n(done.messages)} üzenet, {n(done.conversations)} beszélgetés, {n(done.accounts)} fiók,
            {' '}{n(done.persons.length)} személy. Az audit-naplóba bekerült („Forrás eltávolítása az ügyből”).</p>
          <p className="muted">Előtte készült mentés: <span className="mono">{done.backup}</span> – abból a korábbi állapot teljesen visszaállítható.</p>
          <button type="button" className="primary" onClick={() => onClose(true)}>Bezárás</button>
        </>
      ) : <>
        <p>Csak tévedésből bekerült bizonyítékra (próbaexport, más ügy fájlja). A bizonyítékfájlt nem érinti; az ügyből kerül ki minden, amit ez a forrás
          hozott. Előtte a program mentést készít, a művelet az okkal együtt az audit-naplóba kerül.</p>
        <p className="mono">{source.kind} · {source.path}</p>
        {error && <p className="notice error">{error}</p>}
        {!data && !error && <p className="notice">Számolás…</p>}
        {data && (
          <ul>
            <li>{n(data.messages)} üzenet, {n(data.conversations)} beszélgetés, {n(data.attachments)} melléklet, {n(data.calls)} hívás</li>
            <li>{n(data.accounts)} fiók (amit más forrás is használ, az marad), {n(data.address_book)} névjegy</li>
            <li>a csak ebből a forrásból ismert személyek; a máshonnan is ismertek maradnak</li>
            {(data.notes + data.marks + data.chronology_links + data.report_items) > 0 && (
              <li className="notice error">A vizsgáló munkájából is érint: {n(data.notes)} jegyzet, {n(data.marks)} jelölés, {n(data.chronology_links)} kronológia-hivatkozás,
                {' '}{n(data.report_items)} jelentésterv-tétel</li>
            )}
            {data.read_texts > 0 && <li>{n(data.read_texts)} gépi szöveg (OCR / átirat) azokhoz a fájlokhoz, amelyek csak itt voltak</li>}
          </ul>
        )}
        <label className="field">Miért kerül ki? (az audit-naplóba kerül)
          <input value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} placeholder="pl. próbaexport, tévedésből importálva" /></label>
        <label className="field">Megerősítés: írd be a forrás számát ({source.id})
          <input value={confirm} inputMode="numeric" onChange={(e) => setConfirm(e.target.value)} /></label>
        {failure && <p className="notice error">{failure}</p>}
        <div className="note-actions">
          <button type="button" onClick={() => onClose(false)}>Mégse</button>
          <button type="button" className="primary danger" disabled={busy || !data || reason.trim().length < 5 || confirm.trim() !== String(source.id)}
            onClick={() => void run(async () => { setDone(await apiPost<Removal>(`/sources/${source.id}/remove`, { reason, confirm: source.id })); })}>
            {busy ? 'Mentés és eltávolítás…' : 'Eltávolítás az ügyből'}</button>
        </div>
      </>}
    </Modal>
  );
}

export { ImportView } from './Import';
import { BrowseDialog } from './Import';

export function SettingsView() {
  const theme = useStore((s) => s.theme);
  const setTheme = useStore((s) => s.setTheme);
  return (
    <div className="panel-pad">
      <h2>Beállítások</h2>
      <label className="field">Téma
        <select value={theme} onChange={(e) => setTheme(e.target.value)}>
          {Object.entries(THEMES).map(([id, t]) => <option key={id} value={id}>{t.name}</option>)}
        </select>
      </label>
      <OwnerPanel />
      <ReportLayoutPanel />
      <BackupsPanel />
    </div>
  );
}

/** The right panel: the selected message's details on top, the note editor always at the bottom. */
export function DetailPanel() {
  return (
    <aside className="detail" aria-label="Részletek és jegyzetek">
      <NoteDock />
      <div className="detail-scroll"><MessageDetails /></div>
    </aside>
  );
}

function MessageDetails() {
  const id = useStore((s) => s.selectedMessageId);
  const showDuplicate = useStore((s) => s.showDuplicate);
  const [utc, setUtc] = useState(false);
  const [original, setOriginal] = useState(false);
  const [thread, setThread] = useState(false);
  const { data, error } = useApi<MessageDetail>(id === null ? null : `/messages/${id}`);
  if (id === null) return <p className="notice">Válassz egy üzenetet a forrásának megtekintéséhez.</p>;
  if (error) return <p className="notice error">{error}</p>;
  if (!data) return <p className="notice">Betöltés…</p>;
  const p = data.provenance;
  const rows: [string, string][] = [
    ['Időpont', utc ? formatUtc(data.ts) : formatTs(data.ts)],
    ['Eredeti időbélyeg', p.raw_ts ? `${p.raw_ts}${p.raw_tz ? ` (${p.raw_tz})` : ''}` : '—'],
    ['Forrás típusa', p.source_kind],
    ['Forrás útvonala', p.source_path],
    ['Fájl a forrásban', p.file_path],
    ['Rekord-azonosító', p.record_id || '—'],
    ['Fájl SHA-256', p.file_sha256 || '—'],
    ['Beszélgetés', data.conversation],
    ...(data.email ? ([
      ['Tárgy', data.email.subject],
      ['Címzett', data.email.to.map((a) => a.name ? `${a.name} <${a.addr}>` : a.addr).join(', ') || '—'],
      ['Másolat', data.email.cc.map((a) => a.name ? `${a.name} <${a.addr}>` : a.addr).join(', ') || '—'],
      ['Message-ID', data.email.message_id || '—'],
      ['Címkék', data.email.labels || '—'],
    ] as [string, string][]) : []),
  ];
  return (
    <div aria-label="Üzenet forrása">
      <div className="detail-mark"><MarkToggle message={data} label /> <AddToReport items={[{ kind: 'message', ref: String(data.id) }]} /></div>
      <h3>Az üzenet forrása</h3>
      <dl>{rows.map(([k, v]) => <div key={k}><dt>{k}</dt><dd className="mono">{v}</dd></div>)}</dl>
      <button type="button" className="link" onClick={() => setUtc(!utc)}>{utc ? 'Budapesti idő mutatása' : 'UTC mutatása'}</button>
      {data.attachments.some((a) => a.name === 'eredeti.html' && a.blob_sha256) && (
        <button type="button" className="link" onClick={() => setOriginal(true)}>Eredeti formázás megnyitása</button>
      )}
      {original && <OriginalHtmlDialog messageId={data.id} onClose={() => setOriginal(false)} />}
      {data.email && <button type="button" className="link" onClick={() => setThread(true)}>Levélváltás megnyitása</button>}
      {thread && <EmailThreadDialog messageId={data.id} onClose={() => setThread(false)} />}
      <MessageNotes key={data.id} messageId={data.id} />
      <MessageChronology messageId={data.id} ts={data.ts} />
      {(data.reactions ?? []).length > 0 && (
        <section className="detail-attachments" aria-label="Reakciók">
          <h4>Reakciók ({data.reactions.length})</h4>
          <ReactionList reactions={data.reactions} utc={utc} />
        </section>
      )}
      {data.attachments.length > 0 && (
        <section className="detail-attachments" aria-label="Mellékletek">
          <h4>Mellékletek</h4>
          <AttachmentList attachments={data.attachments} />
          {data.attachments.filter((a) => a.blob_sha256 && (/^image\//.test(a.mime || '') || /\.(jpe?g|heic|heif|png|webp|tiff?)$/i.test(a.name))).map((a) => (
            <AttachmentExif key={`exif-${a.id}`} sha256={a.blob_sha256 as string} name={a.name} sentTs={data.ts} />
          ))}
          {data.attachments.filter((a) => a.blob_sha256 && (/^image\//.test(a.mime || '') || /\.(jpe?g|png|webp|gif|bmp)$/i.test(a.name))).map((a) => (
            <AttachmentOcr key={`ocr-${a.id}`} sha256={a.blob_sha256 as string} name={a.name} />
          ))}
          {data.attachments.filter((a) => a.blob_sha256 && a.transcript).map((a) => (
            <AttachmentTranscript key={`speech-${a.id}`} sha256={a.blob_sha256 as string} name={a.name} />
          ))}
          {data.attachments.filter((a) => (a.copies ?? 0) > 1 && a.blob_sha256).map((a) => (
            <button key={a.id} type="button" className="link dup-link" title="Ugyanez a fájl (azonos SHA-256) más üzenetekben is" onClick={() => showDuplicate(a.blob_sha256)}>
              ⧉ {a.name || 'A fájl'} még {(a.copies ?? 1) - 1} helyen előfordul
            </button>
          ))}
        </section>
      )}
    </div>
  );
}

export function StatusBar() {
  const { data } = useApi<Status>('/status');
  const theme = useStore((s) => s.theme);
  return (
    <footer className="statusbar">
      {data ? `${data.sources} forrás · ${data.persons} személy · ${data.messages.toLocaleString('hu-HU')} üzenet · séma v${data.schema_version}` : 'Kapcsolódás…'}
      <span className="spacer" />
      Téma: {THEMES[theme]?.name}
    </footer>
  );
}
