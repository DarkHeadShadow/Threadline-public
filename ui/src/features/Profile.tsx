import { formatRange, PLATFORM_GLYPH, PLATFORM_LABEL } from '../format';
import { type Term, TERMS_HELP, TermChips } from './Terms';
import { AddToReport } from './AddToReport';
import { useStore } from '../store';
import { useApi } from './Views';

interface Found { kind: string; value: string; shown: string; detail: string; known: string; messages: number; from_them: number; sources: string[] }
interface Profile {
  person: { id: number; name: string; is_owner: boolean };
  traffic: {
    messages: number; from_them: number; to_them: number; calls: number; first_ts: number | null; last_ts: number | null;
    platforms: Record<string, number>; one_to_one: number; group_conversations: number; per_year: { year: string; messages: number }[];
  };
  accounts: { platform: string; identifier: string; display_name: string; messages: number }[];
  groups: { id: number; title: string; platform: string; messages: number }[];
  extracted: Record<string, { count: number; top: Found[] }>;
  shared_with: { id: number; name: string; items: number }[];
  terms: Term[];
  unsent: { total: number; by_owner: number; by_them: number; bursts: number };
  media: Record<string, number>;
  transcripts: { transcribed: number; checked: number; corrected: number };
  work: { marked: number; notes: number; chronology: number };
}

const n = (v: number) => v.toLocaleString('hu-HU');
const KIND: Record<string, string> = { phone: '📞 Telefonszám', email: '✉ E-mail-cím', url: '🔗 Webcím', iban: '🏦 IBAN', account: '🏦 Bankszámlaszám', crypto: '₿ Kriptocím' };
const KIND_ORDER = ['phone', 'email', 'iban', 'account', 'crypto', 'url'];
const GROUPS_SHOWN = 12;

