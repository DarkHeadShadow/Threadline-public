/** Where the terms of a keyword list occur in a text, by the server's rules (core/keywords.py): case and accents do not
 *  matter, words of a term must follow each other, a trailing * lets the last word have any ending. */

const WORD = /[\p{L}\p{N}_]+/gu;
const NOT_WORD = '[^\\p{L}\\p{N}_]+';
const escape = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

/** Lower-case, accent-free, one output character per input character, so positions map back to the original text. */
export function foldKeepLength(text: string): string {
  let out = '';
  for (const ch of text) {
    const folded = ch.normalize('NFD').replace(/\p{M}/gu, '').toLocaleLowerCase('hu');
    out += folded.length === ch.length ? folded : ch.toLocaleLowerCase('hu').length === ch.length ? ch.toLocaleLowerCase('hu') : ch;
  }
  return out;
}

export function termPattern(term: string): RegExp | null {
  const prefix = term.trim().endsWith('*');
  const words = foldKeepLength(term).match(WORD);
  if (!words?.length) return null;
  const body = words.map(escape).join(NOT_WORD);
  return new RegExp(`(?<![\\p{L}\\p{N}_])${body}${prefix ? '[\\p{L}\\p{N}_]*' : '(?![\\p{L}\\p{N}_])'}`, 'gu');
}

/** [start, end) ranges of every term's matches, merged and sorted. */
export function matchRanges(text: string, terms: string[]): [number, number][] {
  const folded = foldKeepLength(text);
  const ranges: [number, number][] = [];
  for (const term of terms) {
    const pattern = termPattern(term);
    if (!pattern) continue;
    for (const m of folded.matchAll(pattern)) ranges.push([m.index, m.index + m[0].length]);
  }
  ranges.sort((a, b) => a[0] - b[0]);
  const merged: [number, number][] = [];
  for (const r of ranges) {
    const last = merged[merged.length - 1];
    if (last && r[0] <= last[1]) last[1] = Math.max(last[1], r[1]);
    else merged.push([...r]);
  }
  return merged;
}

/** The text cut into plain and matched pieces; a long text is shortened around its first match. */
export function highlight(text: string, terms: string[], around = 160): { text: string; hit: boolean }[] {
  const ranges = matchRanges(text, terms);
  let from = 0;
  let to = text.length;
  if (text.length > around * 2 + 40 && ranges.length) {
    from = Math.max(0, ranges[0][0] - around);
    to = Math.min(text.length, ranges[0][1] + around);
  } else if (text.length > around * 2 + 40) {
    to = around * 2;
  }
  const parts: { text: string; hit: boolean }[] = [];
  if (from > 0) parts.push({ text: '…', hit: false });
  let at = from;
  for (const [s, e] of ranges) {
    if (e <= from || s >= to) continue;
    const start = Math.max(s, from);
    const end = Math.min(e, to);
    if (start > at) parts.push({ text: text.slice(at, start), hit: false });
    parts.push({ text: text.slice(start, end), hit: true });
    at = end;
  }
  if (at < to) parts.push({ text: text.slice(at, to), hit: false });
  if (to < text.length) parts.push({ text: '…', hit: false });
  return parts;
}
