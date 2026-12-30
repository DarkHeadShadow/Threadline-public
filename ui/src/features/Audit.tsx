import { useEffect, useState } from 'react';
import { apiGet, downloadFile, type AuditVerify } from '../api';
import { budapestDayStart, formatBytes, formatTs } from '../format';
import { useAction } from './PeopleOps';
import { useApi } from './Views';

interface Item { number: number; ts: number; actor: string; action: string; label: string; summary: string; details: Record<string, unknown>; prev: string; hash: string }
interface Page { total: number; filtered: number; actions: Record<string, number>; labels: Record<string, string>; items: Item[] }

const PAGE = 100;
const ACTOR: Record<string, string> = { investigator: 'vizsgáló', user: 'vizsgáló', system: 'rendszer', import: 'importálás', cli: 'parancssor' };

function nextDay(day: string): number {
  const d = new Date(Date.UTC(+day.slice(0, 4), +day.slice(5, 7) - 1, +day.slice(8, 10) + 1));
  return budapestDayStart(d.toISOString().slice(0, 10));
}

/** The audit log: the chain's state, every entry (newest first) with its details and hashes, filters, export. */
export function AuditView() {
  const [revision, setRevision] = useState(0);
  const { data: state, error: stateError } = useApi<AuditVerify>('/audit/verify', { r: revision });
  const [action, setAction] = useState('');
  const [from, setFrom] = useState('');
  const [to, setTo] = useState('');
  const [q, setQ] = useState('');
  const [query, setQuery] = useState('');
  const [page, setPage] = useState<Page | null>(null);
  const [more, setMore] = useState<Item[]>([]);
  const [open, setOpen] = useState<number | null>(null);
  const [error, setError] = useState('');
  const [exported, setExported] = useState('');
  const { busy, error: actionError, run } = useAction();
  useEffect(() => { const t = setTimeout(() => setQuery(q.trim()), 300); return () => clearTimeout(t); }, [q]);
  const params = (offset: number) => ({
    action: action || undefined, from_ts: from ? budapestDayStart(from) : undefined, to_ts: to ? nextDay(to) : undefined,
    q: query || undefined, offset, limit: PAGE,
  });
  const key = JSON.stringify([params(0), revision]);
  useEffect(() => {
    const controller = new AbortController();
    setError('');
    apiGet<Page>('/audit/entries', params(0), controller.signal).then((p) => { setPage(p); setMore([]); })
      .catch((e: unknown) => { if (!controller.signal.aborted) setError(e instanceof Error ? e.message : String(e)); });
    return () => controller.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);

  const items = page ? [...page.items, ...more] : [];
  const filtered = Boolean(action || from || to || query);
  return (
    <section className="panel-pad audit-view">
      <h2>Audit-napló</h2>
      <p className="muted">
        Minden, ami az ügyben történt (importálás, összevonás, jegyzet, jelölés, jelentés, mentés…), időrendben. A bejegyzések hash-lánccal
        kapcsolódnak: mindegyik az előző hash-ére épül, így egy utólagos módosítás vagy törlés kimutatható. A napló csak bővülhet.
      </p>
      {stateError && <p className="notice error">{stateError}</p>}
      {state && (
        <div className={`audit-state ${state.ok ? 'good' : 'bad'}`}>
          <strong>{state.ok ? `✓ A lánc ép, ${state.entries.toLocaleString('hu-HU')} bejegyzés.` : `✗ A napló sérült a(z) ${state.bad_entry ?? '?'}. bejegyzésnél: ${state.error}`}</strong>
          <dl>
            <div><dt>A lánc utolsó hash-e</dt><dd className="mono">{state.last_hash || '—'}</dd></div>
            <div><dt>A fájl SHA-256-ja</dt><dd className="mono">{state.sha256 || '—'}</dd></div>
            <div><dt>Méret</dt><dd>{formatBytes(state.size ?? null)}</dd></div>
          </dl>
          <div className="audit-export">
            <button type="button" disabled={busy} title="ZIP: a napló változatlanul és egy ellenőrzési jegyzék (SHA-256, bejegyzésszám, utolsó hash)"
              onClick={() => void run(async () => { setExported(await downloadFile('/audit/export', 'audit.zip')); setRevision((r) => r + 1); })}>
              Exportálás (ZIP)…
            </button>
            {exported && <span className="ok">✓ {exported} – az export is bekerült a naplóba.</span>}
          </div>
        </div>
      )}
      {actionError && <p className="notice error" role="alert">{actionError}</p>}

      <div className="notes-tools">
        <select value={action} aria-label="Művelet" onChange={(e) => setAction(e.target.value)}>
          <option value="">Minden művelet</option>
          {page && Object.entries(page.actions).sort((a, b) => (page.labels[a[0]] ?? a[0]).localeCompare(page.labels[b[0]] ?? b[0], 'hu'))
            .map(([a, count]) => <option key={a} value={a}>{page.labels[a] ?? a} ({count})</option>)}
        </select>
        <label className="field-inline">Ettől<input type="date" value={from} onChange={(e) => setFrom(e.target.value)} /></label>
        <label className="field-inline">Eddig<input type="date" value={to} onChange={(e) => setTo(e.target.value)} /></label>
        <input type="search" className="notes-filter" placeholder="Keresés (név, fájl, azonosító…)" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Keresés a naplóban" />
        {page && <span className="muted">{filtered ? `${page.filtered.toLocaleString('hu-HU')} / ${page.total.toLocaleString('hu-HU')}` : page.total.toLocaleString('hu-HU')} bejegyzés</span>}
        {filtered && <button type="button" className="link" onClick={() => { setAction(''); setFrom(''); setTo(''); setQ(''); }}>Szűrés törlése</button>}
      </div>
      {error && <p className="notice error">{error}</p>}
      <ol className="audit-list">
        {items.map((it) => (
          <li key={it.number} className={state?.bad_entry === it.number ? 'bad' : ''}>
            <button type="button" className="audit-row" aria-expanded={open === it.number} onClick={() => setOpen(open === it.number ? null : it.number)}>
              <span className="audit-no">#{it.number}</span>
              <span className="audit-ts">{formatTs(it.ts)}</span>
              <strong>{it.label}</strong>
              {it.summary && <span className="muted audit-sum">{it.summary}</span>}
              <span className="audit-actor">{ACTOR[it.actor] ?? it.actor}</span>
            </button>
            {open === it.number && (
              <div className="audit-detail">
                <dl>
                  <div><dt>Művelet</dt><dd className="mono">{it.action}</dd></div>
                  <div><dt>Időpont (UTC ms)</dt><dd className="mono">{it.ts}</dd></div>
                  <div><dt>Hash</dt><dd className="mono">{it.hash}</dd></div>
                  <div><dt>Előző hash</dt><dd className="mono">{it.prev}</dd></div>
                </dl>
                <pre className="audit-json">{JSON.stringify(it.details, null, 2)}</pre>
              </div>
            )}
          </li>
        ))}
      </ol>
      {page && items.length < page.filtered && (
        <button type="button" disabled={busy} onClick={() => void run(async () => {
          const next = await apiGet<Page>('/audit/entries', params(items.length));
          setMore((m) => [...m, ...next.items]);
        })}>Továbbiak ({(page.filtered - items.length).toLocaleString('hu-HU')})</button>
      )}
    </section>
  );
}
