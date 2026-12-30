import { useState } from 'react';
import { apiGet, apiPost } from '../api';
import { formatBytes, formatTs } from '../format';
import { useAction } from './PeopleOps';
import { useApi } from './Views';

interface Backup {
  name: string; created_at: number; size: number; schema: number | null; messages: number | null; audit_entries: number | null;
  has_blobs: boolean; unexpected: string[]; error: string;
}
interface Check { name: string; ok: boolean; integrity: string; audit_ok: boolean | null; audit_entries: number | null; audit_error: string; db_sha256: string }

/** The case's backups next to its folder: what each holds, a check, a new one, and deleting old ones (confirmed, logged). */
export function BackupsPanel() {
  const [revision, setRevision] = useState(0);
  const { data, error } = useApi<Backup[]>('/backups', { r: revision });
  const [checks, setChecks] = useState<Record<string, Check | 'busy' | string>>({});
  const [made, setMade] = useState('');
  const { busy, error: actionError, run } = useAction();

  const check = async (name: string) => {
    setChecks((c) => ({ ...c, [name]: 'busy' }));
    try {
      const result = await apiGet<Check>(`/backups/${encodeURIComponent(name)}/check`);
      setChecks((c) => ({ ...c, [name]: result }));
    } catch (e) {
      setChecks((c) => ({ ...c, [name]: e instanceof Error ? e.message : String(e) }));
    }
  };
  const remove = (b: Backup, newest: boolean) => {
    const lines = [
      `Véglegesen törlöd ezt a biztonsági mentést?`, '', b.name,
      `${formatBytes(b.size)} · séma v${b.schema ?? '?'} · ${b.messages?.toLocaleString('hu-HU') ?? '?'} üzenet · ${formatTs(b.created_at)}`, '',
      newest ? 'FIGYELEM: ez a legfrissebb mentés.' : '',
      'A törlés nem vonható vissza; a mentés adatbázisának hash-e az audit-naplóba kerül.',
    ];
    if (!window.confirm(lines.filter((l, i) => l || i < 5).join('\n'))) return;
    void run(async () => { await apiPost(`/backups/${encodeURIComponent(b.name)}/delete`, {}); setRevision((r) => r + 1); });
  };

  return (
    <section className="backups-panel">
      <h3>Biztonsági mentések</h3>
      <p className="muted">
        Az ügy mappája mellett lévő <code>…mentes-…</code> mappák: az adatbázis és az audit-napló másolata (a csatolmányok nem, azok csak
        bővülnek). Importálás előtt a program magától készít ilyet. A lista megtekintése és az ellenőrzés semmit nem ír a mentésekbe.
      </p>
      <div className="backups-actions">
        <button type="button" disabled={busy} onClick={() => void run(async () => {
          const result = await apiPost<{ name: string }>('/backups', {});
          setMade(result.name);
          setRevision((r) => r + 1);
        })}>{busy ? 'Folyamatban…' : 'Mentés most'}</button>
        {made && <span className="ok">✓ Elkészült: <code>{made}</code></span>}
      </div>
      {(error || actionError) && <p className="notice error" role="alert">{error || actionError}</p>}
      {data && data.length === 0 && <p className="notice">Még nincs biztonsági mentés.</p>}
      {data && data.length > 0 && (
        <>
          <p className="muted">{data.length} mentés, összesen {formatBytes(data.reduce((a, b) => a + b.size, 0))}.</p>
          <table className="backups">
            <thead><tr><th>Mappa</th><th>Időpont</th><th className="num">Méret</th><th className="num">Séma</th><th className="num">Üzenet</th><th className="num">Audit</th><th /></tr></thead>
            <tbody>
              {data.map((b, i) => {
                const c = checks[b.name];
                return (
                  <tr key={b.name}>
                    <td className="mono">{b.name}{b.has_blobs && <div className="muted">csatolmány-másolattal (régi mentés)</div>}{b.error && <div className="notice error">{b.error}</div>}</td>
                    <td>{formatTs(b.created_at)}</td>
                    <td className="num">{formatBytes(b.size)}</td>
                    <td className="num">{b.schema !== null ? `v${b.schema}` : '—'}</td>
                    <td className="num">{b.messages?.toLocaleString('hu-HU') ?? '—'}</td>
                    <td className="num">{b.audit_entries ?? '—'}</td>
                    <td className="report-actions">
                      <button type="button" disabled={c === 'busy'} onClick={() => void check(b.name)}>{c === 'busy' ? 'Ellenőrzés…' : 'Ellenőrzés'}</button>
                      <button type="button" className="danger" disabled={busy || b.unexpected.length > 0}
                        title={b.unexpected.length ? `A mappában más fájl is van (${b.unexpected.join(', ')}); a program nem törli.` : 'A mentés végleges törlése'}
                        onClick={() => remove(b, i === 0)}>Törlés…</button>
                      {c && c !== 'busy' && (typeof c === 'string'
                        ? <span className="notice error">{c}</span>
                        : c.ok ? <span className="ok" title={`SHA-256: ${c.db_sha256}`}>✓ ép{c.audit_entries !== null ? `, napló ${c.audit_entries} bejegyzés` : ''}</span>
                          : <span className="notice error">✗ {c.integrity !== 'ok' ? `adatbázis: ${c.integrity}` : `napló: ${c.audit_error}`}</span>)}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </>
      )}
    </section>
  );
}
