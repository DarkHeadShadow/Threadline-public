// Timestamps are stored in UTC; the UI shows Europe/Budapest (with summer time) and can show the UTC value too.

const budapest = new Intl.DateTimeFormat('hu-HU', { timeZone: 'Europe/Budapest', dateStyle: 'medium', timeStyle: 'medium' });
const budapestDay = new Intl.DateTimeFormat('hu-HU', { timeZone: 'Europe/Budapest', dateStyle: 'full' });

export const formatTs = (ts: number): string => budapest.format(ts);
export const formatDay = (ts: number): string => budapestDay.format(ts);
export const dayKey = (ts: number): string => new Intl.DateTimeFormat('sv-SE', { timeZone: 'Europe/Budapest' }).format(ts);
export const formatUtc = (ts: number): string => new Date(ts).toISOString();
export const formatTime = (ts: number): string => new Intl.DateTimeFormat('hu-HU', { timeZone: 'Europe/Budapest', timeStyle: 'short' }).format(ts);

export function formatRange(first: number | null, last: number | null): string {
  if (first === null || last === null) return '';
  const month = new Intl.DateTimeFormat('hu-HU', { timeZone: 'Europe/Budapest', year: 'numeric', month: 'short' });
  return `${month.format(first)} – ${month.format(last)}`;
}

export function formatBytes(size: number | null): string {
  if (size === null) return '';
  if (size < 1024) return `${size} B`;
  const units = ['KB', 'MB', 'GB'];
  let value = size / 1024;
  let i = 0;
  while (value >= 1024 && i < units.length - 1) { value /= 1024; i += 1; }
  return `${value.toFixed(value < 10 ? 1 : 0)} ${units[i]}`;
}

export const DIRECTION_LABEL: Record<string, string> = { in: 'Kapott', out: 'Küldött', system: 'Rendszer' };
export const KIND_LABEL: Record<string, string> = {
  text: 'Szöveg', call: 'Hívás', system: 'Rendszerüzenet', email: 'E-mail',
  image: 'Kép', video: 'Videó', audio: 'Hang', document: 'Dokumentum', sticker: 'Matrica',
};

export const PLATFORM_LABEL: Record<string, string> = {
  whatsapp: 'WhatsApp', viber: 'Viber', telegram: 'Telegram', messenger: 'Messenger', instagram: 'Instagram', signal: 'Signal', email: 'E-mail',
};
// Short glyph next to the colour so the platform is never conveyed by colour alone.
export const PLATFORM_GLYPH: Record<string, string> = {
  whatsapp: 'WA', viber: 'VB', telegram: 'TG', messenger: 'MS', instagram: 'IG', signal: 'SG', email: '@',
};

/** Midnight at the start of a calendar day (YYYY-MM-DD) in Europe/Budapest, as UTC ms: the report's period bounds. */
export function budapestDayStart(day: string): number {
  const [y, m, d] = day.split('-').map(Number);
  const guess = Date.UTC(y, m - 1, d);
  const parts = Object.fromEntries(new Intl.DateTimeFormat('en-US', {
    timeZone: 'Europe/Budapest', hourCycle: 'h23', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit',
  }).formatToParts(guess).map((p) => [p.type, p.value]));
  const asLocal = Date.UTC(+parts.year, +parts.month - 1, +parts.day, +parts.hour, +parts.minute, +parts.second);
  return guess - (asLocal - guess);   // the offset at that instant; midnight is never inside a DST jump in Budapest
}