/** What the case knows about one person, from every part of the program; each part opens the page that shows it in full. */
export function PersonProfile({ personId }: { personId: number }) {
  const { data, error } = useApi<Profile>(`/persons/${personId}/profile`);
  const setSection = useStore((s) => s.setSection);
  const openConversation = useStore((s) => s.openConversation);
  const openPerson = useStore((s) => s.openPerson);
  const openCompare = useStore((s) => s.openCompare);
  if (error) return <p className="notice error">{error}</p>;
  if (!data) return <p className="notice">Az adatlap összeállítása…</p>;
  const t = data.traffic;
  const top = Math.max(1, ...t.per_year.map((y) => y.messages));
  const go = (section: Parameters<typeof setSection>[0], label: string) => (
    <button type="button" className="link profile-go" onClick={() => setSection(section)}>{label} →</button>
  );
  const kinds = KIND_ORDER.filter((k) => data.extracted[k]);
  return (
    <div className="panel-pad profile">
      <p className="muted">Az ügy minden részéből egy helyen, ami erről a személyről tudható. A részletek a hivatkozott oldalakon.{' '}
        <AddToReport label="Az adatlap a jelentésbe" items={[{ kind: 'person', ref: String(personId) }]} /></p>
      <div className="profile-grid">
        <section className="ov-card">
          <h3>Forgalom</h3>
          <div className="call-tiles">
            <div><span>Üzenet</span><strong>{n(t.messages)}</strong></div>
            <div><span>tőle</span><strong>{n(t.from_them)}</strong></div>
            <div><span>neki</span><strong>{n(t.to_them)}</strong></div>
            {t.calls > 0 && <div><span>Hívás</span><strong>{n(t.calls)}</strong></div>}
          </div>
          <p className="muted">{formatRange(t.first_ts, t.last_ts)} · {n(t.one_to_one)} négyszemközti és {n(t.group_conversations)} csoportos beszélgetés</p>
          <div className="kw-chips">
            {Object.entries(t.platforms).map(([p, c]) => <span key={p} className="chip"><span className="badge" aria-hidden="true">{PLATFORM_GLYPH[p] ?? '?'}</span> {PLATFORM_LABEL[p] ?? p} <span className="count">{n(c)}</span></span>)}
          </div>
          {t.per_year.length > 1 && (
            <table className="profile-years"><tbody>
              {t.per_year.map((y) => <tr key={y.year}><td>{y.year}</td><td className="group-bar"><span style={{ width: `${(y.messages / top) * 100}%` }} /></td><td className="num">{n(y.messages)}</td></tr>)}
            </tbody></table>
          )}
        </section>

        <section className="ov-card">
          <h3>Fiókok ({n(data.accounts.length)})</h3>
          <ul className="profile-list">
            {data.accounts.map((a) => (
              <li key={`${a.platform}:${a.identifier}`}><span className="badge" aria-hidden="true">{PLATFORM_GLYPH[a.platform] ?? '?'}</span> {a.display_name || a.identifier}
                {a.display_name && a.identifier && a.identifier !== a.display_name && <span className="muted mono"> · {a.identifier}</span>}
                <span className="muted"> · {n(a.messages)} üzenet</span></li>
            ))}
          </ul>
          <p className="muted">Azonosítók és a névjegyzék neve a fejlécben; összevonás, szétválasztás ott.</p>
        </section>

        <section className="ov-card">
          <h3>Csoportok ({n(data.groups.length)})</h3>
          {data.groups.length === 0 ? <p className="muted">Nem tagja csoportos beszélgetésnek.</p> : (
            <ul className="profile-list">
              {data.groups.slice(0, GROUPS_SHOWN).map((g) => (
                <li key={g.id}><button type="button" className="link" onClick={() => openConversation(g.id, g.title)}>{g.title}</button>
                  <span className="muted"> · {g.messages ? `${n(g.messages)} üzenete` : 'nem írt (csak tag)'}</span></li>
              ))}
            </ul>
          )}
          {data.groups.length > GROUPS_SHOWN && <p className="muted">+{n(data.groups.length - GROUPS_SHOWN)} további</p>}
          {go('groups', 'Csoportok')}
        </section>

        <section className="ov-card">
          <h3>Kinyert adatok a beszélgetéseiből</h3>
          {kinds.length === 0 ? <p className="muted">Nincs.</p> : kinds.map((k) => (
            <div key={k} className="profile-found">
              <strong>{KIND[k] ?? k}</strong> <span className="muted">({n(data.extracted[k].count)})</span>
              <ul className="profile-list">
                {data.extracted[k].top.map((f) => (
                  <li key={f.value}><span className="mono">{f.shown}</span>{f.detail && <span className="muted"> · {f.detail}</span>}
                    {f.known && <span className="ent-known"> {f.known}</span>}
                    <span className="muted"> · {n(f.messages)} üzenet{f.from_them ? `, ebből ${n(f.from_them)} tőle` : ''}{f.sources.some((x) => x !== 'message') ? ' · gépi szövegből is' : ''}</span></li>
                ))}
              </ul>
            </div>
          ))}
          {data.shared_with.length > 0 && (
            <div className="profile-found">
              <strong>⛓ Ugyanezek az adatok másoknál is</strong>
              <ul className="profile-list">
                {data.shared_with.map((o) => (
                  <li key={o.id}><button type="button" className="link" onClick={() => openPerson(o.id, o.name)}>{o.name}</button>
                    <span className="muted"> · {n(o.items)} közös adat · </span>
                    <button type="button" className="link" onClick={() => openCompare(personId, o.id)}>⚖ összevetés</button></li>
                ))}
              </ul>
            </div>
          )}
          <div className="profile-links">{go('entities', 'Kinyert adatok')} {data.shared_with.length > 0 && go('shared-ids', 'Közös adatok')}</div>
        </section>

        <section className="ov-card">
          <h3>Jellemző kifejezései <span className="muted" title={TERMS_HELP}>ⓘ</span></h3>
          <p className="muted">Amit az ügy többi részénél feltűnően gyakrabban ír (a saját üzeneteiben).</p>
          <TermChips label="Jellemző kifejezései" items={data.terms.map((t) => ({ word: t.word, text: n(t.count), title: `${n(t.count)}× ${n(t.messages)} üzenetben; az ügy többi részében ${n(t.rest)}×` }))} />
        </section>

        <section className="ov-card">
          <h3>Média és hangüzenetek</h3>
          <p>{n(data.media.image ?? 0)} kép · {n(data.media.video ?? 0)} videó · {n(data.media.audio ?? 0)} hangfájl{data.media.other ? ` · ${n(data.media.other)} egyéb` : ''}</p>
          {data.transcripts.transcribed > 0 && <p className="muted">{n(data.transcripts.transcribed)} hangüzenet átírva; ebből ellenőrzött {n(data.transcripts.checked)}, javított {n(data.transcripts.corrected)}.</p>}
          {go('review', 'Szövegek ellenőrzése')}
        </section>

        <section className="ov-card">
          <h3>Visszavont üzenetek</h3>
          {data.unsent.total === 0 ? <p className="muted">Nincs.</p> : (
            <p>{n(data.unsent.total)} a beszélgetéseiben: {n(data.unsent.by_them)} tőle / másoktól, {n(data.unsent.by_owner)} a tulajdonostól
              {data.unsent.bursts ? ` · ${n(data.unsent.bursts)} hullám` : ''}</p>
          )}
          {go('unsent', 'Visszavont üzenetek')}
        </section>

        <section className="ov-card">
          <h3>A vizsgálat eddig</h3>
          <p>★ {n(data.work.marked)} megjelölt üzenet · 📝 {n(data.work.notes)} jegyzet · 🗓 {n(data.work.chronology)} kronológia-esemény</p>
          <div className="profile-links">{go('marks', 'Megjelölt üzenetek')} {go('notes', 'Jegyzetek')} {go('chronology', 'Kronológia')}</div>
        </section>
      </div>
    </div>
  );
}
