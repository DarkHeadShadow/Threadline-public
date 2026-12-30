import { useEffect, useState } from 'react';
import { apiPost, type Status } from '../api';
import { formatRange, formatTs } from '../format';
import { useStore } from '../store';
import { Modal, useAction } from './PeopleOps';
import { useApi } from './Views';

type StatusId = 'active' | 'suspended' | 'closed';
type RoleId = 'investigator' | 'analyst';
export interface CaseMeta {
  path: string; folder: string; title: string; reference: string; status: StatusId; status_label: string; description: string;
  author_name: string; author_role: RoleId; role_label: string; statuses: Record<StatusId, string>; roles: Record<RoleId, string>;
}
interface CaseInfo {
  path: string; name: string; exists: boolean; current: boolean; opened_at: number; messages: number | null; schema: number | null;
  first_ts: number | null; last_ts: number | null; title: string; reference: string; status: StatusId | ''; status_label: string;
  author_name: string; author_role: string; role_label: string; error: string;
}
interface Cases { current: string; name: string; can_switch: boolean; cases: CaseInfo[] }

const STATUS_ICON: Record<string, string> = { active: '●', suspended: '⏸', closed: '✔' };

function StatusBadge({ status, label }: { status: string; label: string }) {
  return <span className={`case-status ${status || 'unknown'}`}>{STATUS_ICON[status] ?? '?'} {label || 'ismeretlen'}</span>;
}

