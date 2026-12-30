import { useEffect, useRef, useState } from 'react';
import { apiGet, apiPost, type BrowseListing, type ImportInspect, type ImportJob, type Status } from '../api';
import { formatBytes, PLATFORM_LABEL } from '../format';
import { useStore } from '../store';
import { Modal, useAction } from './PeopleOps';

const IMPORTER_LABEL: Record<string, string> = {
  ...PLATFORM_LABEL, contacts: 'Névjegyek', email: 'E-mail (mbox / EML)', messenger: 'Facebook Messenger', whatsapp: 'WhatsApp-export',
  telegram: 'Telegram-export',
};
const importerLabel = (kind: string) => IMPORTER_LABEL[kind] ?? kind;

const STAGE_LABEL: Record<string, string> = {
  hash: 'Ujjlenyomat (SHA-256) számítása…', backup: 'Biztonsági mentés az ügyről…', read: 'A mentés beolvasása…',
  store: 'Üzenetek tárolása…', finish: 'Befejezés…',
};
const STATUS_LABEL: Record<ImportJob['status'], string> = { running: 'Folyamatban', done: 'Kész', error: 'Hiba', password_required: 'Jelszó szükséges' };

/** Polls the import jobs while this view is open, and refreshes the rest of the app once a job finishes. */
function useImportJobs(): ImportJob[] {
  const [jobs, setJobs] = useState<ImportJob[]>([]);
  const bump = useStore((s) => s.bump);
  useEffect(() => {
    let active = true;
    let wasRunning = new Set<string>();
    const tick = () => {
      apiGet<ImportJob[]>('/imports').then((list) => {
        if (!active) return;
        const runningNow = new Set(list.filter((j) => j.status === 'running').map((j) => j.id));
        if ([...wasRunning].some((id) => !runningNow.has(id))) bump(); // a job just left "running": refresh counts and lists
        wasRunning = runningNow;
        setJobs(list);
      }).catch(() => undefined);
    };
    tick();
    const interval = setInterval(tick, 1000);
    return () => { active = false; clearInterval(interval); };
  }, [bump]);
  return jobs;
}

/** Browses this machine's filesystem (read-only): the fallback when the system's own picker is not available. */
export function BrowseDialog({ onClose, onPick }: { onClose(): void; onPick(paths: string[]): void }) {
  const [location, setLocation] = useState('');
  const [data, setData] = useState<BrowseListing | null>(null);
  const [error, setError] = useState('');
  const [picked, setPicked] = useState<string[]>([]);
  useEffect(() => {
    let active = true;
    setData(null);
    apiGet<BrowseListing>('/browse', { path: location })
      .then((listing) => { if (active) { setData(listing); setError(''); } })
      .catch((e: unknown) => { if (active) setError(e instanceof Error ? e.message : String(e)); });
    return () => { active = false; };
  }, [location]);
  const toggle = (path: string) => setPicked((cur) => cur.includes(path) ? cur.filter((p) => p !== path) : [...cur, path]);
  return (
    <Modal title="Mentés tallózása" onClose={onClose} wide>
      <p className="muted mono">{data?.path || 'Meghajtók'}</p>
      {error && <p className="notice error" role="alert">{error}</p>}
      {!data && !error && <p className="notice">Betöltés…</p>}
      {data && (
        <ul className="browse-list">
          {data.parent !== null && <li className="browse-row"><button type="button" className="link" onClick={() => setLocation(data.parent!)}>⬆ feljebb</button></li>}
          {data.entries.map((e) => (
            <li key={e.path} className="browse-row">
              <label><input type="checkbox" checked={picked.includes(e.path)} onChange={() => toggle(e.path)} /> <span aria-hidden="true">{e.is_dir ? '📁' : '📄'}</span> {e.name}</label>
              {e.is_dir && <button type="button" className="link" onClick={() => setLocation(e.path)}>megnyitás</button>}
            </li>
          ))}
          {!data.entries.length && <li className="muted">Üres mappa.</li>}
        </ul>
      )}
      <div className="actions">
        <button type="button" onClick={onClose}>Mégse</button>
        <button type="button" className="primary" disabled={!picked.length} onClick={() => { onPick(picked); onClose(); }}>Kiválasztás ({picked.length})</button>
      </div>
    </Modal>
  );
}

