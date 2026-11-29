import { goto } from '$app/navigation';

export type State = 'new' | 'shared' | 'skipped' | 'changed' | 'removed';
export type Privacy = 'busy' | 'title' | 'full';

export interface EventItem {
  key: string;
  source: string;
  uid: string;
  recurrence_id: string;
  is_recurring: boolean;
  start: string;
  end: string;
  all_day: boolean;
  start_date: string | null;
  end_date: string | null;
  title: string;
  description: string;
  location: string;
  busy: boolean;
  removed: boolean;
  state: State;
  privacy: Privacy | null;
  buffer_before: number | null;
  buffer_after: number | null;
  decided_by: string | null;
  conflict: string | null;
}

export interface TargetInfo {
  target: string;
  name: string;
  live: boolean;
  privacy: Privacy;
  buffer_before: number;
  buffer_after: number;
  has_copy: boolean;
  overlaps: string[];
}

export interface EventDetail extends EventItem {
  targets: TargetInfo[];
  series_count: number;
}

export interface SyncRun {
  id: number;
  source_key: string;
  started_at: string;
  finished_at: string | null;
  ok: boolean;
  error: string;
  seen: number;
  new: number;
  changed: number;
  removed: number;
}

export interface Source {
  key: string;
  name: string;
  kind: string;
  color: string;
  enabled: boolean;
  protect: boolean;
  last_sync: SyncRun | null;
}

export interface Me {
  logged_in: boolean;
  password_set: boolean;
  auth: string;
  write_mode: 'dry-run' | 'live';
  timezone: string;
  version: string;
}

export interface PlannedWrite {
  id: number;
  created_at: string;
  target_key: string;
  event_key: string;
  op: 'put' | 'delete';
  summary: string;
  mode: string;
  status: string;
  error: string;
}

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export async function api<T>(path: string, opts: { method?: string; body?: unknown } = {}): Promise<T> {
  const headers: Record<string, string> = { 'X-CalManage': '1' };
  if (opts.body !== undefined) headers['Content-Type'] = 'application/json';
  const res = await fetch(path, {
    method: opts.method ?? 'GET',
    credentials: 'same-origin',
    headers,
    body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined
  });
  if (res.status === 401 && !path.startsWith('/api/login')) {
    await goto('/login');
    throw new ApiError(401, 'Log in first');
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const detail = typeof data.detail === 'string' ? data.detail : 'The request failed';
    throw new ApiError(res.status, detail);
  }
  return data as T;
}

export const ek = (key: string) => encodeURIComponent(key);
