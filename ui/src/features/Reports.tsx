import { useState } from 'react';
import { apiGet, apiPost, downloadReport, type Report, type ReportVerify } from '../api';
import { budapestDayStart, formatBytes, formatTs, PLATFORM_LABEL } from '../format';
import { useStore } from '../store';
import { Modal, useAction } from './PeopleOps';
import type { TimelineFilter } from './Timeline';
import { useApi } from './Views';
import { ExportList } from './Export';
import { PdfButtons } from './Pdf';
import { HandoverDialog, HandoverList } from './Handover';

const shortDay = new Intl.DateTimeFormat('hu-HU', { timeZone: 'Europe/Budapest', dateStyle: 'medium' });

function periodLabel(r: Pick<Report, 'from_ts' | 'to_ts' | 'person_id' | 'person'>): string {
  if (r.from_ts === null && r.to_ts === null) return r.person_id || r.person.startsWith('közös') ? 'teljes idővonal' : 'az egész ügy';
  const from = r.from_ts === null ? 'kezdettől' : shortDay.format(r.from_ts);
  const to = r.to_ts === null ? 'végéig' : shortDay.format(r.to_ts - 1);   // to_ts is exclusive: show the last day included
  return `${from} – ${to}`;
}

const DIRECTION_TEXT: Record<string, string> = { in: 'csak kapott', out: 'csak küldött', system: 'csak rendszerüzenet' };

/** The same words the report itself prints in its "Szűrők" row. */
export function describeFilters(f: Report['filters']): string[] {
  const parts: string[] = [];
  if (f.platforms?.length) parts.push(`csak ${f.platforms.map((p) => PLATFORM_LABEL[p] ?? p).join(', ')}`);
  if (f.direction) parts.push(DIRECTION_TEXT[f.direction] ?? f.direction);
  if (f.attachments_only) parts.push('csak mellékletes üzenetek');
  if (f.marked_only) parts.push('csak a megjelölt üzenetek');
  if (f.keyword_list) parts.push(`csak a(z) „${f.keyword_list.name}” kulcsszólista találatai${f.keyword_list.term ? ` (${f.keyword_list.term})` : ''}`);
  return parts;
}

/** Makes a report of one person's timeline; the file lands in the case's reports/ folder and its hash in the audit log.
 *  With `filter` (the timeline filter bar's settings) the report can be narrowed the same way, and then says so itself. */