/** The parent folder of a path ("D:\\Ügyek\\a.threadline" -> "D:\\Ügyek"). */
const parentOf = (path: string) => path.replace(/[\\/][^\\/]*$/, '');
/** A folder name from a title / reference: letters, digits, dash. */
const folderName = (text: string) => text.normalize('NFD').replace(/\p{M}/gu, '').replace(/[^A-Za-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 60);

/** The title bar: the open case (with its status) and the New case button. */
export function CaseButtons() {
  const { data } = useApi<CaseMeta>('/case');
  const setSection = useStore((s) => s.setSection);
  const [creating, setCreating] = useState(false);
  return (
    <>
      <button type="button" className="case-button" title={data ? `${data.path}\nAz ügy adatai és a korábbi ügyek` : 'Ügyek'} onClick={() => setSection('cases')}>
        📁 {data ? (data.reference || data.folder) : '…'}
        {data && data.status !== 'active' && <> <StatusBadge status={data.status} label={data.status_label} /></>}
        <span aria-hidden="true"> ▾</span>
      </button>
      <button type="button" className="case-button new" onClick={() => setCreating(true)} title="Új, üres ügy létrehozása és megnyitása">＋ Új ügy</button>
      {creating && <NewCaseDialog onClose={() => setCreating(false)} />}
    </>
  );
}

/** A note above the content when the case is not in progress: the work can still go on, the status only describes it. */
export function CaseStatusBanner() {
  const { data } = useApi<CaseMeta>('/case');
  const setSection = useStore((s) => s.setSection);
  if (!data || data.status === 'active') return null;
  return (
    <div className={`case-banner ${data.status}`} role="status">
      <span>Ez az ügy <strong>{data.status_label.toLocaleLowerCase('hu')}</strong>. A munka ettől folytatható; minden módosítás naplózott.</span>
      <button type="button" onClick={() => setSection('cases')}>Az ügy adatai</button>
    </div>
  );
}

function Leaving({ name, onClose }: { name: string; onClose(): void }) {
  return (
    <Modal title="Ügyváltás" onClose={onClose}>
      <p>Megnyílik: <strong>{name}</strong>. Ez az ablak magától bezárul; az ügy saját ablakban indul, és ott folytatható, ahol abbahagytad.</p>
    </Modal>
  );
}

/** A new, empty case with its description; the name and role on the reports start from the open case's. */
export function NewCaseDialog({ onClose }: { onClose(): void }) {
  const { data: current } = useApi<CaseMeta>('/case');
  const { data: status } = useApi<Status>('/status');
  const [parent, setParent] = useState('');
  const [folder, setFolder] = useState('');
  const [folderTouched, setFolderTouched] = useState(false);
  const [reference, setReference] = useState('');
  const [description, setDescription] = useState('');
  const [author, setAuthor] = useState('');
  const [role, setRole] = useState<RoleId>('investigator');
  const [leaving, setLeaving] = useState('');
  const { busy, error, run } = useAction();
  useEffect(() => {
    if (!current) return;
    setParent((p) => p || parentOf(current.path));
    setAuthor((a) => a || current.author_name);
    setRole(current.author_role);
  }, [current]);
  useEffect(() => { if (!folderTouched) setFolder(folderName(reference)); }, [reference, folderTouched]);
  if (leaving) return <Leaving name={leaving} onClose={onClose} />;
  const pick = () => void run(async () => {
    const chosen = await apiPost<{ paths: string[] }>('/pick', { mode: 'folder' });
    if (chosen.paths[0]) setParent(chosen.paths[0]);
  });
  return (
    <Modal title="Új ügy" onClose={onClose} wide>
      <div className="case-form">
        <label className="field">Ügyszám<input value={reference} maxLength={80} onChange={(e) => setReference(e.target.value)} placeholder="pl. B-123/2026" autoFocus /></label>
        <span />
        <label className="field wide">Leírás (opcionális)<textarea value={description} rows={2} maxLength={2000} onChange={(e) => setDescription(e.target.value)} /></label>
        <label className="field">A vizsgálatot készítő neve<input value={author} maxLength={120} onChange={(e) => setAuthor(e.target.value)} placeholder="név" /></label>
        <label className="field">Szerepkör
          <select value={role} onChange={(e) => setRole(e.target.value as RoleId)}>
            {current && Object.entries(current.roles).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
          </select>
        </label>
        <label className="field wide">Hová (szülőmappa)
          <span className="case-row">
            <input value={parent} onChange={(e) => setParent(e.target.value)} placeholder="pl. D:\Ügyek" />
            {status?.native_picker && <button type="button" disabled={busy} onClick={pick}>Tallózás…</button>}
          </span>
        </label>
        <label className="field wide">A mappa neve
          <span className="case-row"><input value={folder} onChange={(e) => { setFolder(e.target.value); setFolderTouched(true); }} placeholder="pl. B-123-2026" /><span className="muted">.threadline</span></span>
        </label>
      </div>
      <p className="muted">Az új ügy üres; az Importálás oldalon tölthetsz be mentést. A most nyitott ügy bezárul, a munkád benne marad, és bármikor újra megnyitható.</p>
      {error && <p className="notice error" role="alert">{error}</p>}
      <div className="actions">
        <button type="button" onClick={onClose}>Mégse</button>
        <button type="button" className="primary" disabled={busy || !parent.trim() || !folder.trim() || !reference.trim()} onClick={() => void run(async () => {
          const made = await apiPost<{ name: string }>('/cases/open', {
            create: true, parent, name: folder, reference, description, author_name: author, author_role: role,
          });
          setLeaving(made.name);
        })}>{busy ? 'Létrehozás…' : 'Létrehozás és megnyitás'}</button>
      </div>
    </Modal>
  );
}

/** This case's description, editable. */
function CurrentCase() {
  const { data, error } = useApi<CaseMeta>('/case');
  const bump = useStore((s) => s.bump);
  const [form, setForm] = useState<Partial<CaseMeta>>({});
  const [saved, setSaved] = useState(false);
  const { busy, error: saveError, run } = useAction();
  useEffect(() => { if (data) setForm(data); }, [data]);
  if (error) return <p className="notice error">{error}</p>;
  if (!data) return <p className="notice">Betöltés…</p>;
  const set = (key: keyof CaseMeta) => (e: { target: { value: string } }) => { setForm((f) => ({ ...f, [key]: e.target.value })); setSaved(false); };
  const dirty = (['reference', 'status', 'description', 'author_name', 'author_role'] as const).some((k) => form[k] !== data[k]);
  return (
    <section className="case-card">
      <div className="case-card-head">
        <h3>Ez az ügy</h3>
        <StatusBadge status={data.status} label={data.status_label} />
        <span className="mono muted case-path">{data.path}</span>
      </div>
      <div className="case-form">
        <label className="field">Ügyszám<input value={form.reference ?? ''} maxLength={80} onChange={set('reference')} placeholder="pl. B-123/2026" /></label>
        <label className="field">Státusz
          <select value={form.status ?? 'active'} onChange={set('status')}>
            {Object.entries(data.statuses).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
          </select>
        </label>
        <label className="field">A vizsgálatot készítő neve<input value={form.author_name ?? ''} maxLength={120} onChange={set('author_name')} placeholder="név" /></label>
        <label className="field">Szerepkör
          <select value={form.author_role ?? 'investigator'} onChange={set('author_role')}>
            {Object.entries(data.roles).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
          </select>
        </label>
        <label className="field wide">Leírás<textarea value={form.description ?? ''} rows={3} maxLength={2000} onChange={set('description')} /></label>
      </div>
      <p className="muted">Az ügyszám, valamint a vizsgálatot készítő neve és szerepköre minden ezután készülő jelentés fejlécébe bekerül („A vizsgálatot készítő: Név (Vizsgáló)”), és az átadási csomag átadójaként is ez jelenik meg. A változtatások az audit-naplóba kerülnek.</p>
      {saveError && <p className="notice error" role="alert">{saveError}</p>}
      <div className="actions">
        {saved && <span className="ok">✓ Mentve</span>}
        <button type="button" disabled={!dirty || busy} onClick={() => setForm(data)}>Mégse</button>
        <button type="button" className="primary" disabled={!dirty || busy} onClick={() => void run(async () => {
          await apiPost('/case', { reference: form.reference, status: form.status, description: form.description,
            author_name: form.author_name, author_role: form.author_role });
          setSaved(true);
          bump();
        })}>Mentés</button>
      </div>
    </section>
  );
}

/** The Cases page: this case's description, the cases opened on this computer (with status), opening another one. */
export function CasesView() {
  const [revision, setRevision] = useState(0);
  const { data, error } = useApi<Cases>('/cases', { r: revision });
  const { data: status } = useApi<Status>('/status');
  const [filter, setFilter] = useState<'all' | StatusId>('all');
  const [path, setPath] = useState('');
  const [creating, setCreating] = useState(false);
  const [leaving, setLeaving] = useState('');
  const { busy, error: actionError, run } = useAction();
  const go = (target: string, label: string) => {
    if (!window.confirm(`A program bezárja ezt az ügyet, és megnyitja: ${label}.\n\nA munkád itt is megmarad, és az ügy bármikor újra megnyitható. Folytatod?`)) return;
    void run(async () => { setLeaving((await apiPost<{ name: string }>('/cases/open', { path: target })).name); });
  };
  const list = (data?.cases ?? []).filter((c) => filter === 'all' || c.status === filter);
  const count = (s: StatusId) => (data?.cases ?? []).filter((c) => c.status === s).length;
  return (
    <section className="panel-pad cases-view">
      <div className="case-card-head"><h2>Ügyek</h2><button type="button" className="primary" onClick={() => setCreating(true)}>＋ Új ügy</button></div>
      <CurrentCase />

      <h3>A gépen megnyitott ügyek</h3>
      {error && <p className="notice error">{error}</p>}
      {data && !data.can_switch && <p className="notice">Ebben az indítási módban az ügy nem váltható a felületről; indítsd a programot a Threadline parancsikonnal.</p>}
      <div className="seg-switch" role="tablist" aria-label="Státusz">
        {([['all', 'Mind', data?.cases.length ?? 0], ['active', 'Folyamatban', count('active')], ['suspended', 'Felfüggesztve', count('suspended')], ['closed', 'Lezárva', count('closed')]] as const).map(([id, label, n]) => (
          <button key={id} type="button" role="tab" aria-selected={filter === id} className={filter === id ? 'on' : ''} onClick={() => setFilter(id)}>{label} <span className="count">{n}</span></button>
        ))}
      </div>
      {data && (
        <table className="cases">
          <thead><tr><th>Állapot</th><th>Ügyszám</th><th>A vizsgálatot készítő</th><th className="num">Üzenet</th><th>Időszak</th><th>Utoljára megnyitva</th><th /></tr></thead>
          <tbody>
            {list.map((c) => (
              <tr key={c.path} className={c.current ? 'current' : ''}>
                <td>{c.exists && !c.error ? <StatusBadge status={c.status} label={c.status_label} /> : <span className="notice error">{c.exists ? c.error : 'a mappa nem található'}</span>}</td>
                <td><strong>{c.reference || c.name}</strong>{c.current && <span className="case-current"> · most nyitva</span>}
                  <div className="mono muted">{c.path}</div></td>
                <td>{c.author_name ? <>{c.author_name}<div className="muted">{c.role_label}</div></> : '—'}</td>
                <td className="num">{c.messages?.toLocaleString('hu-HU') ?? '—'}</td>
                <td>{c.first_ts ? formatRange(c.first_ts, c.last_ts) : '—'}</td>
                <td>{c.opened_at ? formatTs(c.opened_at) : '—'}</td>
                <td className="case-actions">
                  {!c.current && c.exists && !c.error && data.can_switch && <button type="button" disabled={busy} onClick={() => go(c.path, c.reference || c.name)}>Megnyitás</button>}
                  {!c.current && <button type="button" className="link" title="Csak a listáról veszi le; az ügy mappája megmarad" disabled={busy}
                    onClick={() => void run(async () => { await apiPost('/cases/forget', { path: c.path }); setRevision((r) => r + 1); })}>Levétel a listáról</button>}
                </td>
              </tr>
            ))}
            {!list.length && <tr><td colSpan={7} className="muted">Nincs ilyen ügy.</td></tr>}
          </tbody>
        </table>
      )}

      {data?.can_switch && (
        <section className="case-forms">
          <h3>Másik ügy megnyitása</h3>
          <div className="case-row">
            <input value={path} onChange={(e) => setPath(e.target.value)} placeholder="Az ügy mappája, pl. D:\Ügyek\minta.threadline" aria-label="Az ügy mappája" />
            {status?.native_picker && <button type="button" disabled={busy} onClick={() => void run(async () => {
              const chosen = await apiPost<{ paths: string[] }>('/pick', { mode: 'folder' });
              if (chosen.paths[0]) setPath(chosen.paths[0]);
            })}>Tallózás…</button>}
            <button type="button" className="primary" disabled={busy || !path.trim()} onClick={() => go(path, path)}>Megnyitás</button>
          </div>
        </section>
      )}
      {actionError && <p className="notice error" role="alert">{actionError}</p>}
      {creating && <NewCaseDialog onClose={() => setCreating(false)} />}
      {leaving && <Leaving name={leaving} onClose={() => setLeaving('')} />}
    </section>
  );
}