/** What the program recognises in the chosen paths: asked again (debounced) whenever they change. */
function useInspect(paths: string[], password: string): { data: ImportInspect | null; loading: boolean } {
  const [state, setState] = useState<{ data: ImportInspect | null; loading: boolean }>({ data: null, loading: false });
  const key = JSON.stringify([paths, password]);
  useEffect(() => {
    if (!paths.length) { setState({ data: null, loading: false }); return; }
    let active = true;
    setState((s) => ({ ...s, loading: true }));
    const timer = setTimeout(() => {
      apiPost<ImportInspect>('/imports/inspect', { paths, password: password || undefined })
        .then((data) => { if (active) setState({ data, loading: false }); })
        .catch((e: unknown) => { if (active) setState({ data: { importer: null, files: 0, size: 0, requires_password: false, previously_imported: false, error: e instanceof Error ? e.message : String(e) }, loading: false }); });
    }, 400);
    return () => { active = false; clearTimeout(timer); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  return state;
}

function JobProgress({ job }: { job: ImportJob }) {
  const p = job.progress ?? {};
  const total = p.total ?? null;
  const share = total ? Math.min(1, (p.conversations ?? 0) / total) : null;
  return (
    <div className="import-progress">
      <div className="import-stage">{STAGE_LABEL[job.stage ?? ''] ?? 'Indul…'}</div>
      {job.stage === 'store' && (
        <>
          <div className={`progress-bar ${share === null ? 'indeterminate' : ''}`} role="progressbar" aria-valuemin={0} aria-valuemax={100}
            aria-valuenow={share === null ? undefined : Math.round(share * 100)}>
            <span style={share === null ? undefined : { width: `${share * 100}%` }} />
          </div>
          <div className="muted">
            {(p.conversations ?? 0).toLocaleString('hu-HU')}{total ? ` / ${total.toLocaleString('hu-HU')}` : ''} beszélgetés ·{' '}
            {(p.messages ?? 0).toLocaleString('hu-HU')} új üzenet{p.skipped ? ` · ${p.skipped.toLocaleString('hu-HU')} már megvolt` : ''} ·{' '}
            {(p.attachments ?? 0).toLocaleString('hu-HU')} fájl
            {p.current && <> · most: <span className="import-current">{p.current}</span></>}
          </div>
        </>
      )}
      {job.stage !== 'store' && <div className="progress-bar indeterminate"><span /></div>}
    </div>
  );
}

function JobCard({ job }: { job: ImportJob }) {
  const openPerson = useStore((s) => s.openPerson);
  const r = job.result;
  const others = (job.persons ?? []).filter((p) => !p.is_owner);
  return (
    <div className={`import-job ${job.status}`}>
      <div className="import-job-head">
        <strong>{STATUS_LABEL[job.status]}</strong>
        {r && <span className="muted">{importerLabel(r.importer)}</span>}
        <span className="mono import-paths" title={job.paths.join('\n')}>{job.paths.join(' · ')}</span>
      </div>
      {job.status === 'running' && <JobProgress job={job} />}
      {job.status === 'error' && <p className="notice error">{job.error}</p>}
      {job.status === 'done' && r && (r.duplicate
        ? <p className="muted">Ez a forrás (azonos SHA-256) már korábban be lett töltve: nem változott semmi.</p>
        : <>
          <p>
            {r.conversations.toLocaleString('hu-HU')} beszélgetés, <strong>{r.messages.toLocaleString('hu-HU')} új üzenet</strong>
            {r.messages_skipped ? ` (${r.messages_skipped.toLocaleString('hu-HU')} már megvolt)` : ''}
            {r.attachments_stored ? `, ${r.attachments_stored.toLocaleString('hu-HU')} fájl` : ''}
            {r.attachments_added ? ` (ebből ${r.attachments_added.toLocaleString('hu-HU')} korábbi üzenet pótlása)` : ''}
            {r.attachments_missing || r.attachments_omitted ? ` (hiányzik: ${(r.attachments_missing + r.attachments_omitted).toLocaleString('hu-HU')})` : ''}
            {r.reactions ? `, ${r.reactions.toLocaleString('hu-HU')} reakció` : ''}
            {r.contacts ? `, ${r.contacts.toLocaleString('hu-HU')} névjegy` : ''}.
          </p>
          {others.length > 0 && (
            <div className="import-persons">
              <span className="muted">Személyek ({job.persons_total ?? others.length}):</span>
              {others.map((p) => (
                <button key={p.id} type="button" className="chip" onClick={() => openPerson(p.id, p.name)} title="Az idővonal megnyitása">
                  {p.name} <span className="count">{p.messages.toLocaleString('hu-HU')}</span>
                </button>
              ))}
              {(job.persons_total ?? 0) > (job.persons?.length ?? 0) && <span className="muted">… és még {(job.persons_total ?? 0) - (job.persons?.length ?? 0)}</span>}
            </div>
          )}
        </>)}
      {job.backup_path && <p className="muted import-backup">Biztonsági mentés az importálás előtt: <span className="mono">{job.backup_path}</span></p>}
    </div>
  );
}

export function ImportView() {
  const { data: status } = useApiStatus();
  const [paths, setPaths] = useState('');
  const [owners, setOwners] = useState('');
  const [timezone, setTimezone] = useState('Europe/Budapest');
  const [password, setPassword] = useState('');
  const [backup, setBackup] = useState(true);
  const [browsing, setBrowsing] = useState(false);
  const [picking, setPicking] = useState(false);
  const { busy, error, run } = useAction();
  const jobs = useImportJobs();
  const passwordRef = useRef<HTMLInputElement>(null);
  const pathList = paths.split('\n').map((p) => p.trim()).filter(Boolean);
  const { data: seen, loading: inspecting } = useInspect(pathList, password);
  const native = status?.native_picker ?? false;

  const addPaths = (picked: string[]) => setPaths((cur) => {
    const existing = cur.split('\n').map((p) => p.trim()).filter(Boolean);
    return [...existing, ...picked.filter((p) => !existing.includes(p))].join('\n');
  });
  const pick = (mode: 'files' | 'folder') => {
    if (!native) { setBrowsing(true); return; }
    setPicking(true);
    apiPost<{ paths: string[] }>('/pick', { mode }).then((r) => addPaths(r.paths)).catch(() => setBrowsing(true)).finally(() => setPicking(false));
  };

  const submit = () => run(async () => {
    if (!pathList.length) return;
    const ownerNames = owners.split(',').map((o) => o.trim()).filter(Boolean);
    const job = await apiPost<ImportJob>('/imports', { paths: pathList, owner_names: ownerNames, timezone, password: password || undefined, backup });
    if (job.status === 'password_required') { passwordRef.current?.focus(); return; }
    setPaths('');
    setPassword('');
  });

  const ready = !!seen?.importer && !inspecting;
  return (
    <div className="panel-pad import-view">
      <h2>Importálás</h2>
      <p className="muted">Válaszd ki a mentést: egy exportált ZIP-et, mappát vagy egy darabolt mentés összes részét. A program a fájlokat csak olvassa, és ugyanazt a forrást (azonos SHA-256) kétszer nem tölti be.</p>

      <div className="import-pick">
        <button type="button" onClick={() => pick('files')} disabled={picking}>📄 Fájl(ok) kiválasztása…</button>
        <button type="button" onClick={() => pick('folder')} disabled={picking}>📁 Mappa kiválasztása…</button>
        {picking && <span className="muted">A választóablak nyitva…</span>}
      </div>
      {browsing && <BrowseDialog onClose={() => setBrowsing(false)} onPick={addPaths} />}
      <label className="field">Elérési út(ak) — soronként egy; be is írhatod vagy illesztheted
        <textarea rows={Math.min(6, Math.max(2, pathList.length + 1))} value={paths} onChange={(e) => setPaths(e.target.value)}
          placeholder={String.raw`C:\mentesek\facebook-export.zip`} spellCheck={false} />
      </label>

      {pathList.length > 0 && (
        <div className={`import-inspect ${seen?.importer ? 'ok' : seen ? 'bad' : ''}`} aria-live="polite">
          {inspecting && <span className="muted">Vizsgálat…</span>}
          {!inspecting && seen && (seen.importer
            ? <>✓ Felismerve: <strong>{importerLabel(seen.importer)}</strong> · {seen.files.toLocaleString('hu-HU')} fájl · {formatBytes(seen.size)}</>
            : seen.requires_password ? <>🔒 A mentés titkosított: add meg a jelszavát. ({formatBytes(seen.size)})</>
              : <>✗ {seen.error}</>)}
          {!inspecting && seen?.previously_imported && <div className="muted">Ugyanez az útvonal már szerepel a forrásoknál. Ha a fájl nem változott, az importálás nem tölt be semmit.</div>}
        </div>
      )}
      {(seen?.requires_password || password) && (
        <label className="field">A mentés jelszava
          <input ref={passwordRef} type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="off" />
        </label>
      )}

      <details className="import-options">
        <summary>További beállítások</summary>
        <label className="field">Tulajdonos neve (ha a program nem ismerné fel; több fiók esetén vesszővel elválasztva)
          <input value={owners} onChange={(e) => setOwners(e.target.value)} placeholder="Teszt Elek" />
        </label>
        <label className="field">Időzóna (a jelzés nélküli időbélyegekhez)
          <input value={timezone} onChange={(e) => setTimezone(e.target.value)} />
        </label>
      </details>
      <label className="check-inline">
        <input type="checkbox" checked={backup} onChange={(e) => setBackup(e.target.checked)} />
        Biztonsági mentés az ügyről importálás előtt (adatbázis + audit-napló, az ügy mappája mellé) — ajánlott
      </label>
      {error && <p className="notice error" role="alert">{error}</p>}
      <div className="import-go">
        <button type="button" className="primary" disabled={busy || !ready} onClick={() => void submit()}>Importálás indítása</button>
      </div>

      <h3>Importálások ebben a munkamenetben</h3>
      {!jobs.length && <p className="notice">Még nem volt importálás. A korábban betöltöttek a „Források” között vannak.</p>}
      {jobs.map((j) => <JobCard key={j.id || j.paths.join(',')} job={j} />)}
    </div>
  );
}

function useApiStatus(): { data: Status | null } {
  const [data, setData] = useState<Status | null>(null);
  useEffect(() => { apiGet<Status>('/status').then(setData).catch(() => undefined); }, []);
  return { data };
}
