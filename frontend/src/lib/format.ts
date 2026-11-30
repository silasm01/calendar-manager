import type { EventItem } from './api';

let zone = 'Europe/Copenhagen';
export function setZone(tz: string) {
  zone = tz;
}

const parts = (d: Date, o: Intl.DateTimeFormatOptions) => new Intl.DateTimeFormat('en-GB', { timeZone: zone, ...o }).format(d);

export const time = (iso: string) => parts(new Date(iso), { hour: '2-digit', minute: '2-digit', hour12: false });

/** YYYY-MM-DD of the event's start in the app's time zone. */
export function dayKey(ev: EventItem): string {
  if (ev.all_day && ev.start_date) return ev.start_date;
  return isoDay(new Date(ev.start));
}

export function isoDay(d: Date): string {
  const p = new Intl.DateTimeFormat('en-CA', { timeZone: zone, year: 'numeric', month: '2-digit', day: '2-digit' }).format(d);
  return p; // en-CA formats as YYYY-MM-DD
}

export function dayLabel(day: string, today = isoDay(new Date())): string {
  const d = new Date(day + 'T12:00:00Z');
  const tomorrow = isoDay(new Date(Date.now() + 86400000));
  const name = new Intl.DateTimeFormat('en-GB', { timeZone: 'UTC', weekday: 'short', day: 'numeric', month: 'short' }).format(d);
  if (day === today) return `Today · ${name}`;
  if (day === tomorrow) return `Tomorrow · ${name}`;
  return name;
}

export function when(ev: EventItem): string {
  if (ev.all_day && ev.start_date) {
    const d = new Date(ev.start_date + 'T12:00:00Z');
    const label = new Intl.DateTimeFormat('en-GB', { timeZone: 'UTC', weekday: 'short', day: 'numeric', month: 'short' }).format(d);
    return `${label} · all day`;
  }
  const s = new Date(ev.start);
  const day = parts(s, { weekday: 'short', day: 'numeric', month: 'short' });
  return `${day} · ${time(ev.start)}–${time(ev.end)}`;
}

export function longWhen(ev: EventItem): string {
  if (ev.all_day && ev.start_date) {
    const d = new Date(ev.start_date + 'T12:00:00Z');
    return new Intl.DateTimeFormat('en-GB', { timeZone: 'UTC', weekday: 'long', day: 'numeric', month: 'long' }).format(d) + ' · all day';
  }
  const day = parts(new Date(ev.start), { weekday: 'long', day: 'numeric', month: 'long' });
  return `${day} · ${time(ev.start)}–${time(ev.end)}`;
}

/** Minutes after local midnight for a time in the app's zone. */
export function minutesOfDay(iso: string): number {
  const [h, m] = time(iso).split(':').map(Number);
  return h * 60 + m;
}

export function clock(minutes: number): string {
  const m = ((minutes % 1440) + 1440) % 1440;
  return `${String(Math.floor(m / 60)).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}`;
}

export function ago(iso: string | null): string {
  if (!iso) return 'never';
  const t = new Date(iso.endsWith('Z') || iso.includes('+') ? iso : iso + 'Z').getTime();
  const s = Math.max(0, Math.round((Date.now() - t) / 1000));
  if (s < 60) return 'just now';
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return `${Math.round(s / 86400)} days ago`;
}

/** A time in the future, for example "in 3 h". */
export function inTime(iso: string | null | undefined): string {
  if (!iso) return '';
  const s = Math.max(0, Math.round((new Date(iso).getTime() - Date.now()) / 1000));
  if (s < 3600) return `in ${Math.max(1, Math.round(s / 60))} min`;
  if (s < 86400) return `in ${Math.round(s / 3600)} h`;
  return `in ${Math.round(s / 86400)} days`;
}
