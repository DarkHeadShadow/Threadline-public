// Pure helpers of the statistics view (Stats.tsx), kept apart so they test without a DOM.

/** Fixed stacking order, checked with the dataviz palette validator: the two purples (Messenger, Viber) sit at the
 *  far ends, so no neighbouring pair is hard to tell apart. Colour follows the channel, never its rank. */
export const PLATFORM_ORDER = ['messenger', 'whatsapp', 'instagram', 'telegram', 'email', 'viber'];

export function orderPlatforms(platforms: string[]): string[] {
  const rank = (p: string) => { const i = PLATFORM_ORDER.indexOf(p); return i < 0 ? PLATFORM_ORDER.length : i; };
  return [...platforms].sort((a, b) => rank(a) - rank(b) || a.localeCompare(b));
}

/** Minutes as the unit a reader thinks in. */
export function formatWait(minutes: number | null): string {
  if (minutes === null) return '—';
  if (minutes < 1) return '< 1 perc';
  if (minutes < 90) return `${Math.round(minutes)} perc`;
  const hours = minutes / 60;
  if (hours < 36) return `${hours.toLocaleString('hu-HU', { maximumFractionDigits: 1 })} óra`;
  return `${(hours / 24).toLocaleString('hu-HU', { maximumFractionDigits: 1 })} nap`;
}

/** Round tick step for an axis reaching `max`, about four gridlines. */
export function niceStep(max: number): number {
  if (max <= 4) return 1;
  const raw = max / 4;
  const power = 10 ** Math.floor(Math.log10(raw));
  return [1, 2, 2.5, 5, 10].map((m) => m * power).find((s) => s >= raw) ?? 10 * power;
}
