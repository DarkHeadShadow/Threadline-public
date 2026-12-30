import { useEffect, useState } from 'react';
import { AddToReport } from './AddToReport';
import { apiGet, apiPost } from '../api';
import { formatTs, PLATFORM_GLYPH, PLATFORM_LABEL } from '../format';
import { useStore } from '../store';
import { highlight } from './keywordMatch';
import { MarkToggle, setMarked } from './Marks';
import { useAction } from './PeopleOps';
import { ReportDialog } from './Reports';
import { useApi } from './Views';
import { ExportMenu } from './Export';

interface KeywordList { id: number; name: string; terms: string; created_at: number; updated_at: number; term_count: number }
interface TermCount { term: string; count: number; error: string }
interface PersonCount { person_id: number | null; person: string; count: number }
interface Hit {
  message_id: number; ts: number; direction: string; sender: string; body: string; platform: string; conversation: string;
  person_id: number | null; person: string; terms: string[]; marked: boolean;
  found_in?: ('message' | 'image' | 'audio')[]; attachment_text?: string; attachment_review?: '' | 'checked' | 'corrected';
}
interface Hits { messages: number; filtered: number; terms: TermCount[]; persons: PersonCount[]; items: Hit[]; ids: number[]; truncated_ids: boolean }

const PAGE = 100;
import { PRESETS, presetText } from './keywordPresets';

const EXAMPLE = '# soronként egy kifejezés; a # kezdetű sor megjegyzés\nfenyeget*\nmegöl*\npénz*\nnem fogod megúszni';

function Editor({ list, preset, onDone }: { list: KeywordList | null; preset?: { name: string; terms: string }; onDone(id: number | null): void }) {
  const [name, setName] = useState(list?.name ?? preset?.name ?? '');
  const [terms, setTerms] = useState(list?.terms ?? preset?.terms ?? '');
  const { busy, error, run } = useAction();
  return (
    <form className="kw-editor" onSubmit={(e) => {
      e.preventDefault();
      void run(async () => {
        const saved = await apiPost<KeywordList>(list ? `/keyword-lists/${list.id}/edit` : '/keyword-lists', { name, terms });
        onDone(saved.id);
      });
    }}>
      <label className="field">A lista neve<input value={name} maxLength={80} onChange={(e) => setName(e.target.value)} placeholder="pl. Fenyegetés" autoFocus /></label>
      <label className="field">Kifejezések (soronként egy)
        <textarea value={terms} rows={10} onChange={(e) => setTerms(e.target.value)} placeholder={EXAMPLE} spellCheck={false} />
      </label>
      <p className="muted kw-help">
        Kis- és nagybetű, ékezet nem számít (<code>penz*</code> = <code>pénz*</code>). A <code>*</code> a szó végén bármilyen toldalékot enged
        (<code>fenyeget*</code>: fenyegetés, fenyegetett); <code>*</code> nélkül csak a pontos szó. Több szó: kifejezés, ebben a sorrendben,
        egymás mellett. Csak az üzenetek szövegében keres.
      </p>
      {error && <p className="notice error" role="alert">{error}</p>}
      <div className="actions">
        <button type="button" onClick={() => onDone(list?.id ?? null)}>Mégse</button>
        <button type="submit" className="primary" disabled={busy || !name.trim() || !terms.trim()}>{busy ? 'Mentés…' : 'Mentés'}</button>
      </div>
    </form>
  );
}

