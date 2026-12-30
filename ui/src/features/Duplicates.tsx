import { useEffect, useState } from 'react';
import { apiGet, type Attachment, type MediaKind } from '../api';
import { formatBytes, formatTs, PLATFORM_GLYPH, PLATFORM_LABEL } from '../format';
import { useStore } from '../store';
import { AttachmentChip, AttachmentLightbox } from './Attachments';
import { useAction } from './PeopleOps';

interface Occurrence {
  attachment_id: number; message_id: number; ts: number; direction: string; sender: string; conversation: string;
  platform: string; is_group: boolean; person_id: number | null; person: string; name: string;
}
interface Group {
  sha256: string; name: string; mime: string; size: number | null; kind: MediaKind; count: number; conversations: number;
  persons: number; first: Occurrence; names: string[];
}
interface Page { total: number; counts: Partial<Record<MediaKind, number>>; items: Group[] }

const PAGE = 50;
const KINDS: { id: MediaKind | 'all'; label: string }[] = [
  { id: 'all', label: 'Mind' }, { id: 'image', label: 'Kép' }, { id: 'video', label: 'Videó' }, { id: 'audio', label: 'Hang' }, { id: 'document', label: 'Dokumentum' },
];

const asAttachment = (g: Group): Attachment => ({ id: g.first.attachment_id, name: g.name, mime: g.mime, size: g.size, blob_sha256: g.sha256, kind: g.kind });

/** Every place one file appears, in time order; each opens the timeline at that message. */
export function OccurrenceList({ sha256 }: { sha256: string }) {
  const [items, setItems] = useState<Occurrence[] | null>(null);
  const [error, setError] = useState('');
  const focus = useStore((s) => s.focusMessage);
  useEffect(() => {
    const controller = new AbortController();
    apiGet<Occurrence[]>(`/duplicates/${sha256}`, {}, controller.signal).then(setItems)
      .catch((e: unknown) => { if (!controller.signal.aborted) setError(e instanceof Error ? e.message : String(e)); });
    return () => controller.abort();
  }, [sha256]);
  if (error) return <p className="notice error">{error}</p>;
  if (!items) return <p className="notice">Betöltés…</p>;
  return (
    <ol className="dup-places">
      {items.map((o, i) => (
        <li key={o.attachment_id}>
          <button type="button" className="marked-open" title="Megnyitás az idővonalon"
            onClick={() => focus({ message_id: o.message_id, ts: o.ts, person_id: o.person_id, person: o.person })}>
            <span className="marked-head">
              {i === 0 && <span className="dup-first">legkorábbi</span>}
              <span className="badge" aria-hidden="true">{PLATFORM_GLYPH[o.platform] ?? '?'}</span>
              <strong>{o.sender || '—'}</strong>
              <span className="muted">
                {formatTs(o.ts)} · {PLATFORM_LABEL[o.platform] ?? o.platform}
                {o.conversation ? ` · ${o.conversation}` : ''}{o.is_group ? ' (csoport)' : ''}{o.name ? ` · ${o.name}` : ''}
              </span>
            </span>
          </button>
        </li>
      ))}
    </ol>
  );
}

function GroupCard({ group, onPreview }: { group: Group; onPreview(): void }) {
  const [open, setOpen] = useState(false);
  return (
    <li className="dup-group">
      <div className="dup-thumb"><AttachmentChip attachment={asAttachment(group)} onOpen={onPreview} /></div>
      <div className="dup-info">
        <div><strong>{group.count} helyen</strong>, {group.conversations} beszélgetésben, {group.persons} személynél
          <span className="muted"> · {formatBytes(group.size)}{group.names.length ? ` · ${group.names.slice(0, 3).join(', ')}` : ''}</span></div>
        <div className="muted">Legkorábban: <strong>{group.first.sender || '—'}</strong>, {formatTs(group.first.ts)}
          {group.first.conversation ? ` · ${group.first.conversation}` : ''}</div>
        <div className="mono dup-sha" title="SHA-256">{group.sha256}</div>
        <button type="button" className="link" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? 'Előfordulások elrejtése' : 'Előfordulások'}</button>
        {open && <OccurrenceList sha256={group.sha256} />}
      </div>
    </li>
  );
}

