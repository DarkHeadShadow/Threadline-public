import { useEffect, useRef, useState, type ReactNode } from 'react';
import { apiPost, type Identifier, type Operation, type OperationDone, type OwnerState, type Person, type PersonDetail, type SuggestionKind } from '../api';
import { formatRange, formatTs, PLATFORM_GLYPH, PLATFORM_LABEL } from '../format';
import { useStore } from '../store';
import { ReportDialog } from './Reports';
import { useApi } from './Views';

/** A modal built on the native <dialog>: focus trap, Esc to close and a backdrop come from the browser. */
export function Modal({ title, onClose, wide, children }: { title: string; onClose(): void; wide?: boolean; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => { ref.current?.showModal(); }, []);
  return (
    <dialog
      ref={ref}
      className={wide ? 'modal wide' : 'modal'}
      onClose={onClose}
      onClick={(e) => { if (e.target === ref.current) ref.current?.close(); }}
      aria-labelledby="modal-title"
    >
      <div className="modal-head">
        <h3 id="modal-title">{title}</h3>
        <button type="button" className="modal-close" aria-label="Bezárás" onClick={() => ref.current?.close()}>✕</button>
      </div>
      {children}
    </dialog>
  );
}

export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const run = async (action: () => Promise<void>) => {
    setBusy(true);
    setError('');
    try { await action(); } catch (e) { setError(e instanceof Error ? e.message : String(e)); } finally { setBusy(false); }
  };
  return { busy, error, run };
}

export function MergeDialog({ pair, onClose, before, note: hint }: { pair: [Person, Person]; onClose(): void; before?(): Promise<void>; note?: string }) {
  // by default the fuller record stays: more messages, or (equal) the longer name ("Teszt Anna" over "Anna")
  const [keepIndex, setKeepIndex] = useState(() => {
    const [x, y] = pair;
    if (x.messages !== y.messages) return x.messages > y.messages ? 0 : 1;
    return y.name.trim().length > x.name.trim().length ? 1 : 0;
  });
  const [note, setNote] = useState('');
  const { busy, error, run } = useAction();
  const replaceTab = useStore((s) => s.replaceTab);
  const keep = pair[keepIndex];
  const drop = pair[1 - keepIndex];
  const submit = () => run(async () => {
    if (before) await before();
    await apiPost<OperationDone>('/persons/merge', { keep_id: keep.id, drop_id: drop.id, note });
    replaceTab(drop.id, keep.id, keep.name);
    onClose();
  });
  return (
    <Modal title="Személyek összevonása" onClose={onClose}>
      <p>Melyik személy maradjon meg? A másik fiókjai, üzenetei és hívásai hozzá kerülnek. A művelet naplózott és visszavonható.</p>
      <fieldset className="choices">
        {pair.map((p, i) => (
          <label key={p.id}><input type="radio" name="keep" checked={keepIndex === i} onChange={() => setKeepIndex(i)} /> <strong>{p.name}</strong> <span className="muted">{p.messages.toLocaleString('hu-HU')} üzenet · {formatRange(p.first_ts, p.last_ts)}</span></label>
        ))}
      </fieldset>
      <label className="field">Indoklás (opcionális)<input value={note} onChange={(e) => setNote(e.target.value)} maxLength={300} /></label>
      {hint && <p className="muted">{hint}</p>}
      {error && <p className="notice error" role="alert">{error}</p>}
      <div className="actions">
        <button type="button" onClick={onClose}>Mégse</button>
        <button type="button" className="primary" disabled={busy} onClick={() => void submit()}>{drop.name} → {keep.name}</button>
      </div>
    </Modal>
  );
}