export function ReportDialog({ personId, personIds, personName, filter, keyword, onClose }: {
  personId: number | null; personIds?: number[]; personName: string; filter?: TimelineFilter; onClose(): void;
  keyword?: { id: number; name: string; term: string | null };   // the hits of a keyword list (with personId: of that person)
}) {
  // personId null: the marked messages of the whole case (the selection report), or with personIds the shared timeline
  const selection = personId === null && !personIds?.length && !keyword;
  const offered = filter ? describeFilters({ platforms: filter.platforms, direction: filter.direction || null, attachments_only: filter.attachmentsOnly, marked_only: filter.markedOnly }) : [];
  const [applyFilter, setApplyFilter] = useState(offered.length > 0);
  const [from, setFrom] = useState('');
  const [to, setTo] = useState('');
  const [embed, setEmbed] = useState(true);
  const [notes, setNotes] = useState(true);
  const [made, setMade] = useState<Report | null>(null);
  const { busy, error, run } = useAction();
  const bump = useStore((s) => s.bump);
  const invalid = Boolean(from && to && to < from);

  if (made) {
    return (
      <Modal title="Elkészült a jelentés" onClose={onClose} wide>
        {describeFilters(made.filters).length > 0 && <p className="notice">Részleges jelentés: {describeFilters(made.filters).join('; ')}.</p>}
        <p>{made.messages.toLocaleString('hu-HU')} üzenet, {formatBytes(made.size)}. A fájl az ügy <code>reports/</code> mappájába került, a SHA-256 hash-e az audit-naplóba.</p>
        <dl className="report-facts">
          <div><dt>Fájl</dt><dd className="mono">{made.file}</dd></div>
          <div><dt>SHA-256</dt><dd className="mono">{made.sha256}</dd></div>
        </dl>
        {error && <p className="notice error" role="alert">{error}</p>}
        <div className="actions">
          <button type="button" onClick={onClose}>Bezárás</button>
          <PdfButtons report={made.file} />
          <button type="button" className="primary" disabled={busy} onClick={() => void run(() => downloadReport(made.file))}>Letöltés</button>
        </div>
      </Modal>
    );
  }

  return (
    <Modal title={keyword ? `Vizsgálati jelentés – kulcsszavak: ${keyword.name}${personId !== null && personName ? ` – ${personName}` : ''}` : `Vizsgálati jelentés – ${personName}`} onClose={onClose}>
      {keyword && <p><strong>A(z) „{keyword.name}” kulcsszólista {keyword.term ? <>„{keyword.term}” kifejezésének</> : ''} találatai{personId !== null ? ` – ${personName}` : ', az egész ügyből'}</strong>, időrendben, a talált szavak kiemelve. A lista ekkori kifejezései a jelentésbe és az audit-naplóba is bekerülnek.</p>}
      {selection && <p><strong>A megjelölt üzenetek az egész ügyből, minden személytől, időrendben.</strong> A jelentés fejléce jelzi, hogy válogatás, és hogy az ügy hány üzenetéből hány szerepel; a jelölt üzenetek azonosítói az audit-naplóba is bekerülnek.</p>}
      <p>Önálló, offline HTML-fájl {selection || keyword ? 'a válogatásról' : personIds?.length ? 'a személyek közös idővonaláról (egy csoportos üzenet egyszer szerepel)' : 'a személy idővonaláról'}: minden üzenetnél a forrás, az eredeti időbélyeg és a fájl hash-e, a mellékleteknél a SHA-256. Szkriptet nem tartalmaz, és nyomtatható.</p>
      <div className="report-period">
        <label className="field">Kezdőnap (opcionális)<input type="date" value={from} onChange={(e) => setFrom(e.target.value)} /></label>
        <label className="field">Utolsó nap (opcionális)<input type="date" value={to} onChange={(e) => setTo(e.target.value)} /></label>
      </div>
      {offered.length > 0 && (
        <label className="check">
          <input type="checkbox" checked={applyFilter} onChange={(e) => setApplyFilter(e.target.checked)} />
          <span>A szűrősáv beállításai: <strong>{offered.join('; ')}</strong>. A jelentés ekkor <em>részleges</em>, és ezt a fejlécében is kiemelve jelzi, a kimaradt üzenetek számával.</span>
        </label>
      )}
      <label className="check"><input type="checkbox" checked={embed} onChange={(e) => setEmbed(e.target.checked)} /> Képek, hangok, videók beágyazása (nagyobb fájl; a többi melléklet csak a hash-ével szerepel)</label>
      <label className="check"><input type="checkbox" checked={notes} onChange={(e) => setNotes(e.target.checked)} /> Vizsgálói jegyzetek (külön jelölve, hogy nem a bizonyíték részei)</label>
      {invalid && <p className="notice error">Az utolsó nap nem lehet a kezdőnap előtt.</p>}
      {error && <p className="notice error" role="alert">{error}</p>}
      <div className="actions">
        <button type="button" onClick={onClose}>Mégse</button>
        <button type="button" className="primary" disabled={busy || invalid} onClick={() => void run(async () => {
          const report = await apiPost<Report>('/reports', {
            person_id: personId, ...(personIds?.length ? { person_ids: personIds } : {}), embed_media: embed, include_notes: notes, ...(selection ? { marked_only: true } : {}),
            ...(keyword ? { keyword_list_id: keyword.id, keyword_term: keyword.term } : {}),
            ...(applyFilter && filter ? { platforms: filter.platforms, direction: filter.direction || null, attachments_only: filter.attachmentsOnly, marked_only: Boolean(filter.markedOnly) } : {}),
            from_ts: from ? budapestDayStart(from) : null,
            to_ts: to ? budapestDayStartOfNext(to) : null,   // the chosen last day is included
          });
          bump();
          setMade(report);
        })}>{busy ? 'Készül…' : 'Jelentés készítése'}</button>
      </div>
    </Modal>
  );
}

/** Start of the day after `day` in Budapest (so the chosen last day is included, also across a DST change). */
function budapestDayStartOfNext(day: string): number {
  const next = new Date(Date.UTC(+day.slice(0, 4), +day.slice(5, 7) - 1, +day.slice(8, 10) + 1));
  return budapestDayStart(next.toISOString().slice(0, 10));
}