function Results({ list }: { list: KeywordList }) {
  const [term, setTerm] = useState<string | null>(null);
  const [person, setPerson] = useState<PersonCount | null>(null);
  const [data, setData] = useState<Hits | null>(null);
  const [more, setMore] = useState<Hit[]>([]);
  const [error, setError] = useState('');
  const revision = useStore((s) => s.marksRevision);
  const focus = useStore((s) => s.focusMessage);
  const { busy, error: actionError, run } = useAction();
  const [reporting, setReporting] = useState(false);
  const params = (offset: number) => ({ term: term ?? undefined, person_id: person?.person_id ?? undefined, offset, limit: PAGE });

  useEffect(() => { setTerm(null); setPerson(null); }, [list.id, list.updated_at]);
  useEffect(() => {
    const controller = new AbortController();
    setError('');
    apiGet<Hits>(`/keyword-lists/${list.id}/hits`, params(0), controller.signal)
      .then((d) => { setData(d); setMore([]); })
      .catch((e: unknown) => { if (!controller.signal.aborted) setError(e instanceof Error ? e.message : String(e)); });
    return () => controller.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [list.id, list.updated_at, term, person?.person_id, revision]);

  if (error) return <p className="notice error">{error}</p>;
  if (!data) return <p className="notice">Keresés…</p>;
  const items = [...data.items, ...more];
  const terms = list.terms.split('\n').map((t) => t.trim()).filter((t) => t && !t.startsWith('#'));
  return (
    <div className="kw-results">
      <p className="kw-total">
        <strong>{data.messages.toLocaleString('hu-HU')} üzenetben</strong> van találat
        {(term || person) && <> · a szűréssel <strong>{data.filtered.toLocaleString('hu-HU')}</strong>{' '}
          <button type="button" className="link" onClick={() => { setTerm(null); setPerson(null); }}>Szűrés törlése</button></>}
      </p>
      <div className="kw-chips" aria-label="Kifejezések">
        {data.terms.map((t) => (
          <button key={t.term} type="button" className={`chip${term === t.term ? ' on' : ''}${t.error ? ' bad' : ''}`} aria-pressed={term === t.term}
            title={t.error || 'Csak ennek a kifejezésnek a találatai'} disabled={!t.count} onClick={() => setTerm(term === t.term ? null : t.term)}>
            {t.term} <span className="count">{t.error ? '!' : t.count.toLocaleString('hu-HU')}</span>
          </button>
        ))}
      </div>
      {data.persons.length > 0 && (
        <div className="kw-chips" aria-label="Személyek">
          {data.persons.slice(0, 30).map((p) => (
            <button key={String(p.person_id)} type="button" className={`chip${person?.person_id === p.person_id ? ' on' : ''}`} aria-pressed={person?.person_id === p.person_id}
              onClick={() => setPerson(person?.person_id === p.person_id ? null : p)}>
              {p.person} <span className="count">{p.count.toLocaleString('hu-HU')}</span>
            </button>
          ))}
          {data.persons.length > 30 && <span className="muted">+{data.persons.length - 30} további személy</span>}
        </div>
      )}
      {actionError && <p className="notice error" role="alert">{actionError}</p>}
      {data.filtered > 0 && (
        <div className="kw-actions">
          <button type="button" disabled={busy} title="A listában látható (szűrt) összes találat megjelölése; a megjelöltekből jelentés készíthető"
            onClick={() => void run(() => setMarked(data.ids, true))}>
            ★ Mind megjelölése ({data.ids.length.toLocaleString('hu-HU')})
          </button>
          <button type="button" className="primary" title="Jelentés a látható (szűrt) találatokból, a talált szavak kiemelve" onClick={() => setReporting(true)}>Jelentés a találatokból…</button>
          <ExportMenu request={{ kind: 'keyword', keyword_list_id: list.id, term: term ?? undefined, person_id: person?.person_id ?? undefined }} />
          <AddToReport label="A találatok a jelentésbe" items={data.ids.slice(0, 1000).map((id) => ({ kind: 'message' as const, ref: String(id) }))} />
          {data.ids.length > 1000 && <span className="muted">(egyszerre az első 1000)</span>}
          {data.truncated_ids && <span className="muted">Egyszerre legfeljebb 5000 jelölhető; szűkíts kifejezésre vagy személyre.</span>}
        </div>
      )}
      <ol className="kw-hits">
        {items.map((h) => (
          <li key={h.message_id} className={`marked-item ${h.direction}`} style={{ ['--p' as string]: `var(--p-${h.platform}, var(--accent))` }}>
            <MarkToggle message={{ id: h.message_id, marked: h.marked }} />
            <button type="button" className="marked-open" title="Megnyitás az idővonalon"
              onClick={() => focus({ message_id: h.message_id, ts: h.ts, person_id: h.person_id, person: h.person })}>
              <span className="marked-head">
                <span className="badge" aria-hidden="true">{PLATFORM_GLYPH[h.platform] ?? '?'}</span>
                <strong>{h.sender || '—'}</strong>
                <span className="muted">{formatTs(h.ts)} · {PLATFORM_LABEL[h.platform] ?? h.platform}{h.conversation ? ` · ${h.conversation}` : ''}</span>
                <span className="kw-hit-terms">{h.terms.join(', ')}</span>
              </span>
              {h.body && <span className="kw-snippet">{highlight(h.body, terms).map((p, i) => (p.hit ? <mark key={i}>{p.text}</mark> : <span key={i}>{p.text}</span>))}</span>}
              {h.attachment_text && (
                <span className="kw-read-text">
                  <span className="ent-occ-source">
                    {h.found_in?.includes('audio') && h.found_in?.includes('image') ? '🖼🎙 Kép szövege / hangüzenet átirata'
                      : h.found_in?.includes('audio') ? '🎙 Hangüzenet átirata' : '🖼 Szöveg a képen'} ({READ_STATE[h.attachment_review ?? '']})
                  </span>
                  <span className="kw-snippet">{highlight(h.attachment_text, terms).map((p, i) => (p.hit ? <mark key={i}>{p.text}</mark> : <span key={i}>{p.text}</span>))}</span>
                </span>
              )}
            </button>
          </li>
        ))}
      </ol>
      {reporting && <ReportDialog personId={person?.person_id ?? null} personName={person?.person ?? ''} keyword={{ id: list.id, name: list.name, term }} onClose={() => setReporting(false)} />}
      {items.length < data.filtered && (
        <button type="button" disabled={busy} onClick={() => void run(async () => {
          const page = await apiGet<Hits>(`/keyword-lists/${list.id}/hits`, params(items.length));
          setMore((m) => [...m, ...page.items]);
        })}>Továbbiak ({(data.filtered - items.length).toLocaleString('hu-HU')})</button>
      )}
    </div>
  );
}

/** Saved keyword lists, run over every message of the case; the hits per term and per person, in time order. */
/** How far a text read from an attachment can be trusted: machine-read, or checked / corrected by the investigator. */
const READ_STATE: Record<string, string> = { '': 'gépi felismerés – a fájl a mérvadó', checked: 'ellenőrzött', corrected: 'javított' };

export function KeywordsView() {
  const [revision, setRevision] = useState(0);
  const { data, error } = useApi<KeywordList[]>('/keyword-lists', { r: revision });
  const [selected, setSelected] = useState<number | null>(null);
  const [editing, setEditing] = useState<'new' | 'edit' | `preset:${string}` | null>(null);
  const [presetMenu, setPresetMenu] = useState(false);
  const preset = typeof editing === 'string' && editing.startsWith('preset:') ? PRESETS.find((x) => `preset:${x.key}` === editing) : undefined;
  const { busy, error: actionError, run } = useAction();
  const current = data?.find((l) => l.id === selected) ?? null;
  useEffect(() => { if (data?.length && selected === null && !editing) setSelected(data[0].id); }, [data, selected, editing]);
  if (error) return <p className="notice error">{error}</p>;
  return (
    <section className="panel-pad keywords-view">
      <h2>Kulcsszólisták</h2>
      <p className="muted">Elmentett kifejezések (pl. fenyegetés, pénz, drog), amelyeket a program az ügy összes üzenetében – a képek szövegében és a hangüzenetek átiratában is – megkeres, és kifejezésenként, személyenként megszámol. A listák módosítása az audit-naplóba kerül; a találatokat megjelölheted, és a megjelöltekből jelentés készíthető.</p>
      <div className="kw-layout">
        <nav className="kw-lists" aria-label="Listák">
          {(data ?? []).map((l) => (
            <button key={l.id} type="button" className={l.id === selected && editing !== 'new' && !preset ? 'on' : ''} onClick={() => { setSelected(l.id); setEditing(null); }}>
              <strong>{l.name}</strong> <span className="muted">{l.term_count} kifejezés</span>
            </button>
          ))}
          <button type="button" className="kw-new" onClick={() => setEditing('new')}>+ Új lista</button>
          <button type="button" className="kw-new" aria-expanded={presetMenu} title="Kész listák jellegzetes mintákra – mentés előtt átírhatók"
            onClick={() => setPresetMenu((m) => !m)}>+ Kész lista {presetMenu ? '▴' : '▾'}</button>
          {presetMenu && PRESETS.map((x) => (
            <button key={x.key} type="button" className={`kw-preset${preset?.key === x.key ? ' on' : ''}`} onClick={() => { setEditing(`preset:${x.key}`); setPresetMenu(false); }}>
              <strong>{x.name}</strong> <span className="muted">{x.about}</span>
            </button>
          ))}
        </nav>
        <div className="kw-main">
          {actionError && <p className="notice error" role="alert">{actionError}</p>}
          {editing && (
            <Editor key={editing === 'edit' ? current?.id : editing} list={editing === 'edit' ? current : null} preset={preset ? { name: preset.name, terms: presetText(preset) } : undefined}
              onDone={(id) => { setEditing(null); if (id !== null) setSelected(id); setRevision((r) => r + 1); }} />
          )}
          {!editing && data && data.length === 0 && <p className="notice">Még nincs kulcsszólista. Az „+ Új lista” gombbal hozhatsz létre egyet.</p>}
          {!editing && current && (
            <>
              <div className="kw-head">
                <h3>{current.name}</h3>
                <button type="button" onClick={() => setEditing('edit')}>Szerkesztés</button>
                <button type="button" disabled={busy} onClick={() => {
                  if (window.confirm(`Törlöd a(z) „${current.name}” listát? (A kifejezései az audit-naplóban megmaradnak.)`)) {
                    void run(async () => { await apiPost(`/keyword-lists/${current.id}/delete`, {}); setSelected(null); setRevision((r) => r + 1); });
                  }
                }}>Törlés</button>
              </div>
              <Results list={current} />
            </>
          )}
        </div>
      </div>
    </section>
  );
}
