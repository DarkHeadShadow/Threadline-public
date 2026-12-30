/** A chart's settings as the server keeps them (core/figures.py canonical: sorted keys, no spaces, empty values left out,
 * lists sorted): the same figure picked twice is one report item. */
export function figureRef(params: Record<string, unknown>): string {
  const clean = Object.fromEntries(Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== '' && v !== false
    && !(Array.isArray(v) && v.length === 0)).sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0))
    .map(([k, v]) => [k, Array.isArray(v) ? [...v].sort((x, y) => (x < y ? -1 : x > y ? 1 : 0)) : v]));
  return JSON.stringify(clean);
}
