/** Message links inside a note's text: [[üzenet:<id>]]. */
// The link syntax; the server reads the same (core/notes.py LINK).
export const LINK = /\[\[(?:üzenet|uzenet|msg):(\d+)\]\]/gi;
export const linkToken = (messageId: number) => `[[üzenet:${messageId}]]`;
export function linkIds(body: string): number[] {
  return [...new Set([...body.matchAll(LINK)].map((m) => Number(m[1])))];
}
export function splitLinks(body: string): (string | number)[] {
  const parts: (string | number)[] = [];
  let last = 0;
  for (const m of body.matchAll(LINK)) {
    if (m.index > last) parts.push(body.slice(last, m.index));
    parts.push(Number(m[1]));
    last = m.index + m[0].length;
  }
  if (last < body.length) parts.push(body.slice(last));
  return parts;
}


/** #címke words: letters, digits, _ and -; a # inside a word (C#, URL anchors) is not a tag. */
const TAG = /(^|[^\p{L}\p{N}_#/&])#([\p{L}\p{N}_][\p{L}\p{N}_-]{0,39})/gu;
/** Web addresses; trailing punctuation that usually ends the sentence is not part of the address. */
const URL = /https?:\/\/[^\s<>"'`]+/gi;
const URL_TAIL = /[.,;:!?)\]}'"»”]+$/;

export type NotePart =
  | { kind: 'text'; text: string }
  | { kind: 'message'; id: number }
  | { kind: 'tag'; tag: string; text: string }
  | { kind: 'url'; url: string };

/** Compare text without case and accents ("Fenyegetés" = "fenyegetes"). */
export const fold = (text: string) => text.normalize('NFD').replace(/\p{M}/gu, '').toLocaleLowerCase('hu');

export function tagsOf(body: string): string[] {
  const plain = body.replace(LINK, ' ').replace(URL, ' ');
  return [...new Set([...plain.matchAll(TAG)].map((m) => fold(m[2])))];
}

function splitText(text: string): NotePart[] {
  const parts: NotePart[] = [];
  const push = (t: string) => { if (t) { const last = parts[parts.length - 1]; if (last?.kind === 'text') last.text += t; else parts.push({ kind: 'text', text: t }); } };
  let last = 0;
  for (const m of text.matchAll(URL)) {
    const url = m[0].replace(URL_TAIL, '');
    if (url.length < 10) continue;
    pushTags(text.slice(last, m.index), push, parts);
    parts.push({ kind: 'url', url });
    last = m.index + url.length;
  }
  pushTags(text.slice(last), push, parts);
  return parts;
}

function pushTags(text: string, push: (t: string) => void, parts: NotePart[]) {
  let last = 0;
  for (const m of text.matchAll(TAG)) {
    const at = m.index + m[1].length;
    push(text.slice(last, at));
    parts.push({ kind: 'tag', tag: fold(m[2]), text: `#${m[2]}` });
    last = at + m[2].length + 1;
  }
  push(text.slice(last));
}

/** A note's text cut into plain text, message links, #tags and web addresses, in order. */
export function noteParts(body: string): NotePart[] {
  return splitLinks(body).flatMap((p): NotePart[] => (typeof p === 'number' ? [{ kind: 'message', id: p }] : splitText(p)));
}
