// A short status for each part of Settings: the hub and the side list show it.
import { api, type ModuleInfo, type TargetSetup } from './api';
import type { PushInfo } from './push';

export type Problem = { key: string; kind: string; title: string; detail: string; link: string };
type Backups = { available: boolean; error: string; files: { name: string; size: number; created: string }[] };

export const info = $state({
  problems: null as Problem[] | null,
  backups: null as Backups | null,
  push: null as PushInfo | null,
  modules: null as ModuleInfo[] | null,
  targets: null as TargetSetup[] | null
});

/** Load everything again. A part that fails keeps its old value. */
export async function loadInfo() {
  const get = <T>(url: string, set: (v: T) => void) => api<T>(url).then(set).catch(() => {});
  await Promise.all([
    get<Problem[]>('/api/problems', (v) => (info.problems = v)),
    get<Backups>('/api/backups', (v) => (info.backups = v)),
    get<PushInfo>('/api/push', (v) => (info.push = v)),
    get<ModuleInfo[]>('/api/modules', (v) => (info.modules = v)),
    get<TargetSetup[]>('/api/config/targets', (v) => (info.targets = v))
  ]);
}
