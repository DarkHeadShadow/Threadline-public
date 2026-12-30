import { useEffect, useState } from 'react';
import { apiGet } from '../api';
import { formatTs } from '../format';
import { useStore } from '../store';
import { Modal } from './PeopleOps';

export interface ThreadItem {
  header_id: string; depth: number; message_id: number | null; ts: number | null; sender: string; from_addr: string;
  direction: string; subject: string; snippet: string; attachments: number; person_id: number | null; earlier_than_parent: boolean;
}
export interface EmailThread { items: ThreadItem[]; messages: number; missing: number; truncated: boolean }

const MAX_INDENT = 8;
const stripRe = (s: string) => s.replace(/^\s*((re|fw|fwd|vá|válasz|tov|továbbítás)\s*(\[\d+\])?\s*:\s*)+/i, '').trim();

/** The whole exchange around one mail, built from its headers only. Missing mails and replies dated before what they
 *  answer are shown, not smoothed over. Clicking a mail selects it, so its source shows in the detail panel. */
export function EmailThreadDialog({ messageId, onClose }: { messageId: number; onClose(): void }) {
  const [data, setData] = useState<EmailThread | null>(null);
  const [error, setError] = useState('');
  const select = useStore((s) => s.selectMessage);
  useEffect(() => {
    const controller = new AbortController();
    apiGet<EmailThread>(`/messages/${messageId}/thread`, {}, controller.signal)
      .then(setData)
      .catch((e: unknown) => { if (!controller.signal.aborted) setError(e instanceof Error ? e.message : String(e)); });
    return () => controller.abort();
  }, [messageId]);

  const rootSubject = stripRe(data?.items.find((i) => i.message_id !== null)?.subject ?? '');
  const anomalies = data?.items.filter((i) => i.earlier_than_parent).length ?? 0;

  return (
    <Modal title="Levélváltás" onClose={onClose} wide>
      <p className="original-note">
        A szál csak a levelek fejlécéből épül (Message-ID, In-Reply-To, References); hasonló tárgy alapján nem kapcsol össze leveleket.
      </p>
      {error && <p className="notice error">{error}</p>}
      {!data && !error && <p className="notice">Betöltés…</p>}
      {data && (
        <>
          <p className="thread-summary">
            {data.messages} levél{data.missing > 0 && <> · <span className="partial">{data.missing} hiányzó láncszem</span></>}
            {anomalies > 0 && <> · <span className="partial">{anomalies} válasz korábbi, mint amire válaszol</span></>}
            {data.truncated && <> · <span className="partial">a szál túl nagy, csak egy része látszik</span></>}
          </p>
          <ol className="thread-list">
            {data.items.map((item) => {
              const indent = { ['--depth' as string]: Math.min(item.depth, MAX_INDENT) };
              if (item.message_id === null) {
                return (
                  <li key={item.header_id} className="thread-item missing" style={indent}>
                    <div className="thread-head"><strong>Hiányzó levél</strong> – a fejlécek hivatkoznak rá, de nincs az ügyben</div>
                    <div className="mono">Message-ID: {item.header_id}</div>
                  </li>
                );
              }
              const id = item.message_id;
              const subject = stripRe(item.subject);
              return (
                <li key={item.header_id} className={`thread-item ${item.direction} ${id === messageId ? 'current' : ''}`} style={indent}>
                  <button type="button" onClick={() => select(id)} aria-current={id === messageId ? 'true' : undefined}>
                    <div className="thread-head">
                      <strong>{item.sender || item.from_addr}</strong>
                      <span className="muted">{item.ts !== null ? formatTs(item.ts) : ''}</span>
                      {item.attachments > 0 && <span className="muted">📎 {item.attachments}</span>}
                    </div>
                    {subject !== rootSubject && <div className="thread-subject">{item.subject}</div>}
                    {item.earlier_than_parent && <div className="partial">Korábbi dátumú, mint a levél, amelyre válaszol (óra, időzóna vagy módosítás?)</div>}
                    {item.snippet && <div className="thread-snippet">{item.snippet}</div>}
                  </button>
                </li>
              );
            })}
          </ol>
        </>
      )}
    </Modal>
  );
}