export function PersonHeader({ personId }: { personId: number }) {
  const { data, error } = useApi<PersonDetail>(`/persons/${personId}`);
  const [chosen, setChosen] = useState<Set<number>>(new Set());
  const [dialog, setDialog] = useState<'split' | 'rename' | 'move' | 'report' | null>(null);
  useEffect(() => setChosen(new Set()), [personId, data?.contacts.length]);
  if (error) return <p className="notice error">{error}</p>;
  if (!data) return null;
  const toggle = (id: number) => setChosen((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; });
  return (
    <header className="person-header">
      <div className="person-title">
        <h2>{data.name}</h2>
        <button type="button" className="link" onClick={() => setDialog('rename')}>Átnevezés</button>
        <button type="button" className="link" onClick={() => setDialog('report')}>Jelentés készítése</button>
        <span className="muted">{data.messages.toLocaleString('hu-HU')} üzenet · {formatRange(data.first_ts, data.last_ts)}</span>
      </div>
      <ul className="contact-list" aria-label="Fiókok">
        {data.contacts.map((c) => (
          <li key={c.id}>
            <label>
              {<input type="checkbox" checked={chosen.has(c.id)} onChange={() => toggle(c.id)} aria-label={`${c.display_name} kijelölése leválasztáshoz vagy áthelyezéshez`} />}
              <span className="badge" style={{ ['--p' as string]: `var(--p-${c.platform}, var(--accent))` }} title={PLATFORM_LABEL[c.platform] ?? c.platform}>{PLATFORM_GLYPH[c.platform] ?? '?'}</span>
              {c.display_name || c.identifier} <span className="muted mono">{c.identifier !== c.display_name ? c.identifier : ''} · {c.messages} küldött</span>
            </label>
          </li>
        ))}
      </ul>
      <IdentityEditor person={data} />
      {chosen.size > 0 && (
        <div className="person-actions">
          <button type="button" onClick={() => setDialog('split')}>Leválasztás új személyként ({chosen.size})</button>
          <button type="button" onClick={() => setDialog('move')}>Áthelyezés másik személyhez ({chosen.size})</button>
        </div>
      )}
      {dialog === 'split' && <SplitDialog person={data} contactIds={[...chosen]} onClose={() => setDialog(null)} />}
      {dialog === 'rename' && <RenameDialog person={data} onClose={() => setDialog(null)} />}
      {dialog === 'move' && <MoveDialog person={data} contactIds={[...chosen]} onClose={() => setDialog(null)} />}
      {dialog === 'report' && <ReportDialog personId={data.id} personName={data.name} onClose={() => setDialog(null)} />}
    </header>
  );
}

function SplitDialog({ person, contactIds, onClose }: { person: PersonDetail; contactIds: number[]; onClose(): void }) {
  const names = person.contacts.filter((c) => contactIds.includes(c.id)).map((c) => c.display_name || c.identifier);
  const [name, setName] = useState(names[0] ?? '');
  const [note, setNote] = useState('');
  const { busy, error, run } = useAction();
  const bump = useStore((s) => s.bump);
  const openPerson = useStore((s) => s.openPerson);
  return (
    <Modal title="Fiókok leválasztása" onClose={onClose}>
      <p>Ezek a fiókok és üzeneteik új személyhez kerülnek: <strong>{names.join(', ')}</strong>. Egy-az-egyben beszélgetés egészében átkerül, csoportból csak az ő üzeneteik. A művelet naplózott és visszavonható.</p>
      <label className="field">Az új személy neve<input value={name} onChange={(e) => setName(e.target.value)} autoFocus /></label>
      <label className="field">Indoklás (opcionális)<input value={note} onChange={(e) => setNote(e.target.value)} maxLength={300} /></label>
      {error && <p className="notice error" role="alert">{error}</p>}
      <div className="actions">
        <button type="button" onClick={onClose}>Mégse</button>
        <button type="button" className="primary" disabled={busy || !name.trim()} onClick={() => void run(async () => {
          const done = await apiPost<OperationDone>(`/persons/${person.id}/split`, { contact_ids: contactIds, new_name: name, note });
          bump();
          openPerson(done.person_id, name.trim());
          onClose();
        })}>Leválasztás</button>
      </div>
    </Modal>
  );
}

function RenameDialog({ person, onClose }: { person: PersonDetail; onClose(): void }) {
  const [name, setName] = useState(person.name);
  const { busy, error, run } = useAction();
  const retitleTab = useStore((s) => s.retitleTab);
  return (
    <Modal title="Átnevezés" onClose={onClose}>
      <label className="field">Név<input value={name} onChange={(e) => setName(e.target.value)} autoFocus /></label>
      {error && <p className="notice error" role="alert">{error}</p>}
      <div className="actions">
        <button type="button" onClick={onClose}>Mégse</button>
        <button type="button" className="primary" disabled={busy || !name.trim()} onClick={() => void run(async () => {
          await apiPost<OperationDone>(`/persons/${person.id}/rename`, { name });
          retitleTab(person.id, name.trim());
          onClose();
        })}>Mentés</button>
      </div>
    </Modal>
  );
}

