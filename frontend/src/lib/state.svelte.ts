import { api, type Me, type Source } from './api';
import { setZone } from './format';

export const store = $state({
  me: null as Me | null,
  sources: [] as Source[],
  toast: '' as string,
  toastKind: 'ok' as 'ok' | 'error'
});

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
  return store.me;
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
export function inkFor(hex: string): string {
  const m = /^#?([0-9a-f]{6})$/i.exec(hex);
  if (!m) return '#4A4F57';
  const n = parseInt(m[1], 16);
  const f = 0.8;
  const r = Math.round(((n >> 16) & 255) * f), g = Math.round(((n >> 8) & 255) * f), b = Math.round((n & 255) * f);
  return `rgb(${r}, ${g}, ${b})`;
}

export function savedMessage(mode: string | undefined, verb: string) {
  return mode === 'live' ? verb : `${verb} (dry run: nothing sent to calendars)`;
}
