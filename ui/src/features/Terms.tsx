import { useState } from 'react';
import { formatRange } from '../format';
import { useStore } from '../store';
import { useApi } from './Views';

export interface Term { word: string; count: number; messages: number; rest: number; z: number }
interface User { person_id: number; person: string; count: number; messages: number; first_ts: number; last_ts: number }

const n = (v: number) => v.toLocaleString('hu-HU');

/** Who writes this word, how often, and a search for it across the case. */
function WordUsers({ word }: { word: string }) {
  const { data, error } = useApi<User[]>('/terms/users', { word });
  const openPerson = useStore((s) => s.openPerson);
  const openSearch = useStore((s) => s.openSearch);
  const openTerm = useStore((s) => s.openTerm);
  return (
    <div className="term-users">
      <button type="button" className="link" onClick={() => openSearch(word)}>🔎 Keresés: „{word}”</button>{' '}
      <button type="button" className="link" onClick={() => openTerm(word)}>📈 A szó útja időben</button>
      {error && <span className="notice error">{error}</span>}
      {!data && !error && <span className="muted"> Betöltés…</span>}
      {data && data.length > 0 && (
        <ul className="profile-list">
          {data.map((u) => (
            <li key={u.person_id}><button type="button" className="link" onClick={() => openPerson(u.person_id, u.person)}>{u.person}</button>
              <span className="muted"> · {n(u.count)}× {n(u.messages)} üzenetben · {formatRange(u.first_ts, u.last_ts)}</span></li>
          ))}
        </ul>
      )}
      {data && data.length === 0 && <span className="muted"> Senki nem írta saját üzenetben.</span>}
    </div>
  );
}

/** Words as chips with their counts; one opens who writes it. */
export function TermChips({ items, label }: { items: { word: string; text: string; title?: string }[]; label: string }) {
  const [open, setOpen] = useState<string | null>(null);
  if (!items.length) return <p className="muted">Nincs feltűnően gyakori szó.</p>;
  return (
    <>
      <div className="kw-chips term-chips" aria-label={label}>
        {items.map((t) => (
          <button key={t.word} type="button" className={`chip${open === t.word ? ' on' : ''}`} title={t.title}
            onClick={() => setOpen(open === t.word ? null : t.word)}>{t.word} <span className="count">{t.text}</span></button>
        ))}
      </div>
      {open && <WordUsers word={open} />}
    </>
  );
}

export const TERMS_HELP = 'Szavak, amelyeket az ügy többi részénél feltűnően gyakrabban ír (töltelékszavak és rendszerszövegek nélkül) – a témák és a szleng- vagy fedőszavak gyors képe. Egy szóra kattintva: ki írja még, és keresés.';

/** A conversation's own words (a group card). */
export function ConversationTerms({ conversationId }: { conversationId: number }) {
  const { data } = useApi<{ tokens: number; terms: Term[] }>('/terms', { conversation_id: conversationId });
  if (!data || !data.terms.length) return null;
  return (
    <div className="group-terms">
      <strong>Jellemző kifejezések</strong> <span className="muted" title={TERMS_HELP}>ⓘ</span>
      <TermChips label="A csoport jellemző kifejezései" items={data.terms.slice(0, 20).map((t) => ({ word: t.word, text: n(t.count), title: `${n(t.count)}× ${n(t.messages)} üzenetben; az ügy többi részében ${n(t.rest)}×` }))} />
    </div>
  );
}
