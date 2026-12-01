import { api, type Me, type Source } from './api';
import { setZone } from './format';

export const store = $state({
  me: null as Me | null,
  sources: [] as Source[],
  toast: '' as string,
  toastKind: 'ok' as 'ok' | 'error',
  holidays: {} as Record<string, { name: string; kind: 'public' | 'observed' }>,
  theme: 'system' as Theme,   // the choice in Settings → Appearance
  dark: false,                // what is shown now
  waiting: null as number | null // events that need a decision (badge in the menu)
});

export type Theme = 'system' | 'light' | 'dark';
const THEME_KEY = 'calmanage-theme';
const THEME_COLOR = { light: '#F6F6F3', dark: '#111215' };

function applyTheme() {
  const sys = typeof matchMedia !== 'undefined' && matchMedia('(prefers-color-scheme: dark)').matches;
  store.dark = store.theme === 'dark' || (store.theme === 'system' && sys);
  const root = document.documentElement;
  if (store.theme === 'system') delete root.dataset.theme;
  else root.dataset.theme = store.theme;
  document.querySelector('meta[name="theme-color"]')?.setAttribute('content', store.dark ? THEME_COLOR.dark : THEME_COLOR.light);
}

/** Read the saved theme and follow the system setting while it is "system". */
export function initTheme() {
  try {
    const saved = localStorage.getItem(THEME_KEY) as Theme | null;
    if (saved === 'light' || saved === 'dark' || saved === 'system') store.theme = saved;
  } catch { /* storage can be off: use the system setting */ }
  applyTheme();
  const mq = matchMedia('(prefers-color-scheme: dark)');
  const on = () => applyTheme();
  mq.addEventListener('change', on);
  return () => mq.removeEventListener('change', on);
}

export function setTheme(t: Theme) {
  store.theme = t;
  try { localStorage.setItem(THEME_KEY, t); } catch { /* not kept; works for this visit */ }
  applyTheme();
}

/** The number for the inbox badge. The inbox page also sets it after each load. */
export async function loadWaiting() {
  try { store.waiting = (await api<unknown[]>('/api/inbox')).length; } catch { /* keep the old number */ }
}

let toastTimer: ReturnType<typeof setTimeout> | undefined;
export function toast(message: string, kind: 'ok' | 'error' = 'ok') {
  store.toast = message;
  store.toastKind = kind;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (store.toast = ''), 4000);
}

export async function loadMe() {
  store.me = await api<Me>('/api/me');
  setZone(store.me.timezone);
  void loadHolidays();
  return store.me;
}

/** Public holidays (module "holidays"): only a marker for you, never shared. */
export async function loadHolidays() {
  if (!store.me?.modules?.some((m) => m.key === 'holidays')) { store.holidays = {}; return; }
  const day = (d: Date) => d.toISOString().slice(0, 10);
  const a = new Date(); a.setDate(a.getDate() - 60);
  const b = new Date(); b.setDate(b.getDate() + 430);
  try {
    const list = await api<{ date: string; name: string; kind: 'public' | 'observed' }[]>(
      `/api/m/holidays?start=${day(a)}&end=${day(b)}`);
    store.holidays = Object.fromEntries(list.map((h) => [h.date, { name: h.name, kind: h.kind }]));
  } catch {
    store.holidays = {};
  }
}

export function holiday(day: string) {
  return store.holidays[day];
}

export async function loadSources() {
  store.sources = await api<Source[]>('/api/sources');
  return store.sources;
}

export function sourceOf(key: string): Source | undefined {
  return store.sources.find((s) => s.key === key);
}

export function color(key: string): string {
  return sourceOf(key)?.color ?? '#5C616A';
}

export function sourceName(key: string): string {
  return sourceOf(key)?.name ?? key;
}

/** Text in the source colour, darkened for contrast on white. */
/** A text colour from a calendar colour: darker on the light theme, lighter on the dark one. */
export function inkFor(hex: string): string {
  const m = /^#?([0-9a-f]{6})$/i.exec(hex);
  if (!m) return 'var(--ink-2)';
  const n = parseInt(m[1], 16);
  const ch = [(n >> 16) & 255, (n >> 8) & 255, n & 255];
  const [r, g, b] = store.dark ? ch.map((c) => Math.round(c + (255 - c) * 0.45)) : ch.map((c) => Math.round(c * 0.8));
  return `rgb(${r}, ${g}, ${b})`;
}

export function savedMessage(mode: string | undefined, verb: string) {
  return mode === 'live' ? verb : `${verb} (dry run: nothing sent to calendars)`;
}
