// The menu: which pages are tabs, the side rail on wide screens, and the screen size.
import { store } from './state.svelte';

export type NavItem = { href: string; label: string; short: string; icon: string; desc: string }; // short: for the bottom bar

const MENU_KEY = 'calmanage-menu';
const RAIL_KEY = 'calmanage-rail';

// Short lines for the More page. Modules without a line use their name only.
const DESC: Record<string, string> = {
  '/': 'Events that need a decision',
  '/week': 'All calendars, one week',
  '/hours': 'Hours and pay for the pay period',
  '/busy': 'Who is busy, and when everyone is free',
  '/stats': 'How you decide, and how busy you are',
  '/rules': 'Rules that decide for you'
};
const LONG_LABEL: Record<string, string> = { '/hours': 'Hours & pay', '/busy': 'Who is busy', '/stats': 'Statistics' };

export const nav = $state({
  pinned: ['/', '/week', '/hours'] as string[], // tab order on the phone
  railOpen: false,
  wide: false,   // >= 900 px: side rail, no bottom bar
  split: false   // >= 1180 px: inbox and week on one page
});

/** Every page you can put in the menu: core pages, module pages that are on, and Rules. */
export function allItems(): NavItem[] {
  const mods = (store.me?.modules ?? []).flatMap((m) => m.nav.map((n) => ({
    href: n.path, label: LONG_LABEL[n.path] ?? n.label, short: n.label, icon: n.icon, desc: DESC[n.path] ?? m.name })));
  return [
    { href: '/', label: 'Inbox', short: 'Inbox', icon: 'inbox', desc: DESC['/'] },
    { href: '/week', label: 'Week', short: 'Week', icon: 'week', desc: DESC['/week'] },
    ...mods,
    { href: '/rules', label: 'Rules', short: 'Rules', icon: 'rules', desc: DESC['/rules'] }
  ];
}

/** The tabs in the bottom bar, in your order. The inbox is always first. Pages of modules that are off drop out. */
export function tabs(): NavItem[] {
  const all = allItems();
  const order = ['/', ...nav.pinned.filter((h) => h !== '/')];
  return order.map((h) => all.find((i) => i.href === h)).filter((i): i is NavItem => !!i);
}

/** Pages that are not tabs: the More page lists them. */
export function rest(): NavItem[] {
  const t = new Set(tabs().map((i) => i.href));
  return allItems().filter((i) => !t.has(i.href));
}

function save() {
  try { localStorage.setItem(MENU_KEY, JSON.stringify(nav.pinned)); } catch { /* kept for this visit only */ }
}

export function pin(href: string) {
  if (!nav.pinned.includes(href)) nav.pinned = [...nav.pinned, href];
  save();
}

export function unpin(href: string) {
  if (href === '/') return;
  nav.pinned = nav.pinned.filter((h) => h !== href);
  save();
}

/** Move a tab one place left (-1) or right (+1). The inbox stays first. */
export function move(href: string, by: -1 | 1) {
  const list = ['/', ...nav.pinned.filter((h) => h !== '/' && allItems().some((i) => i.href === h))];
  const i = list.indexOf(href);
  const j = i + by;
  if (i < 1 || j < 1 || j >= list.length) return;
  [list[i], list[j]] = [list[j], list[i]];
  nav.pinned = list;
  save();
}

export function setRail(open: boolean) {
  nav.railOpen = open;
  try { localStorage.setItem(RAIL_KEY, open ? '1' : '0'); } catch { /* kept for this visit only */ }
}

/** Read the saved menu, and follow the screen width. Returns a clean-up function. */
export function initNav() {
  try {
    const saved = JSON.parse(localStorage.getItem(MENU_KEY) ?? 'null');
    if (Array.isArray(saved) && saved.every((h) => typeof h === 'string')) nav.pinned = saved;
    nav.railOpen = localStorage.getItem(RAIL_KEY) === '1';
  } catch { /* storage can be off: use the default menu */ }
  const wide = matchMedia('(min-width: 900px)');
  const split = matchMedia('(min-width: 1180px)');
  const on = () => { nav.wide = wide.matches; nav.split = split.matches; };
  on();
  wide.addEventListener('change', on);
  split.addEventListener('change', on);
  return () => { wide.removeEventListener('change', on); split.removeEventListener('change', on); };
}
