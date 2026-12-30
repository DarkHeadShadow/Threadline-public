// Ten base colours per theme (--b-*). Components never read these; they use the derived tokens in tokens.css.

export const BASE_KEYS = ['bg', 'chrome', 'panel', 'raised', 'input', 'line', 'text', 'muted', 'accent', 'accent2'] as const;
export type BaseKey = (typeof BASE_KEYS)[number];
export interface Theme { name: string; fx?: 'neon' | 'matrix'; c: Record<BaseKey, string> }

export const THEMES: Record<string, Theme> = {
  grafit: { name: 'Grafit', c: { bg: '#141518', chrome: '#191a1e', panel: '#1c1d22', raised: '#24262c', input: '#1f2126', line: '#34363e', text: '#eceef2', muted: '#9a9eab', accent: '#7aa7ff', accent2: '#3f6fe0' } },
  ejkek: { name: 'Éjkék', c: { bg: '#0c1120', chrome: '#0f1528', panel: '#111830', raised: '#18213d', input: '#141c35', line: '#24305a', text: '#e4e9f7', muted: '#93a0c4', accent: '#5cc8ff', accent2: '#6d7cff' } },
  erdo: { name: 'Erdő', c: { bg: '#0f1512', chrome: '#121a16', panel: '#141e19', raised: '#1b2821', input: '#17221c', line: '#2a3b31', text: '#e6efe9', muted: '#97ab9e', accent: '#7fd6a4', accent2: '#3c9e6a' } },
  borostyan: { name: 'Borostyán', c: { bg: '#16120d', chrome: '#1b1610', panel: '#1e1912', raised: '#28211a', input: '#221c15', line: '#3b3126', text: '#f3ebe0', muted: '#b0a18c', accent: '#f2b45a', accent2: '#c9772c' } },
  papir: { name: 'Papír', c: { bg: '#f7f6f2', chrome: '#ecebe5', panel: '#f0efea', raised: '#ffffff', input: '#ffffff', line: '#d5d3ca', text: '#1c1e23', muted: '#5b5f69', accent: '#2457c5', accent2: '#2f62d6' } },
  neon: { name: 'Neon', fx: 'neon', c: { bg: '#0b0a12', chrome: '#0f0d18', panel: '#12101d', raised: '#1b1829', input: '#151322', line: '#2c2742', text: '#f1eefc', muted: '#a49dc4', accent: '#ff4d5e', accent2: '#3d7bff' } },
  matrix: { name: 'Matrix', fx: 'matrix', c: { bg: '#010a04', chrome: '#020e06', panel: '#03120a', raised: '#06200f', input: '#041709', line: '#0d3a1b', text: '#c3ffd2', muted: '#52c477', accent: '#00ff41', accent2: '#00b32d' } },
};

export const DEFAULT_THEME = 'grafit';
const STORAGE_KEY = 'threadline.theme';

/** WCAG relative luminance of a #rrggbb colour; decides light vs dark. */
export function luminance(hex: string): number {
  const n = parseInt(hex.slice(1), 16);
  const [r, g, b] = [(n >> 16) & 255, (n >> 8) & 255, n & 255].map((v) => {
    const s = v / 255;
    return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

export function applyTheme(id: string, root: HTMLElement = document.documentElement): string {
  const theme = THEMES[id] ?? THEMES[DEFAULT_THEME];
  const resolved = THEMES[id] ? id : DEFAULT_THEME;
  for (const key of BASE_KEYS) root.style.setProperty(`--b-${key}`, theme.c[key]);
  root.dataset.theme = resolved;
  root.dataset.kind = luminance(theme.c.bg) > 0.5 ? 'light' : 'dark';
  if (theme.fx) root.dataset.fx = theme.fx;
  else delete root.dataset.fx;
  return resolved;
}

export function loadTheme(): string {
  try {
    const saved = localStorage.getItem(STORAGE_KEY);
    return saved && THEMES[saved] ? saved : DEFAULT_THEME;
  } catch {
    return DEFAULT_THEME;
  }
}

export function saveTheme(id: string): void {
  try {
    localStorage.setItem(STORAGE_KEY, id);
  } catch {
    // Blocked storage (private window): the theme still applies for this session.
  }
}
