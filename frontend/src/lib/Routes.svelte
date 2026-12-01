<script lang="ts">
  import { onMount } from 'svelte';
  import { api } from './api';
  import { savedMessage, toast } from './state.svelte';

  type Route = { source_key: string; target_key: string; enabled: boolean; mode: 'ask' | 'always';
    default_privacy: 'busy' | 'title' | 'full'; buffer_before: number; buffer_after: number };
  type State = { sources: { key: string; name: string; color: string }[];
    targets: { key: string; name: string; kind: string; live: boolean }[]; routes: Route[] };

  let st = $state<State | null>(null);
  let busy = $state(false);

  onMount(async () => (st = await api<State>('/api/routes')));

  function route(s: string, t: string): Route {
    return st!.routes.find((r) => r.source_key === s && r.target_key === t)
      ?? { source_key: s, target_key: t, enabled: false, mode: 'ask', default_privacy: 'busy', buffer_before: 0, buffer_after: 0 };
  }
  const modeOf = (r: Route) => (r.enabled ? r.mode : 'off');

  async function save(r: Route, change: Partial<Route> & { modeSel?: string }) {
    const next = { ...r, ...change };
    if (change.modeSel !== undefined) {
      next.enabled = change.modeSel !== 'off';
      if (change.modeSel !== 'off') next.mode = change.modeSel as 'ask' | 'always';
    }
    busy = true;
    try {
      const res = await api<State & { planned: number; write_mode: string }>('/api/routes', { method: 'PUT', body: {
        source: next.source_key, target: next.target_key, enabled: next.enabled, mode: next.mode,
        default_privacy: next.default_privacy, buffer_before: Number(next.buffer_before) || 0,
        buffer_after: Number(next.buffer_after) || 0 } });
      st = res;
      toast(res.planned ? savedMessage(res.write_mode, `Saved, ${res.planned} copies updated`) : 'Saved');
    } catch (e) {
      toast((e as Error).message, 'error');
    } finally {
      busy = false;
    }
  }
</script>

{#if st}
  {#each st.sources as s (s.key)}
    <div class="rsrc">
      <div class="row"><span class="dot" style="background:{s.color}"></span><strong>{s.name}</strong></div>
      {#each st.targets as t (t.key)}
        {@const r = route(s.key, t.key)}
        <div class="rroute" class:off={!r.enabled}>
          <div class="between">
            <span class="small">→ {t.name}</span>
            <select aria-label="{s.name} to {t.name}" value={modeOf(r)} disabled={busy}
              onchange={(e) => save(r, { modeSel: (e.currentTarget as HTMLSelectElement).value })}>
              <option value="off">Off</option>
              <option value="ask">Ask me</option>
              <option value="always">Always</option>
            </select>
          </div>
          {#if r.enabled}
            <div class="opts">
              <label>Shows as
                <select value={r.default_privacy} disabled={busy}
                  onchange={(e) => save(r, { default_privacy: (e.currentTarget as HTMLSelectElement).value as Route['default_privacy'] })}>
                  <option value="busy">Busy</option><option value="title">Title</option><option value="full">Full details</option>
                </select></label>
              <label>Before <input type="number" min="0" max="720" value={r.buffer_before} disabled={busy}
                onchange={(e) => save(r, { buffer_before: Number((e.currentTarget as HTMLInputElement).value) })} /> min</label>
              <label>After <input type="number" min="0" max="720" value={r.buffer_after} disabled={busy}
                onchange={(e) => save(r, { buffer_after: Number((e.currentTarget as HTMLInputElement).value) })} /> min</label>
            </div>
          {/if}
        </div>
      {/each}
    </div>
  {/each}
  <p class="tiny">Ask me: you decide each event. Always: every event goes, with no decision (for example work shifts).
    A change updates the copies of future events at once.</p>
{:else}
  <p class="small muted">Loading…</p>
{/if}

<style>
  .rsrc { display: flex; flex-direction: column; gap: 4px; padding: 8px 0; border-top: 1px solid var(--line); }
  .rroute { padding: 4px 0 4px 16px; display: flex; flex-direction: column; gap: 6px; }
  .rroute.off .small { color: var(--ink-3); }
  select { height: 36px; border: 1px solid var(--line-strong); border-radius: 8px; background: var(--field); padding: 0 8px; font-size: 13px; }
  .opts { display: flex; flex-wrap: wrap; gap: 8px 14px; font-size: 12px; color: var(--ink-2); }
  .opts label { display: flex; align-items: center; gap: 6px; }
  .opts input { width: 64px; height: 36px; border: 1px solid var(--line-strong); border-radius: 8px; padding: 0 8px; }
  .tiny { font-size: 11px; color: var(--ink-3); margin: 6px 0 0; }
</style>