/** Files present more than once in the case (same SHA-256): forwarded pictures, the same video in several chats. */
export function DuplicatesView() {
  const focusSha = useStore((s) => s.duplicateSha);
  const showDuplicate = useStore((s) => s.showDuplicate);
  const [kind, setKind] = useState<MediaKind | 'all'>('all');
  const [spread, setSpread] = useState(true);
  const [hideSmall, setHideSmall] = useState(true);
  const [page, setPage] = useState<Page | null>(null);
  const [more, setMore] = useState<Group[]>([]);
  const [error, setError] = useState('');
  const [preview, setPreview] = useState<number | null>(null);
  const { busy, run } = useAction();
  const params = (offset: number) => ({ kind: kind === 'all' ? undefined : kind, min_conversations: spread ? 2 : 1, hide_small: hideSmall ? 'true' : 'false', offset, limit: PAGE });

  useEffect(() => {
    const controller = new AbortController();
    setPage(null);
    setError('');
    apiGet<Page>('/duplicates', params(0), controller.signal).then((p) => { setPage(p); setMore([]); })
      .catch((e: unknown) => { if (!controller.signal.aborted) setError(e instanceof Error ? e.message : String(e)); });
    return () => controller.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [kind, spread, hideSmall]);

  const items = page ? [...page.items, ...more] : [];
  const all = Object.values(page?.counts ?? {}).reduce((a, b) => a + (b ?? 0), 0);
  return (
    <section className="panel-pad duplicates-view">
      <h2>Azonos fájlok</h2>
      <p className="muted">
        Ugyanaz a fájl (azonos SHA-256) több üzenetben: egy kép vagy videó, amelyet továbbítottak, vagy többen is elküldtek. A „legkorábbi”
        az első előfordulás a betöltött forrásokban; egy korábbi példány lehet olyan beszélgetésben, amely nincs az ügyben.
      </p>
      {focusSha && (
        <section className="dup-focus" aria-label="A kiválasztott fájl előfordulásai">
          <div className="kw-head"><h3>A kiválasztott fájl előfordulásai</h3><button type="button" className="link" onClick={() => showDuplicate(null)}>Bezárás</button></div>
          <div className="mono dup-sha">{focusSha}</div>
          <OccurrenceList sha256={focusSha} />
        </section>
      )}
      <div className="notes-tools">
        <div className="seg-switch" role="tablist" aria-label="Fájltípus">
          {KINDS.map((k) => {
            const n = k.id === 'all' ? all : page?.counts[k.id] ?? 0;
            if (k.id !== 'all' && page && !n) return null;
            return (
              <button key={k.id} type="button" role="tab" aria-selected={kind === k.id} className={kind === k.id ? 'on' : ''} onClick={() => setKind(k.id)}>
                {k.label} <span className="count">{page ? n.toLocaleString('hu-HU') : '…'}</span>
              </button>
            );
          })}
        </div>
        <label className="check-inline"><input type="checkbox" checked={spread} onChange={(e) => setSpread(e.target.checked)} /> Csak ami több beszélgetésben is előfordul</label>
        <label className="check-inline"><input type="checkbox" checked={hideSmall} onChange={(e) => setHideSmall(e.target.checked)} /> 10 KB alatti fájlok (matricák, ikonok) elrejtése</label>
      </div>
      {error && <p className="notice error">{error}</p>}
      {!page && !error && <p className="notice">Keresés…</p>}
      {page && page.total === 0 && <p className="notice">Nincs ilyen fájl ezekkel a beállításokkal.</p>}
      <ul className="dup-groups">
        {items.map((g, i) => <GroupCard key={g.sha256} group={g} onPreview={() => setPreview(i)} />)}
      </ul>
      {page && items.length < page.total && (
        <button type="button" disabled={busy} onClick={() => void run(async () => {
          const next = await apiGet<Page>('/duplicates', params(items.length));
          setMore((m) => [...m, ...next.items]);
        })}>Továbbiak ({(page.total - items.length).toLocaleString('hu-HU')})</button>
      )}
      {preview !== null && <AttachmentLightbox items={items.map(asAttachment)} start={preview} onClose={() => setPreview(null)} />}
    </section>
  );
}
