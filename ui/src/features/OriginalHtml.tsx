import { useEffect, useState } from 'react';
import { apiGet } from '../api';
import { Modal } from './PeopleOps';

interface OriginalHtml { html: string; inline_images: number; missing_inline: number; remote_blocked: number }

/**
 * The HTML e-mail as its sender formatted it. Two independent walls keep it inert:
 * - sandbox="" with no allowances: no scripts, forms, pop-ups or navigation, and an opaque origin, so it cannot
 *   reach the token, the API or this page;
 * - the server puts a Content-Security-Policy <meta> first in the document: only inline styles and data: images load,
 *   so remote images (tracking pixels) are never requested.
 */
export function OriginalHtmlDialog({ messageId, onClose }: { messageId: number; onClose(): void }) {
  const [data, setData] = useState<OriginalHtml | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    apiGet<OriginalHtml>(`/messages/${messageId}/original`, {}, controller.signal)
      .then(setData)
      .catch((e: unknown) => { if (!controller.signal.aborted) setError(e instanceof Error ? e.message : String(e)); });
    return () => controller.abort();
  }, [messageId]);

  const notes: string[] = [];
  if (data?.inline_images) notes.push(`${data.inline_images} beágyazott kép a levél saját mellékleteiből`);
  if (data?.missing_inline) notes.push(`${data.missing_inline} beágyazott kép nem jeleníthető meg (nincs az exportban, vagy nem biztonságos képtípus)`);
  if (data?.remote_blocked) notes.push(`${data.remote_blocked} külső hivatkozás letiltva (pl. követőpixel)`);

  return (
    <Modal title="Eredeti formázás" onClose={onClose} wide>
      <p className="original-note">
        Csak megtekintés: szkriptek nem futnak, külső tartalom nem töltődik le, a linkek nem nyílnak meg.
        {notes.length > 0 && <> {notes.join(' · ')}.</>}
      </p>
      {error && <p className="notice error">{error}</p>}
      {!data && !error && <p className="notice">Betöltés…</p>}
      {data && (
        <iframe className="original-frame" title="A levél eredeti formázással" sandbox="" referrerPolicy="no-referrer" srcDoc={data.html} />
      )}
    </Modal>
  );
}
