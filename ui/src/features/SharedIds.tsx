import { useMemo, useState } from 'react';
import { AddToReport } from './AddToReport';
import { formatRange } from '../format';
import { useStore } from '../store';
import { type Entity, ICON, type Kind, Occurrences, SourceChips } from './Entities';
import { useApi } from './Views';

interface SharedPerson { person_id: number; person: string; messages: number; from_them: number; first_ts: number; last_ts: number }
interface SharedItem {
  kind: Kind; value: string; shown: string; known: string; detail: string; sources: Entity['sources']; messages: number;
  first_ts: number; last_ts: number; persons: SharedPerson[];
}
interface Pair { a: { id: number; name: string }; b: { id: number; name: string }; items: number; kinds: Partial<Record<Kind, number>> }
interface Shared { labels: Record<Kind, string>; counts: Partial<Record<Kind, number>>; persons: number; pairs: Pair[]; items: SharedItem[] }

const n = (v: number) => v.toLocaleString('hu-HU');
const ORDER: Kind[] = ['phone', 'email', 'iban', 'account', 'crypto', 'url'];
const PAIRS_SHOWN = 10;

/** The same phone number, address, account turning up with more than one person: who had it, who wrote it, who first. */
export function SharedIdsView() {
  const [urls, setUrls] = useState(false);
  const [kind, setKind] = useState<Kind | 'all'>('all');
  const [pair, setPair] = useState<Pair | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [allPairs, setAllPairs] = useState(false);
  const { data, error } = useApi<Shared>('/entities/shared', { include_urls: urls || undefined });
  const openPerson = useStore((s) => s.openPerson);
  const openCompare = useStore((s) => s.openCompare);
  const shown = useMemo(() => (data?.items ?? []).filter((s) => (kind === 'all' || s.kind === kind)
    && (!pair || [pair.a.id, pair.b.id].every((id) => s.persons.some((p) => p.person_id === id)))), [data, kind, pair]);
  if (error) return <p className="notice error">{error}</p>;
  const total = Object.values(data?.counts ?? {}).reduce((a, b) => a + (b ?? 0), 0);
  const pairs = allPairs ? data?.pairs ?? [] : (data?.pairs ?? []).slice(0, PAIRS_SHOWN);
  return (
    <section className="panel-pad shared-ids-view">
      <h2>Közös adatok</h2>
      <p className="muted">
        Az a telefonszám, e-mail-cím, bankszámlaszám, IBAN vagy kriptocím, amely egynél több személy beszélgetéseiben előfordul – olyan kapcsolat,
        amely a névjegyekből nem látszik. „Beszélgetése”: négyszemközti beszélgetésben a másik fél, csoportban az, aki az üzenetet írta (a tulajdonos
        nem számít személynek: amit ő írt, az valakinek a beszélgetésében van). Személyenként: hány üzenetben, ebből hányat írt ő maga, és mikor
        először – a személyek abban a sorrendben, ahogy először előfordult náluk. A webcímek alapból kimaradnak (közismert oldalak töltenék meg a listát).
      </p>
      {!data ? <p className="notice">Az üzenetek átnézése…</p> : total === 0 ? <p className="notice">Nincs olyan adat, amely több személynél is előfordul.</p> : (
        <>
          <div className="call-tiles">
            <div><span>Közös adat</span><strong>{n(total)}</strong></div>
            <div><span>Érintett személy</span><strong>{n(data.persons)}</strong></div>
            <div><span>Pár</span><strong>{n(data.pairs.length)}{data.pairs.length >= 30 ? '+' : ''}</strong></div>
          </div>

          <h3>Kik osztoznak a legtöbb adaton</h3>
          <table className="entities shared-pairs">
            <thead><tr><th>Személyek</th><th className="num">Közös adat</th><th>Fajta</th><th /></tr></thead>
            <tbody>
              {pairs.map((p) => {
                const on = pair?.a.id === p.a.id && pair?.b.id === p.b.id;
                return (
                  <tr key={`${p.a.id}:${p.b.id}`} className={on ? 'open' : undefined}>
                    <td><button type="button" className="link" onClick={() => openPerson(p.a.id, p.a.name)}>{p.a.name}</button>
                      {' – '}<button type="button" className="link" onClick={() => openPerson(p.b.id, p.b.name)}>{p.b.name}</button></td>
                    <td className="num">{n(p.items)}</td>
                    <td className="muted">{ORDER.filter((k) => p.kinds[k]).map((k) => `${ICON[k]} ${n(p.kinds[k] ?? 0)}`).join('  ')}</td>
                    <td><button type="button" className="link" onClick={() => { setPair(on ? null : p); setOpen(null); }}>{on ? 'Szűrés ki' : 'Csak ezek'}</button>
                      {' '}<button type="button" className="link" onClick={() => openCompare(p.a.id, p.b.id)}>⚖ Összevetés</button></td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          {data.pairs.length > PAIRS_SHOWN && (
            <button type="button" className="link" onClick={() => setAllPairs(!allPairs)}>{allPairs ? 'Kevesebb pár' : `Mind a ${n(data.pairs.length)} pár`}</button>
          )}

          <h3>Az adatok</h3>
          <div className="notes-tools">
            <div className="seg-switch" role="tablist" aria-label="Fajta">
              <button type="button" role="tab" aria-selected={kind === 'all'} className={kind === 'all' ? 'on' : ''} onClick={() => setKind('all')}>Mind <span className="count">{n(total)}</span></button>
              {ORDER.filter((k) => data.counts[k]).map((k) => (
                <button key={k} type="button" role="tab" aria-selected={kind === k} className={kind === k ? 'on' : ''} onClick={() => setKind(k)}>
                  {ICON[k]} {data.labels[k]} <span className="count">{n(data.counts[k] ?? 0)}</span>
                </button>
              ))}
            </div>
            <label className="check-inline"><input type="checkbox" checked={urls} onChange={(e) => { setUrls(e.target.checked); if (!e.target.checked && kind === 'url') setKind('all'); }} /> webcímek is</label>
            {pair && <span className="chip">{pair.a.name} – {pair.b.name} <button type="button" className="link" aria-label="A szűrés törlése" onClick={() => setPair(null)}>✕</button></span>}
          </div>
          {shown.length === 0 ? <p className="notice">Nincs ilyen adat.</p> : (
            <table className="entities">
              <thead><tr><th>Adat</th><th>Kié</th><th>Kiknél (először → utoljára)</th><th>Időszak</th></tr></thead>
              <tbody>
                {shown.map((s) => {
                  const key = `${s.kind}:${s.value}`;
                  const toggle = () => setOpen(open === key ? null : key);
                  return [
                    <tr key={key} className={`ent-row${open === key ? ' open' : ''}`} onClick={toggle} tabIndex={0} aria-expanded={open === key}
                      onKeyDown={(ev) => { if (ev.key === 'Enter') toggle(); }}>
                      <td><span className="ent-kind" title={data.labels[s.kind]}>{ICON[s.kind]}</span> <span className="mono">{s.shown}</span>
                        {s.kind === 'phone' && <span className="muted"> · +{s.value}</span>}
                        {s.detail && <span className="ent-currency">{s.detail}</span>}
                        <SourceChips sources={s.sources} /> <AddToReport compact items={[{ kind: 'data', ref: `${s.kind}:${s.value}` }]} /></td>
                      <td>{s.known ? <span className="ent-known">{s.known}</span> : <span className="muted">—</span>}</td>
                      <td>
                        <ul className="shared-persons">
                          {s.persons.map((p) => (
                            <li key={p.person_id}>
                              <button type="button" className="link" onClick={(ev) => { ev.stopPropagation(); openPerson(p.person_id, p.person); }}>{p.person}</button>
                              <span className="muted"> · {n(p.messages)} üzenet{p.from_them ? `, ebből ${n(p.from_them)} tőle` : ''} · {formatRange(p.first_ts, p.last_ts)}</span>
                            </li>
                          ))}
                        </ul>
                      </td>
                      <td className="muted">{formatRange(s.first_ts, s.last_ts)}</td>
                    </tr>,
                    open === key ? <tr key={`${key}:occ`} className="ent-detail"><td colSpan={4}><Occurrences entity={s as unknown as Entity} /></td></tr> : null,
                  ];
                })}
              </tbody>
            </table>
          )}
        </>
      )}
    </section>
  );
}
