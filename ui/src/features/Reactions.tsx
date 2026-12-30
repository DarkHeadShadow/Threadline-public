import type { Reaction } from '../api';
import { formatTs, formatUtc } from '../format';

const UNNAMED = 'névtelen (az export csak a számot adja meg)';

/** Reactions grouped by emoji, in first-seen order: [emoji, actor names]. */
export function groupReactions(reactions: Reaction[]): [string, string[]][] {
  const groups = new Map<string, string[]>();
  for (const r of reactions) {
    const actors = groups.get(r.emoji) ?? [];
    actors.push(r.actor || UNNAMED);
    groups.set(r.emoji, actors);
  }
  return [...groups];
}

/** Compact chips under a message bubble. Plain spans: the bubble itself is a button, so nothing inside may be interactive. */
export function ReactionSummary({ reactions }: { reactions: Reaction[] }) {
  if (reactions.length === 0) return null;
  const groups = groupReactions(reactions);
  const label = groups.map(([emoji, actors]) => `${emoji} ${actors.join(', ')}`).join('; ');
  return (
    <span className="msg-reactions" aria-label={`Reakciók: ${label}`} title={label}>
      {groups.map(([emoji, actors]) => (
        <span key={emoji} className="reaction-chip">
          <span aria-hidden="true">{emoji}</span>
          {actors.length > 1 && <span className="reaction-count" aria-hidden="true">{actors.length}</span>}
        </span>
      ))}
    </span>
  );
}

/** Every reaction in the source panel: who, with what, and when (when the export says). */
export function ReactionList({ reactions, utc }: { reactions: Reaction[]; utc: boolean }) {
  return (
    <ul className="reaction-list">
      {reactions.map((r, i) => (
        <li key={i}>
          <span className="reaction-emoji" aria-hidden="true">{r.emoji}</span>
          <span>{r.actor || UNNAMED}</span>
          <span className="mono reaction-time">{r.ts === null ? 'időpont nincs az exportban' : utc ? formatUtc(r.ts) : formatTs(r.ts)}</span>
        </li>
      ))}
    </ul>
  );
}
