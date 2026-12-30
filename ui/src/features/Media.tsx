import { useEffect, useRef, useState } from 'react';
import { apiGet, type MediaItem, type MediaKind, type MediaPage } from '../api';
import { formatBytes, formatTs, PLATFORM_GLYPH, PLATFORM_LABEL } from '../format';
import { AttachmentLightbox, KIND_ICON, useAttachmentUrl, VideoStill } from './Attachments';
import type { TimelineFilter } from './Timeline';
import { whoParams, type Who } from './who';

const PAGE = 120;

type Tab = 'visual' | MediaKind;
const TABS: { id: Tab; label: string; kinds: MediaKind[] }[] = [
  { id: 'visual', label: 'Képek és videók', kinds: ['image', 'video'] },
  { id: 'image', label: 'Képek', kinds: ['image'] },
  { id: 'video', label: 'Videók', kinds: ['video'] },
  { id: 'audio', label: 'Hangok', kinds: ['audio'] },
  { id: 'document', label: 'Dokumentumok', kinds: ['document'] },
  { id: 'missing', label: 'Hiányzó fájlok', kinds: ['missing'] },
];

const MONTH = new Intl.DateTimeFormat('hu-HU', { year: 'numeric', month: 'long', timeZone: 'Europe/Budapest' });
const monthOf = (ts: number) => MONTH.format(new Date(ts));
const DIRECTION_LABEL: Record<string, string> = { in: 'kapott', out: 'küldött', system: 'rendszer' };

/** Mounts its children only once scrolled near: a page of videos would otherwise start 120 metadata requests at once. */
function WhenVisible({ children, placeholder }: { children: React.ReactNode; placeholder: React.ReactNode }) {
  const ref = useRef<HTMLSpanElement>(null);
  const [seen, setSeen] = useState(false);
  useEffect(() => {
    const el = ref.current;
    if (!el || seen) return;
    const io = new IntersectionObserver((entries) => { if (entries.some((e) => e.isIntersecting)) setSeen(true); }, { rootMargin: '300px' });
    io.observe(el);
    return () => io.disconnect();
  }, [seen]);
  return <span ref={ref} className="when-visible">{seen ? children : placeholder}</span>;
}

function Tile({ item, onOpen }: { item: MediaItem; onOpen(): void }) {
  const url = useAttachmentUrl(item.blob_sha256);
  const [broken, setBroken] = useState(false);
  const icon = <span className="att-thumb-loading" aria-hidden="true">{KIND_ICON[item.kind ?? 'image']}</span>;
  const title = `${item.name} · ${item.sender} · ${formatTs(item.ts)} · ${PLATFORM_LABEL[item.platform] ?? item.platform}`;
  return (
    <button type="button" className={`media-tile ${item.direction}`} onClick={onOpen} title={title} aria-label={title}>
      {url && item.kind === 'image' && !broken && <img src={url} alt="" loading="lazy" decoding="async" onError={() => setBroken(true)} />}
      {url && item.kind === 'video' && <WhenVisible placeholder={icon}><VideoStill url={url} /></WhenVisible>}
      {(!url || broken) && icon}
      {item.kind === 'video' && <span className="att-play" aria-hidden="true">▶</span>}
      <span className="media-badge" style={{ ['--p' as string]: `var(--p-${item.platform}, var(--accent))` }} aria-hidden="true">{PLATFORM_GLYPH[item.platform] ?? '?'}</span>
    </button>
  );
}

function Row({ item, onOpen }: { item: MediaItem; onOpen(): void }) {
  return (
    <button type="button" className="media-row" onClick={onOpen}>
      <span aria-hidden="true">{KIND_ICON[item.kind ?? 'document']}</span>
      <span className="media-name">{item.name || '(névtelen)'}</span>
      <span className="muted">{item.size !== null ? formatBytes(item.size) : ''}</span>
      <span>{item.sender} <span className="muted">· {DIRECTION_LABEL[item.direction] ?? item.direction}</span></span>
      <span className="muted">{formatTs(item.ts)}</span>
      <span className="muted">{PLATFORM_GLYPH[item.platform] ?? '?'} {PLATFORM_LABEL[item.platform] ?? item.platform}</span>
    </button>
  );
}

/** The person's files: images and videos as a grid by month, audio, documents and missing files as a list.
 *  Same channel and direction filters as the timeline; a file opens in the lightbox, which can jump to its message. */
