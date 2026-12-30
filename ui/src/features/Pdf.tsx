import { useState } from 'react';
import { apiGet, apiPost, downloadFile, type ReportVerify } from '../api';
import { formatBytes } from '../format';
import { useAction } from './PeopleOps';
import { useApi } from './Views';

export interface ReportPdf { file: string; sha256: string; size: number; created_at: number; exists: boolean }

/** "PDF": makes the report's PDF (the browser on the machine prints it) and downloads it; once made, download and check. */
export function PdfButtons({ report, pdf, onMade }: { report: string; pdf?: ReportPdf | null; onMade?(pdf: ReportPdf): void }) {
  const { data: available } = useApi<{ available: boolean; browser: string }>('/pdf/available');
  const [made, setMade] = useState<ReportPdf | null>(pdf ?? null);
  const [check, setCheck] = useState<ReportVerify | string | null>(null);
  const { busy, error, run } = useAction();
  const path = `/reports/${encodeURIComponent(report)}/pdf`;
  const current = made ?? pdf ?? null;
  if (current?.exists) {
    return (
      <span className="pdf-buttons">
        <button type="button" disabled={busy} title={`${current.file} · ${formatBytes(current.size)}\nSHA-256: ${current.sha256}`}
          onClick={() => void run(async () => { await downloadFile(path, current.file); })}>PDF letöltése</button>
        <button type="button" disabled={busy} onClick={() => void run(async () => {
          try { setCheck(await apiGet<ReportVerify>(`${path}/verify`)); } catch (e) { setCheck(e instanceof Error ? e.message : String(e)); }
        })}>PDF ellenőrzése</button>
        {check && (typeof check === 'string' ? <span className="notice error">{check}</span>
          : check.ok ? <span className="ok">✓ egyezik</span> : <span className="notice error" title={`rögzített: ${check.logged_sha256}\njelenlegi: ${check.current_sha256}`}>✗ a PDF megváltozott</span>)}
        {error && <span className="notice error" role="alert">{error}</span>}
      </span>
    );
  }
  return (
    <span className="pdf-buttons">
      <button type="button" disabled={busy || available?.available === false}
        title={available?.available === false ? 'PDF-hez Microsoft Edge, Google Chrome vagy Chromium kell a gépen.' : 'A jelentés PDF-változata; a hash-e az audit-naplóba kerül'}
        onClick={() => void run(async () => {
          const result = await apiPost<ReportPdf>(path);
          setMade(result);
          onMade?.(result);
          await downloadFile(path, result.file);
        })}>{busy ? 'PDF készül…' : 'PDF készítése'}</button>
      {error && <span className="notice error" role="alert">{error}</span>}
    </span>
  );
}
