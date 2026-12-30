import { useMemo, useState } from 'react';
import { AddToReport, figureRef } from './AddToReport';
import { ConversationTerms } from './Terms';
import { apiPost } from '../api';
import { useAction } from './PeopleOps';
import { formatRange, PLATFORM_GLYPH, PLATFORM_LABEL } from '../format';
import { useStore } from '../store';
import { useApi } from './Views';

interface Group { id: number; title: string; platform: string; messages: number; first_ts: number | null; last_ts: number | null; members: number; writers: number; owner_messages: number; listed: number }
interface Member { person_id: number | null; person: string; is_owner: boolean; messages: number; first_ts: number | null; last_ts: number | null }
interface Detail { group: Group; members: Member[]; months: { month: string; messages: number }[] }

const n = (v: number) => v.toLocaleString('hu-HU');
const MONTHS = ['jan.', 'febr.', 'márc.', 'ápr.', 'máj.', 'jún.', 'júl.', 'aug.', 'szept.', 'okt.', 'nov.', 'dec.'];
const monthLabel = (m: string) => `${m.slice(0, 4)}. ${MONTHS[Number(m.slice(5, 7)) - 1]}`;
type Sort = 'messages' | 'members' | 'recent';

/** One group: who is in it and how much each writes (the silent members too), and when it was alive. */
function GroupCard({ id }: { id: number }) {
  const { data, error } = useApi<Detail>(`/groups/${id}`);
  const openPerson = useStore((s) => s.openPerson);
  const openConversation = useStore((s) => s.openConversation);
  if (error) return <p className="notice error">{error}</p>;
  if (!data) return <p className="notice">Betöltés…</p>;
  const g = data.group;
  const top = Math.max(1, ...data.months.map((m) => m.messages));
  const most = Math.max(1, ...data.members.map((m) => m.messages));
  return (
    <div className="group-card">
      <div className="group-card-head">
        <button type="button" className="primary" onClick={() => openConversation(g.id, g.title)}>A beszélgetés megnyitása</button>
        <span className="muted">{n(g.messages)} üzenet · {formatRange(g.first_ts, g.last_ts)}</span>
        <AddToReport items={[{ kind: 'group', ref: String(g.id) }]} />
        <AddToReport label="Havi ábra a jelentésbe" items={[{ kind: 'figure', ref: figureRef({ kind: 'months', conversation_id: g.id }) }]} />
        <AddToReport label="Hőtérkép a jelentésbe" items={[{ kind: 'figure', ref: figureRef({ kind: 'heatmap', conversation_id: g.id }) }]} />
      </div>
      {data.months.length > 1 && (
        <>
          <div className="ov-months group-months" role="img" aria-label="Üzenetek havonta">
            {data.months.map((m) => (
              <div key={m.month} className="ov-month" title={`${monthLabel(m.month)}: ${n(m.messages)}`}>
                <div className="ov-month-bar" style={{ height: `${(m.messages / top) * 100}%` }} />
              </div>
            ))}
          </div>
          <div className="ov-axis muted"><span>{monthLabel(data.months[0].month)}</span><span>{monthLabel(data.months[data.months.length - 1].month)}</span></div>
        </>
      )}
      <ConversationTerms conversationId={g.id} />
      <table className="group-members">
        <thead><tr><th>Tag</th><th className="num">Üzenet</th><th /><th>Mikor írt</th></tr></thead>
        <tbody>
          {data.members.map((m) => (
            <tr key={String(m.person_id)} className={m.messages ? undefined : 'silent'}>
              <td>{m.person_id !== null
                ? <button type="button" className="link" onClick={() => openPerson(m.person_id as number, m.person)}>{m.person}</button> : m.person}
                {m.is_owner && <span className="muted"> (a tulajdonos)</span>}</td>
              <td className="num">{n(m.messages)}</td>
              <td className="group-bar"><span style={{ width: `${(m.messages / most) * 100}%` }} /></td>
              <td className="muted">{m.messages ? formatRange(m.first_ts, m.last_ts) : 'nem írt (csak tag)'}{m.person_id === null ? ' · nincs ilyen nevű személy az ügyben' : ''}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

interface BackfillSource { source_id: number; path: string; status: 'done' | 'missing' | 'not_recognised' | 'changed'; conversations: number; members_added: number }
const BACKFILL_STATUS: Record<BackfillSource['status'], string> = {
  done: 'kész', missing: 'a fájl már nincs a régi helyén', not_recognised: 'nem Messenger-export', changed: 'a fájl megváltozott az importálás óta – kihagyva',
};

/** Member lists of chats imported before they were kept: re-read from the evidence files, nothing else changes (logged). */
function MemberBackfill({ missing, result, setResult }: { missing: number; result: BackfillSource[] | null; setResult(r: BackfillSource[]): void }) {
  const { busy, error, run } = useAction();
  const bump = useStore((s) => s.bump);
  return (
    <div className="notice group-backfill">
      {!result && <>
        <span><strong>{n(missing)}</strong> Messenger-csoportnál nincs meg az export taglistája (korábbi importálás), így ott csak azok látszanak, akik írtak.
          A forrásfájlok újraolvasásával pótolható: csak a tagok nevei kerülnek be, üzenet, személy nem változik, és a művelet naplózott.</span>{' '}
        <button type="button" disabled={busy} onClick={() => void run(async () => {
          const done = await apiPost<{ sources: BackfillSource[] }>('/groups/members/backfill', {});
          setResult(done.sources);
          bump();
        })}>{busy ? 'A forrásfájlok olvasása…' : 'Tagok pótlása a forrásfájlokból'}</button>
      </>}
      {result && (
        <ul className="group-backfill-result">
          {result.map((x) => <li key={x.source_id}><span className="mono">{x.path}</span> – {BACKFILL_STATUS[x.status] ?? x.status}
            {x.status === 'done' && `: ${n(x.members_added)} tag, ${n(x.conversations)} beszélgetés`}</li>)}
        </ul>
      )}
      {error && <span className="notice error">{error}</span>}
    </div>
  );
}

/** The group conversations of the case: members, how busy, whether the owner writes in them; one opens as a timeline. */
export function GroupsView() {
  const { data, error } = useApi<Group[]>('/groups');
  const [q, setQ] = useState('');
  const [sort, setSort] = useState<Sort>('messages');
  const [onlySilent, setOnlySilent] = useState(false);
  const [open, setOpen] = useState<number | null>(null);
  const [backfill, setBackfill] = useState<BackfillSource[] | null>(null);
  const shown = useMemo(() => {
    const needle = q.trim().toLocaleLowerCase('hu-HU');
    const list = (data ?? []).filter((g) => (!needle || g.title.toLocaleLowerCase('hu-HU').includes(needle)) && (!onlySilent || g.owner_messages === 0));
    const key: Record<Sort, (g: Group) => number> = { messages: (g) => -g.messages, members: (g) => -g.members, recent: (g) => -(g.last_ts ?? 0) };
    return [...list].sort((a, b) => key[sort](a) - key[sort](b) || a.title.localeCompare(b.title, 'hu'));
  }, [data, q, sort, onlySilent]);
  if (error) return <p className="notice error">{error}</p>;
  if (!data) return <p className="notice">Betöltés…</p>;
  const silent = data.filter((g) => g.owner_messages === 0).length;
  const unlisted = data.filter((g) => (g.platform === 'messenger' || g.platform === 'instagram') && !g.listed).length;
  return (
    <section className="panel-pad groups-view">
      <h2>Csoportok</h2>
      <p className="muted">
        A csoportos beszélgetések: kik a tagjai, ki mennyit ír benne, mikor élt, és ír-e benne a tulajdonos (vagy csak olvassa). Tagok: akik írtak
        a csoportba, és akiket az export tagként felsorol (Messenger) – ők akkor is, ha soha nem írtak (csak olvasták). E-mailnél a címzettek. Egy csoport
        saját idővonalként nyitható meg (idővonal, média, statisztika).
      </p>
      {data.length === 0 ? <p className="notice">Az ügyben nincs csoportos beszélgetés.</p> : (
        <>
          {(unlisted > 0 || backfill) && <MemberBackfill missing={unlisted} result={backfill} setResult={setBackfill} />}
          <div className="call-tiles">
            <div><span>Csoport</span><strong>{n(data.length)}</strong></div>
            <div><span>Üzenet a csoportokban</span><strong>{n(data.reduce((a, g) => a + g.messages, 0))}</strong></div>
            <div title="Ezekben a tulajdonos egy üzenetet sem írt"><span>A tulajdonos nem ír benne</span><strong>{n(silent)}</strong></div>
          </div>
          <div className="notes-tools">
            <input type="search" className="notes-filter" placeholder="Keresés a csoport nevében" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Keresés a csoport nevében" />
            <label>Sorrend
              <select value={sort} onChange={(e) => setSort(e.target.value as Sort)}>
                <option value="messages">legtöbb üzenet</option>
                <option value="members">legtöbb tag</option>
                <option value="recent">legutóbb aktív</option>
              </select>
            </label>
            <label className="check-inline"><input type="checkbox" checked={onlySilent} onChange={(e) => setOnlySilent(e.target.checked)} /> csak ahol a tulajdonos nem ír</label>
          </div>
          <table className="entities groups">
            <thead><tr><th>Csoport</th><th className="num">Üzenet</th><th className="num">Tag</th><th className="num">A tulajdonos</th><th>Időszak</th></tr></thead>
            <tbody>
              {shown.map((g) => [
                <tr key={g.id} className={`ent-row${open === g.id ? ' open' : ''}`} tabIndex={0} aria-expanded={open === g.id}
                  onClick={() => setOpen(open === g.id ? null : g.id)} onKeyDown={(e) => { if (e.key === 'Enter') setOpen(open === g.id ? null : g.id); }}>
                  <td><span className="badge" aria-hidden="true">{PLATFORM_GLYPH[g.platform] ?? '?'}</span> {g.title} <span className="muted">· {PLATFORM_LABEL[g.platform] ?? g.platform}</span></td>
                  <td className="num">{n(g.messages)}</td>
                  <td className="num" title={`${n(g.writers)} írt is`}>{n(g.members)}</td>
                  <td className="num">{g.owner_messages ? n(g.owner_messages) : <span className="muted">nem ír</span>}</td>
                  <td className="muted">{formatRange(g.first_ts, g.last_ts)}</td>
                </tr>,
                open === g.id ? <tr key={`${g.id}:d`} className="ent-detail"><td colSpan={5}><GroupCard id={g.id} /></td></tr> : null,
              ])}
            </tbody>
          </table>
        </>
      )}
    </section>
  );
}

/** Above a group's timeline: what group this is, with its members' card folded. */
export function GroupHeader({ conversationId }: { conversationId: number }) {
  const { data } = useApi<Detail>(`/groups/${conversationId}`);
  const [open, setOpen] = useState(false);
  if (!data) return null;
  const g = data.group;
  return (
    <header className="person-header shared-header">
      <h2>👥 {g.title}</h2>
      <p className="muted">
        Csoportos beszélgetés · {PLATFORM_LABEL[g.platform] ?? g.platform} · {n(g.members)} tag · {n(g.messages)} üzenet · {formatRange(g.first_ts, g.last_ts)}
        {' · '}<button type="button" className="link" onClick={() => setOpen(!open)}>{open ? 'Tagok elrejtése' : 'Tagok'}</button>
      </p>
      {open && <GroupCard id={conversationId} />}
    </header>
  );
}