export function MediaGallery({ personId, filter, onGoToMessage }: {
  personId: Who; filter: TimelineFilter; onGoToMessage(item: MediaItem): void;
}) {
  const [tab, setTab] = useState<Tab>('visual');
  const [items, setItems] = useState<MediaItem[]>([]);
  const [counts, setCounts] = useState<MediaPage['counts'] | null>(null);
  const [next, setNext] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [open, setOpen] = useState<number | null>(null);
  const request = useRef(0);
  const sentinel = useRef<HTMLDivElement>(null);
  const kinds = TABS.find((t) => t.id === tab)?.kinds ?? [];
  const key = JSON.stringify([personId, filter.platforms, filter.direction, filter.markedOnly, kinds]);

  const load = async (before: string | null) => {
    const id = ++request.current;
    setLoading(true);
    try {
      const page = await apiGet<MediaPage>('/media', {
        ...whoParams(personId), platform: filter.platforms, direction: filter.direction || undefined, kind: kinds, marked_only: filter.markedOnly || undefined,
        limit: PAGE, before: before ?? undefined,
      });
      if (id !== request.current) return;
      setItems((current) => (before ? [...current, ...page.items] : page.items));
      setCounts(page.counts);
      setNext(page.next_before);
      setError('');
    } catch (e) {
      if (id === request.current) setError(e instanceof Error ? e.message : String(e));
    } finally {
      if (id === request.current) setLoading(false);
    }
  };

  useEffect(() => {
    setItems([]); setNext(null); setOpen(null);
    void load(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);

  // Next page when the end of the list comes into view.
  useEffect(() => {
    const el = sentinel.current;
    if (!el || !next || loading) return;
    const io = new IntersectionObserver((entries) => { if (entries.some((e) => e.isIntersecting)) void load(next); }, { rootMargin: '600px' });
    io.observe(el);
    return () => io.disconnect();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [next, loading]);

  const count = (t: (typeof TABS)[number]) => (counts ? t.kinds.reduce((n, k) => n + counts[k], 0) : null);
  const total = TABS.find((t) => t.id === tab) ? count(TABS.find((t) => t.id === tab)!) : null;
  const grid = tab === 'visual' || tab === 'image' || tab === 'video';
  const months: { month: string; start: number; items: MediaItem[] }[] = [];
  items.forEach((item, i) => {
    const month = monthOf(item.ts);
    if (months.at(-1)?.month !== month) months.push({ month, start: i, items: [] });
    months[months.length - 1].items.push(item);
  });

  return (
    <div className="media-view">
      <div className="media-tabs seg-switch" role="tablist" aria-label="Fájltípus">
        {TABS.map((t) => {
          const n = count(t);
          if (t.id === 'missing' && !n) return null;
          return (
            <button key={t.id} type="button" role="tab" aria-selected={tab === t.id} className={tab === t.id ? 'on' : ''} onClick={() => setTab(t.id)}>
              {t.label} <span className="count">{n === null ? '…' : n.toLocaleString('hu-HU')}</span>
            </button>
          );
        })}
      </div>
      {tab === 'missing' && <p className="muted">Ezeket a fájlokat az export csak megemlíti (név, néha méret), a fájl maga nincs benne a bizonyítékban.</p>}
      {error && <p className="notice error" role="alert">{error}</p>}
      {!loading && !error && items.length === 0 && <p className="notice">Ebben a nézetben nincs ilyen fájl.</p>}
      {grid ? months.map((m) => (
        <section key={`${m.month}-${m.start}`} className="media-month">
          <h4>{m.month}</h4>
          <div className="media-grid">
            {m.items.map((item, i) => <Tile key={item.id} item={item} onOpen={() => setOpen(m.start + i)} />)}
          </div>
        </section>
      )) : (
        <div className="media-list">{items.map((item, i) => <Row key={item.id} item={item} onOpen={() => setOpen(i)} />)}</div>
      )}
      <div ref={sentinel} className="more-hint">
        {loading ? 'Betöltés…' : next ? `${items.length.toLocaleString('hu-HU')} / ${total?.toLocaleString('hu-HU') ?? '…'} betöltve` : ''}
      </div>
      {open !== null && items[open] && (
        <AttachmentLightbox items={items} start={open} onClose={() => setOpen(null)} context={(item, close) => (
          <>
            <span className="badge" style={{ ['--p' as string]: `var(--p-${item.platform}, var(--accent))` }}>{PLATFORM_GLYPH[item.platform] ?? '?'}</span>
            <strong>{item.sender}</strong>
            <span className="muted">{DIRECTION_LABEL[item.direction] ?? item.direction} · {formatTs(item.ts)} · {PLATFORM_LABEL[item.platform] ?? item.platform} · {item.conversation}</span>
            <button type="button" className="link" onClick={() => { close(); onGoToMessage(item); }}>Ugrás az üzenethez</button>
          </>
        )} />
      )}
    </div>
  );
}
