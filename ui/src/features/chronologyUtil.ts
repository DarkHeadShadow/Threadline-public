export type Precision = 'time' | 'day' | 'month' | 'approx';
export const PRECISION_LABEL: Record<Precision, string> = { time: 'időponttal', day: 'napra pontosan', month: 'hónapra pontosan', approx: 'körülbelül' };
const MONTHS = ['január', 'február', 'március', 'április', 'május', 'június', 'július', 'augusztus', 'szeptember', 'október', 'november', 'december'];

function parts(ts: number): Record<string, string> {
  const out: Record<string, string> = {};
  for (const p of new Intl.DateTimeFormat('en-GB', { timeZone: 'Europe/Budapest', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }).formatToParts(ts)) out[p.type] = p.value;
  return out;
}

/** The event's time as precisely as it is known (the same text the report uses). */
export function whenText(ts: number, precision: Precision, end?: number | null): string {
  const one = (value: number) => {
    const p = parts(value);
    if (precision === 'month') return `${p.year}. ${MONTHS[Number(p.month) - 1]}`;
    if (precision === 'day' || precision === 'approx') return `${p.year}.${p.month}.${p.day}.`;
    return `${p.year}.${p.month}.${p.day}. ${p.hour}:${p.minute}`;
  };
  const text = one(ts) + (end != null && end !== ts ? ` – ${one(end)}` : '');
  return precision === 'approx' ? `kb. ${text}` : text;
}

/** For <input type="datetime-local">: the Budapest wall-clock time of a UTC ms value, and back. */
export function toLocalInput(ts: number): string {
  const p = parts(ts);
  return `${p.year}-${p.month}-${p.day}T${p.hour}:${p.minute}`;
}
export function fromLocalInput(value: string): number | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})$/.exec(value);
  if (!m) return null;
  const [y, mo, d, h, mi] = m.slice(1).map(Number);
  // the UTC instant whose Budapest wall clock is y-mo-d h:mi (offset found by asking what that guess shows as)
  let guess = Date.UTC(y, mo - 1, d, h, mi);
  for (let i = 0; i < 2; i++) {
    const p = parts(guess);
    const shown = Date.UTC(Number(p.year), Number(p.month) - 1, Number(p.day), Number(p.hour), Number(p.minute));
    guess -= shown - Date.UTC(y, mo - 1, d, h, mi);
  }
  return guess;
}
