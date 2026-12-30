import { useEffect, useState } from 'react';
import { apiGet, apiPost, downloadFile } from '../api';
import { formatBytes, formatTs } from '../format';
import { Modal, useAction } from './PeopleOps';
import { useApi } from './Views';

interface PackedFile { path: string; sha256: string; size: number; what: string }
interface Handover { file: string; sha256: string; size: number; created_at: number; giver: string; receiver: string; reference: string; files: PackedFile[]; exists: boolean }
interface Verify { ok: boolean; logged_sha256: string; current_sha256: string }

/** Packs the chosen reports for someone else: checked reports, the audit log, SHA256SUMS and a handover record. */
export function HandoverDialog({ reports, exports = [], onClose, onDone }: { reports: string[]; exports?: string[]; onClose(): void; onDone(): void }) {
  const [giver, setGiver] = useState('');
  // the giver starts as the case's name on the reports, with the role (Ügyek → Ez az ügy)
  const { data: caseMeta } = useApi<{ author_name: string; role_label: string; reference: string }>('/case');
  useEffect(() => {
    if (!caseMeta) return;
    setGiver((g) => g || (caseMeta.author_name ? `${caseMeta.author_name} (${caseMeta.role_label.toLocaleLowerCase('hu')})` : ''));
    setReference((r) => r || caseMeta.reference);
  }, [caseMeta]);
  const [receiver, setReceiver] = useState('');
  const [reference, setReference] = useState('');
  const [note, setNote] = useState('');
  const [audit, setAudit] = useState(true);
  const [made, setMade] = useState<Handover | null>(null);
  const { busy, error, run } = useAction();

  if (made) {
    return (
      <Modal title="Elkészült az átadási csomag" onClose={onClose} wide>
        <p>{made.files.length} fájl, {formatBytes(made.size)}. A csomag az ügy <code>atadas/</code> mappájába került, a hash-e az audit-naplóba.</p>
        <dl className="report-facts">
          <div><dt>Fájl</dt><dd className="mono">{made.file}</dd></div>
          <div><dt>A csomag SHA-256-ja</dt><dd className="mono">{made.sha256}</dd></div>
        </dl>
        <p className="muted">A jegyzőkönyvben a csomag hash-ének egy üres sor van fenntartva (a fájl a saját hash-ét nem tartalmazhatja): átadáskor ezt a fenti értéket kell beírni.</p>
        {error && <p className="notice error" role="alert">{error}</p>}
        <div className="actions">
          <button type="button" onClick={onClose}>Bezárás</button>
          <button type="button" className="primary" disabled={busy} onClick={() => void run(async () => { await downloadFile(`/handovers/${encodeURIComponent(made.file)}`, made.file); })}>Letöltés</button>
        </div>
      </Modal>
    );
  }
  return (
    <Modal title="Átadási csomag" onClose={onClose}>
      <p>
        ZIP-fájl {[reports.length ? `${reports.length} jelentéssel` : '', exports.length ? `${exports.length} táblázattal` : ''].filter(Boolean).join(' és ')},
        átadás-átvételi jegyzőkönyvvel (nyomtatható, aláírási helyekkel) és SHA256SUMS.txt hash-jegyzékkel.
        Csak a készítéskori hash-sel egyező fájl kerülhet bele.
      </p>
      <label className="field">Ügyszám / hivatkozás<input value={reference} maxLength={200} onChange={(e) => setReference(e.target.value)} placeholder="pl. B-123/2026" /></label>
      <label className="field">Átadó<input value={giver} maxLength={200} onChange={(e) => setGiver(e.target.value)} placeholder="név, beosztás" /></label>
      <label className="field">Átvevő<input value={receiver} maxLength={200} onChange={(e) => setReceiver(e.target.value)} placeholder="név, szerv" /></label>
      <label className="field">Megjegyzés<textarea value={note} rows={3} maxLength={4000} onChange={(e) => setNote(e.target.value)} /></label>
      <label className="check"><input type="checkbox" checked={audit} onChange={(e) => setAudit(e.target.checked)} /> Az ügy audit-naplója is (ellenőrzési jegyzékkel)</label>
      {error && <p className="notice error" role="alert">{error}</p>}
      <div className="actions">
        <button type="button" onClick={onClose}>Mégse</button>
        <button type="button" className="primary" disabled={busy} onClick={() => void run(async () => {
          setMade(await apiPost<Handover>('/handovers', { reports, exports, include_audit: audit, giver, receiver, reference, note }));
          onDone();
        })}>{busy ? 'Készül…' : 'Csomag készítése'}</button>
      </div>
    </Modal>
  );
}

/** The packages made so far (from the audit log), to download again or check. */
export function HandoverList({ revision }: { revision: number }) {
  const { data, error } = useApi<Handover[]>('/handovers', { r: revision });
  const [checks, setChecks] = useState<Record<string, Verify | 'busy' | string>>({});
  const { error: actionError, run } = useAction();
  if (error) return <p className="notice error">{error}</p>;
  if (!data || data.length === 0) return null;
  const verify = async (name: string) => {
    setChecks((c) => ({ ...c, [name]: 'busy' }));
    try {
      const result = await apiGet<Verify>(`/handovers/${encodeURIComponent(name)}/verify`);
      setChecks((c) => ({ ...c, [name]: result }));
    } catch (e) {
      setChecks((c) => ({ ...c, [name]: e instanceof Error ? e.message : String(e) }));
    }
  };
  return (
    <section className="handovers">
      <h3>Átadási csomagok</h3>
      {actionError && <p className="notice error" role="alert">{actionError}</p>}
      <table>
        <thead><tr><th>Készült</th><th>Hivatkozás</th><th>Átvevő</th><th>Fájlok</th><th>Méret</th><th>SHA-256</th><th /></tr></thead>
        <tbody>
          {data.map((h) => {
            const c = checks[h.file];
            return (
              <tr key={h.file}>
                <td>{formatTs(h.created_at)}</td>
                <td>{h.reference || '—'}</td>
                <td>{h.receiver || '—'}{h.giver && <div className="muted">átadó: {h.giver}</div>}</td>
                <td>{h.files.length}</td>
                <td>{formatBytes(h.size)}</td>
                <td className="mono" title={h.sha256}>{h.sha256.slice(0, 16)}…</td>
                <td className="report-actions">
                  {!h.exists ? <span className="notice error">a fájl hiányzik</span> : (
                    <>
                      <button type="button" onClick={() => void run(async () => { await downloadFile(`/handovers/${encodeURIComponent(h.file)}`, h.file); })}>Letöltés</button>
                      <button type="button" disabled={c === 'busy'} onClick={() => void verify(h.file)}>Ellenőrzés</button>
                      {c && c !== 'busy' && (typeof c === 'string' ? <span className="notice error">{c}</span>
                        : c.ok ? <span className="ok">✓ egyezik</span> : <span className="notice error">✗ a fájl megváltozott</span>)}
                    </>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </section>
  );
}