const KIND_LABEL: Record<Operation['kind'], string> = { merge: 'Összevonás', split: 'Leválasztás', rename: 'Átnevezés', owner: 'Tulajdonos', move: 'Áthelyezés', identifier: 'Azonosító' };

export function OperationsView() {
  const { data, error } = useApi<Operation[]>('/operations');
  const { busy, error: undoError, run } = useAction();
  const bump = useStore((s) => s.bump);
  if (error) return <p className="notice error">{error}</p>;
  if (!data) return <p className="notice">Betöltés…</p>;
  return (
    <div className="panel-pad">
      <h2>Személy-műveletek</h2>
      <p className="muted">Minden összevonás, leválasztás és átnevezés itt és az audit-naplóban is megjelenik. Visszavonni csak a legutóbbi, még aktív műveletet lehet az érintett személyeknél.</p>
      {undoError && <p className="notice error" role="alert">{undoError}</p>}
      {!data.length && <p className="notice">Még nem volt művelet.</p>}
      <table className="table">
        <thead><tr><th>Időpont</th><th>Művelet</th><th>Részletek</th><th>Megjegyzés</th><th /></tr></thead>
        <tbody>
          {data.map((o) => (
            <tr key={o.id} className={o.undone ? 'undone' : ''}>
              <td>{formatTs(o.ts)}</td><td>{KIND_LABEL[o.kind]}</td><td>{o.summary}</td><td>{o.note}</td>
              <td>{o.undone ? <span className="muted">visszavonva</span>
                : <button type="button" disabled={!o.undoable || busy} title={o.undoable ? '' : 'Előbb a később végzett, érintett műveletet kell visszavonni.'}
                    onClick={() => void run(async () => { await apiPost(`/operations/${o.id}/undo`); bump(); })}>Visszavonás</button>}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Who is the evidence owner? Shows how each candidate was recognised and lets the investigator confirm or correct it. */
export function OwnerPanel() {
  const { data, error } = useApi<OwnerState>('/owner');
  const { data: people } = useApi<Person[]>('/persons');
  const [chosen, setChosen] = useState<number[] | null>(null);
  const [note, setNote] = useState('');
  const { busy, error: actionError, run } = useAction();
  const bump = useStore((s) => s.bump);
  if (error) return <p className="notice error">{error}</p>;
  if (!data) return <p className="notice">Betöltés…</p>;
  const current = data.owners.map((o) => o.id);
  const selected = chosen ?? current;
  const toggle = (id: number) => setChosen(selected.includes(id) ? selected.filter((x) => x !== id) : [...selected, id]);
  const listed = new Set(data.candidates.map((c) => c.person_id));
  const others = (people ?? []).filter((p) => !listed.has(p.id));
  const changed = selected.length > 0 && (selected.length !== current.length || selected.some((id) => !current.includes(id)));
  return (
    <section className="owner-panel" aria-labelledby="owner-title">
      <h3 id="owner-title">Saját fiókok (tulajdonos)</h3>
      <p className="muted">A küldött/kapott irány és az, hogy egy beszélgetés kinek az idővonalára kerül, a tulajdonostól függ. Több személyt is megjelölhetsz, ha ugyanannak az embernek több fiókja külön személyként szerepel.</p>
      {!data.candidates.length && <p className="notice">Még nincs jelölt. Importálj adatot, vagy válaszd ki a személyt lent.</p>}
      <ul className="candidates">
        {data.candidates.map((c) => (
          <li key={c.person_id}>
            <label><input type="checkbox" checked={selected.includes(c.person_id)} onChange={() => toggle(c.person_id)} /> <strong>{c.name}</strong> <span className="muted">pontszám: {c.score}</span></label>
            <ul className="reasons">{c.reasons.map((r) => <li key={r}>{r}</li>)}</ul>
          </li>
        ))}
      </ul>
      {others.length > 0 && (
        <label className="field">Másik személy hozzáadása
          <select value="" onChange={(e) => e.target.value && toggle(Number(e.target.value))}>
            <option value="">Válassz…</option>
            {others.filter((p) => !selected.includes(p.id)).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
        </label>
      )}
      {selected.filter((id) => !listed.has(id)).map((id) => <p key={id}>＋ {people?.find((p) => p.id === id)?.name}</p>)}
      <label className="field">Indoklás (opcionális)<input value={note} onChange={(e) => setNote(e.target.value)} maxLength={300} /></label>
      {actionError && <p className="notice error" role="alert">{actionError}</p>}
      <button type="button" className="primary" disabled={busy || !changed} onClick={() => void run(async () => {
        await apiPost<OperationDone>('/owner', { person_ids: selected, note });
        setChosen(null);
        setNote('');
        bump();
      })}>Tulajdonos beállítása</button>
      <p className="muted">A művelet újraszámolja az irányt és az idővonalakat; naplózott, és a Személy-műveletek nézetben visszavonható.</p>
    </section>
  );
}

const IDENTIFIER_LABEL: Record<Identifier['kind'], string> = { phone: 'Telefonszám', email: 'E-mail-cím', username: 'Felhasználónév' };

/** Identifiers of a person: the ones that came with imported accounts (read-only) and the ones typed in by hand (editable, logged). */
function IdentityEditor({ person }: { person: PersonDetail }) {
  const [kind, setKind] = useState<Identifier['kind']>('phone');
  const [value, setValue] = useState('');
  const { busy, error, run } = useAction();
  const bump = useStore((s) => s.bump);
  const retitleTab = useStore((s) => s.retitleTab);
  return (
    <section className="identity" aria-label="Azonosítók">
      <ul className="chips">
        {person.identifiers.map((i) => (
          <li key={`${i.id ?? 'a'}-${i.kind}-${i.value}`} className={i.origin === 'manual' ? 'chip manual' : 'chip'} title={i.origin === 'manual' ? 'Kézzel hozzáadva' : i.origin.includes('név') ? `A névjegyzékből: ${i.origin}` : `Az importált ${PLATFORM_LABEL[i.origin] ?? i.origin}-fiókból`}>
            <span className="muted">{IDENTIFIER_LABEL[i.kind]}</span> <span className="mono">{i.kind === 'phone' ? `+${i.value}` : i.value}</span>
            {i.names.map((name) => (
              <span key={name} className="book-name">névjegyzék: <strong>{name}</strong>
                {name !== person.name && <button type="button" title="A személy átnevezése erre (visszavonható)" disabled={busy} onClick={() => void run(async () => { await apiPost(`/persons/${person.id}/rename`, { name }); retitleTab(person.id, name); })}>név átvétele</button>}
              </span>
            ))}
            {i.id !== null && <button type="button" aria-label={`${i.raw} eltávolítása`} disabled={busy} onClick={() => void run(async () => { await apiPost(`/identifiers/${i.id}/remove`); bump(); })}>×</button>}
          </li>
        ))}
        {!person.identifiers.length && <li className="muted">Még nincs telefonszám vagy e-mail-cím.</li>}
      </ul>
      <form className="identity-form" onSubmit={(e) => {
        e.preventDefault();
        if (!value.trim()) return;
        void run(async () => { await apiPost(`/persons/${person.id}/identifiers`, { kind, value }); setValue(''); bump(); });
      }}>
        <select aria-label="Azonosító fajtája" value={kind} onChange={(e) => setKind(e.target.value as Identifier['kind'])}>
          {Object.entries(IDENTIFIER_LABEL).map(([k, label]) => <option key={k} value={k}>{label}</option>)}
        </select>
        <input aria-label="Azonosító értéke" value={value} onChange={(e) => setValue(e.target.value)} placeholder={kind === 'phone' ? '+36 30 123 4567' : kind === 'email' ? 'nev@példa.hu' : 'felhasználónév'} />
        <button type="submit" disabled={busy || !value.trim()}>Hozzáadás</button>
      </form>
      {error && <p className="notice error" role="alert">{error}</p>}
    </section>
  );
}

function MoveDialog({ person, contactIds, onClose }: { person: PersonDetail; contactIds: number[]; onClose(): void }) {
  const { data: people } = useApi<Person[]>('/persons');
  const [target, setTarget] = useState('');
  const [note, setNote] = useState('');
  const { busy, error, run } = useAction();
  const bump = useStore((s) => s.bump);
  const openPerson = useStore((s) => s.openPerson);
  const names = person.contacts.filter((c) => contactIds.includes(c.id)).map((c) => c.display_name || c.identifier);
  const options = (people ?? []).filter((p) => p.id !== person.id);
  return (
    <Modal title="Fiókok áthelyezése" onClose={onClose}>
      <p>Ezek a fiókok és üzeneteik a kiválasztott meglévő személyhez kerülnek: <strong>{names.join(', ')}</strong>. A művelet naplózott és visszavonható.</p>
      <label className="field">Cél-személy
        <select value={target} onChange={(e) => setTarget(e.target.value)} autoFocus>
          <option value="">Válassz…</option>
          {options.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select>
      </label>
      <label className="field">Indoklás (opcionális)<input value={note} onChange={(e) => setNote(e.target.value)} maxLength={300} /></label>
      {error && <p className="notice error" role="alert">{error}</p>}
      <div className="actions">
        <button type="button" onClick={onClose}>Mégse</button>
        <button type="button" className="primary" disabled={busy || !target} onClick={() => void run(async () => {
          const done = await apiPost<OperationDone>(`/persons/${person.id}/move`, { contact_ids: contactIds, to_person_id: Number(target), note });
          bump();
          openPerson(done.person_id, options.find((p) => p.id === Number(target))?.name ?? '');
          onClose();
        })}>Áthelyezés</button>
      </div>
    </Modal>
  );
}

const SUGGESTION_TABS: { id: SuggestionKind | 'all'; label: string }[] = [
  { id: 'all', label: 'Mind' }, { id: 'strong', label: 'Erős' }, { id: 'same', label: 'Azonos név' },
  { id: 'similar', label: 'Hasonló név' }, { id: 'part', label: 'Névrészlet' },
];
const SUGGESTION_LABEL: Record<SuggestionKind, string> = { strong: 'azonosító', same: 'azonos név', similar: 'hasonló név', part: 'névrészlet' };

interface GroupItem { other: Person; strength: 'strong' | 'weak'; kind: SuggestionKind; reasons: string[]; shared_conversations: number }
interface SuggestionGroup { hub: Person; strength: 'strong' | 'weak'; ambiguous: boolean; items: GroupItem[] }

const n = (v: number) => v.toLocaleString('hu-HU');

/** One person and the people who may be the same human: one decision – which one, if any. Merging one dismisses the
 *  others of the group (they were the alternatives); "none of them" dismisses them all. Every step is logged; a merge
 *  can be undone. */
function Group({ group, kind, onMerge }: { group: SuggestionGroup; kind: SuggestionKind | 'all'; onMerge(pair: [Person, Person], others: GroupItem[]): void }) {
  const { busy, error, run } = useAction();
  const bump = useStore((s) => s.bump);
  const openPerson = useStore((s) => s.openPerson);
  const items = kind === 'all' ? group.items : group.items.filter((x) => x.kind === kind);
  const dismiss = (list: GroupItem[]) => void run(async () => {
    await apiPost('/suggestions/dismiss-many', { pairs: list.map((x) => ({ a: group.hub.id, b: x.other.id })) });
    bump();
  });
  const many = group.items.length > 1;
  const who = (p: Person) => (
    <>
      <button type="button" className="link" onClick={() => openPerson(p.id, p.name)}>{p.name}</button>
      {' '}<span className="muted">{n(p.messages)} üzenet{p.first_ts ? ` · ${formatRange(p.first_ts, p.last_ts)}` : ''}</span>
    </>
  );
  return (
    <li className={`suggestion-group ${group.strength}${group.ambiguous ? ' ambiguous' : ''}`}>
      <div className="suggestion-hub">
        {who(group.hub)}
        {many && <span className="muted"> – {n(group.items.length)} lehetséges személy{group.ambiguous ? ' (csak a név alapján: legfeljebb egy lehet ő)' : ''}</span>}
      </div>
      <ul className="suggestion-candidates">
        {items.map((x) => (
          <li key={x.other.id} className={`suggestion ${x.strength}`}>
            <div>
              <span className={`strength ${x.strength}`}>{x.strength === 'strong' ? 'Erős' : `Gyenge · ${SUGGESTION_LABEL[x.kind]}`}</span>{' '}
              {!many && <>{who(group.hub)}{' ↔ '}</>}{who(x.other)}
              {x.shared_conversations > 0 && <span className="shared-conv" title="Ugyanazokban a (csoportos) beszélgetésekben írtak – ugyanaz az ember ritkán ír két néven ugyanoda">
                {' · '}{n(x.shared_conversations)} közös beszélgetés</span>}
              <ul className="reasons">{x.reasons.map((r) => <li key={r}>{r}</li>)}</ul>
            </div>
            <div className="suggestion-actions">
              <button type="button" className="primary" disabled={busy}
                onClick={() => onMerge([group.hub, x.other], group.items.filter((o) => o.other.id !== x.other.id))}>{many ? 'Ez az: összevonás…' : 'Összevonás…'}</button>
              <button type="button" disabled={busy} onClick={() => dismiss([x])}>Nem ugyanaz</button>
            </div>
          </li>
        ))}
      </ul>
      {many && (
        <div className="suggestion-actions group-actions">
          <button type="button" disabled={busy} onClick={() => dismiss(group.items)}>Egyik sem ({n(group.items.length)} javaslat elvetése)</button>
        </div>
      )}
      {error && <p className="notice error" role="alert">{error}</p>}
    </li>
  );
}

/** Pairs that may be the same human, with the reason, gathered around the person they share. Accepting merges them
 *  (logged, undoable); dismissing hides the pair for good. */
export function SuggestionsView() {
  const { data, error } = useApi<SuggestionGroup[]>('/suggestions/groups');
  const [merge, setMerge] = useState<{ pair: [Person, Person]; others: GroupItem[] } | null>(null);
  const bump = useStore((s) => s.bump);
  const [kind, setKind] = useState<SuggestionKind | 'all'>('all');
  if (error) return <p className="notice error">{error}</p>;
  if (!data) return <p className="notice">Betöltés…</p>;
  const pairs = data.flatMap((g) => g.items);
  const shown = kind === 'all' ? data : data.filter((g) => g.items.some((x) => x.kind === kind));
  const groups = data.filter((g) => g.items.length > 1).length;
  return (
    <div className="panel-pad">
      <h2>Összevonási javaslatok</h2>
      <p className="muted">Azonos telefonszám vagy e-mail-cím erős jelzés. A név csak gyenge jelzés: azonos név (ékezet és sorrend nélkül), hasonló név (egy betű eltérés, rövidebb alak, -né alak) vagy névrészlet. Ha egy személyhez több lehetséges párt is talált, egy csoportban látszanak: válaszd ki, melyik az (a többi javaslat ekkor elvetődik), vagy vesd el mind. Semmi nem olvad össze magától, és minden összevonás visszavonható. A közös beszélgetés inkább amellett szól, hogy két különböző emberről van szó.</p>
      {!data.length && <p className="notice">Nincs javaslat.</p>}
      {data.length > 0 && (
        <>
          <p><strong>{n(pairs.length)}</strong> javaslat, <strong>{n(data.length)}</strong> döntés{groups ? ` (${n(groups)} csoportban több lehetséges személy)` : ''}.</p>
          <div className="seg-switch suggestion-filter" role="tablist" aria-label="Javaslat fajtája">
            {SUGGESTION_TABS.map((t) => {
              const count = t.id === 'all' ? pairs.length : pairs.filter((s) => s.kind === t.id).length;
              if (t.id !== 'all' && !count) return null;
              return (
                <button key={t.id} type="button" role="tab" aria-selected={kind === t.id} className={kind === t.id ? 'on' : ''} onClick={() => setKind(t.id)}>
                  {t.label} <span className="count">{n(count)}</span>
                </button>
              );
            })}
          </div>
        </>
      )}
      <ul className="suggestions">
        {shown.map((g) => <Group key={g.hub.id} group={g} kind={kind} onMerge={(pair, others) => setMerge({ pair, others })} />)}
      </ul>
      {merge && (
        <MergeDialog pair={merge.pair} onClose={() => { setMerge(null); bump(); }}
          note={merge.others.length ? `A csoport többi ${n(merge.others.length)} javaslata („nem ugyanaz”) elvetődik.` : undefined}
          before={merge.others.length ? async () => {
            await apiPost('/suggestions/dismiss-many', { pairs: merge.others.map((x) => ({ a: merge.pair[0].id, b: x.other.id })) });
          } : undefined} />
      )}
    </div>
  );
}
