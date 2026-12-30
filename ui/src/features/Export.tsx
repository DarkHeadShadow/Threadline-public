import { useEffect, useRef, useState } from 'react';
import { apiGet, apiPost, downloadFile, type ReportVerify } from '../api';
import { formatBytes, formatTs } from '../format';
import { useAction } from './PeopleOps';
import { useApi } from './Views';

export type ExportKind = 'timeline' | 'search' | 'marks' | 'keyword' | 'calls' | 'entities' | 'images' | 'chronology';
export interface ExportRequest { kind: ExportKind; [key: string]: unknown }
interface ExportDone { file: string; sha256: string; size: number; rows: number; created_at: number; kind: string; title: string; format: string; filters: Record<string, unknown>; exists: boolean }

/** Drops empty values, so the request carries only the filters that are set. */
function clean(request: ExportRequest): ExportRequest {
  return Object.fromEntries(Object.entries(request).filter(([, v]) => v !== undefined && v !== null && v !== '' && !(Array.isArray(v) && !v.length))) as ExportRequest;
}

/** "⤓ Táblázat": the view as Excel or CSV, with the same filters. The file is downloaded and also kept in the case, logged. */
export function ExportMenu({ request, disabled = false, label = '⤓ Táblázat' }: { request: ExportRequest; disabled?: boolean; label?: string }) {
  const [open, setOpen] = useState(false);
  const [done, setDone] = useState<ExportDone | null>(null);
  const { busy, error, run } = useAction();
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false); };
    document.addEventListener('mousedown', close);
    return () => document.removeEventListener('mousedown', close);
  }, [open]);
  useEffect(() => { setDone(null); }, [JSON.stringify(request)]); // eslint-disable-line react-hooks/exhaustive-deps
  const make = (format: 'xlsx' | 'csv') => void run(async () => {
    setOpen(false);
    setDone(null);
    const made = await apiPost<ExportDone>('/exports', { ...clean(request), format });
    await downloadFile(`/exports/${encodeURIComponent(made.file)}`, made.file);
    setDone(made);
  });
  return (
    <div className="export-menu" ref={box}>
      <button type="button" disabled={disabled || busy} aria-haspopup="menu" aria-expanded={open} title="A nézet táblázatként (Excel / CSV), ugyanezekkel a szűrőkkel"
        onClick={() => setOpen((o) => !o)}>{busy ? 'Exportálás…' : label}</button>
      {open && (
        <div className="export-pop" role="menu">
          <button type="button" role="menuitem" onClick={() => make('xlsx')}><strong>Excel (.xlsx)</strong><span className="muted">dátumcellák, szűrhető fejléc, „Forrás” lap</span></button>
          <button type="button" role="menuitem" onClick={() => make('csv')}><strong>CSV</strong><span className="muted">pontosvesszővel tagolt, UTF-8</span></button>
        </div>
      )}
      {done && <span className="ok export-done" title={`SHA-256: ${done.sha256}`}>✓ {done.rows.toLocaleString('hu-HU')} sor · az ügyben is megőrizve</span>}
      {error && <span className="notice error" role="alert">{error}</span>}
    </div>
  );
}

const KIND_LABEL: Record<string, string> = {
  timeline: 'Idővonal', search: 'Keresés', marks: 'Megjelöltek', keyword: 'Kulcsszavak', calls: 'Hívások', entities: 'Kinyert adatok', images: 'Képek metaadatai', chronology: 'Kronológia',
};

/** On the reports page: the spreadsheets made so far (from the audit log), downloadable and checkable. */
export function ExportList({ picked = [], onPick }: { picked?: string[]; onPick?(files: string[]): void }) {
  const { data, error } = useApi<ExportDone[]>('/exports');
  const [checks, setChecks] = useState<Record<string, ReportVerify | 'busy' | string>>({});
  const { error: downloadError, run } = useAction();
  const verify = async (name: string) => {
    setChecks((c) => ({ ...c, [name]: 'busy' }));
    try {
      const result = await apiGet<ReportVerify>(`/exports/${encodeURIComponent(name)}/verify`);
      setChecks((c) => ({ ...c, [name]: result }));
    } catch (e) {
      setChecks((c) => ({ ...c, [name]: e instanceof Error ? e.message : String(e) }));
    }
  };
  if (error) return <p className="notice error">{error}</p>;
  if (!data?.length) return null;
  return (
    <>
      <h3>Táblázatok (exportok)</h3>
      <p className="muted">A nézetekből készített Excel- és CSV-fájlok. Az ügy <code>exports</code> mappájában vannak; a lenyomatuk az audit-naplóban.</p>
      {downloadError && <p className="notice error" role="alert">{downloadError}</p>}
      <table>
        <thead><tr>{onPick && <th />}<th>Készült</th><th>Tartalom</th><th>Formátum</th><th>Sor</th><th>Méret</th><th>SHA-256</th><th /></tr></thead>
        <tbody>
          {data.map((e) => {
            const check = checks[e.file];
            return (
              <tr key={e.file}>
                {onPick && <td><input type="checkbox" aria-label={`${e.file} kijelölése átadáshoz`} disabled={!e.exists} checked={picked.includes(e.file)}
                  onChange={(ev) => onPick(ev.target.checked ? [...picked, e.file] : picked.filter((x) => x !== e.file))} /></td>}
                <td>{formatTs(e.created_at)}</td>
                <td>{e.title || KIND_LABEL[e.kind] || e.kind}</td>
                <td>{e.format === 'xlsx' ? 'Excel' : 'CSV'}</td>
                <td>{e.rows.toLocaleString('hu-HU')}</td>
                <td>{formatBytes(e.size)}</td>
                <td className="mono" title={e.sha256}>{e.sha256.slice(0, 16)}…</td>
                <td className="report-actions">
                  {!e.exists ? <span className="notice error">a fájl hiányzik</span> : (
                    <>
                      <button type="button" onClick={() => void run(async () => { await downloadFile(`/exports/${encodeURIComponent(e.file)}`, e.file); })}>Letöltés</button>
                      <button type="button" disabled={check === 'busy'} onClick={() => void verify(e.file)}>Ellenőrzés</button>
                      {check && check !== 'busy' && (typeof check === 'string'
                        ? <span className="notice error">{check}</span>
                        : check.ok ? <span className="ok">✓ egyezik</span>
                          : <span className="notice error" title={`rögzített: ${check.logged_sha256}\njelenlegi: ${check.current_sha256}`}>✗ a fájl megváltozott</span>)}
                    </>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </>
  );
}