export function ReportsView() {
  const { data, error } = useApi<Report[]>('/reports');
  const [checks, setChecks] = useState<Record<string, ReportVerify | 'busy' | string>>({});
  const openPerson = useStore((s) => s.openPerson);
  const { error: downloadError, run } = useAction();
  const [picked, setPicked] = useState<string[]>([]);
  const [pickedExports, setPickedExports] = useState<string[]>([]);
  const pickedCount = picked.length + pickedExports.length;
  const [packing, setPacking] = useState(false);
  const [packRevision, setPackRevision] = useState(0);

  const verify = async (name: string) => {
    setChecks((c) => ({ ...c, [name]: 'busy' }));
    try {
      const result = await apiGet<ReportVerify>(`/reports/${encodeURIComponent(name)}/verify`);
      setChecks((c) => ({ ...c, [name]: result }));
    } catch (e) {
      setChecks((c) => ({ ...c, [name]: e instanceof Error ? e.message : String(e) }));
    }
  };

  return (
    <section className="panel-pad">
      <h2>Vizsgálati jelentések</h2>
      <p className="muted">Jelentést a személy fejlécében a „Jelentés készítése” gombbal lehet készíteni. A lista az audit-naplóból jön; az ellenőrzés újraszámolja a fájl hash-ét, és összeveti a készítéskor rögzítettel.</p>
      {error && <p className="notice error">{error}</p>}
      {downloadError && <p className="notice error" role="alert">{downloadError}</p>}
      {data && data.length === 0 && <p className="notice">Még nem készült jelentés.</p>}
      {data && (
        <div className="backups-actions">
          <button type="button" className="primary" disabled={!pickedCount} title={pickedCount ? undefined : 'Jelöld ki a jelentéseket és táblázatokat a sorok elején'} onClick={() => setPacking(true)}>
            Átadási csomag{pickedCount ? ` (${pickedCount})` : ''}…
          </button>
          <span className="muted">Jelöld ki az átadandó jelentéseket és táblázatokat: ZIP-csomag lesz belőlük átadás-átvételi jegyzőkönyvvel és hash-jegyzékkel.</span>
        </div>
      )}
      {data && data.length > 0 && (
        <table>
          <thead><tr><th /><th>Készült</th><th>Személy</th><th>Terjedelem</th><th>Üzenet</th><th>Méret</th><th>SHA-256</th><th /></tr></thead>
          <tbody>
            {data.map((r) => {
              const check = checks[r.file];
              return (
                <tr key={r.file}>
                  <td><input type="checkbox" aria-label={`${r.file} kijelölése átadáshoz`} disabled={!r.exists} checked={picked.includes(r.file)}
                    onChange={(e) => setPicked((p) => e.target.checked ? [...p, r.file] : p.filter((x) => x !== r.file))} /></td>
                  <td>{formatTs(r.created_at)}</td>
                  <td>{r.person_id !== null && r.person_id > 0
                    ? <button type="button" className="link" onClick={() => openPerson(r.person_id as number, r.person)}>{r.person}</button>
                    : <span>{r.filters?.composite ? '🧩 ' : r.filters?.marked_only && !r.person.startsWith('közös') ? '★ ' : ''}{r.person}</span>}</td>
                  <td>
                    {periodLabel(r)}
                    {describeFilters(r.filters ?? {}).length > 0 && <div className="partial" title="Szűrt jelentés: nem a teljes idővonal">részleges: {describeFilters(r.filters ?? {}).join('; ')}</div>}
                  </td>
                  <td>{r.messages.toLocaleString('hu-HU')}</td>
                  <td>{formatBytes(r.size)}</td>
                  <td className="mono" title={r.sha256}>{r.sha256.slice(0, 16)}…</td>
                  <td className="report-actions">
                    {!r.exists ? <span className="notice error">a fájl hiányzik</span> : (
                      <>
                        <button type="button" onClick={() => void run(() => downloadReport(r.file))}>Letöltés</button>
                        <button type="button" disabled={check === 'busy'} onClick={() => void verify(r.file)}>Ellenőrzés</button>
                        {check && check !== 'busy' && (typeof check === 'string'
                          ? <span className="notice error">{check}</span>
                          : check.ok ? <span className="ok">✓ egyezik</span>
                            : <span className="notice error" title={`rögzített: ${check.logged_sha256}\njelenlegi: ${check.current_sha256}`}>✗ a fájl megváltozott</span>)}
                        <PdfButtons key={r.pdf?.sha256 ?? 'none'} report={r.file} pdf={r.pdf} />
                      </>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
      <ExportList picked={pickedExports} onPick={setPickedExports} />
      <HandoverList revision={packRevision} />
      {packing && <HandoverDialog reports={picked} exports={pickedExports} onClose={() => setPacking(false)} onDone={() => { setPicked([]); setPickedExports([]); setPackRevision((r) => r + 1); }} />}
    </section>
  );
}
