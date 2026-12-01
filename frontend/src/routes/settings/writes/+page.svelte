<script lang="ts">
  import { onMount } from 'svelte';
  import { api, type PlannedWrite } from '$lib/api';
  import { ago } from '$lib/format';
  import SubHead from '$lib/SubHead.svelte';
  import { store } from '$lib/state.svelte';

  let writes = $state<PlannedWrite[]>([]);
  onMount(async () => (writes = await api<PlannedWrite[]>('/api/planned-writes?limit=30')));
  const shown = $derived(writes.filter((w) => w.status !== 'superseded'));
</script>

<SubHead title="Write safety" />
<section class="card">
  <div class="between"><h3>Write mode</h3><span class="pill" class:ok={store.me?.write_mode === 'live'} class:dry={store.me?.write_mode !== 'live'}>{store.me?.write_mode}</span></div>
  {#if store.me?.write_mode !== 'live'}
    <p class="small muted">Dry run. The app saves your decisions and plans the writes below, but it sends nothing to any calendar.
      To go live, set <code>CALMANAGE_WRITE_MODE=live</code>, turn on "Allow writes" on the target, then run <code>calmanage replan</code>.</p>
  {:else}
    <p class="small muted">Live. Targets with "Allow writes" on get real changes. Turn "Allow writes" off on a target in
      <a href="/settings/calendars">Calendars</a> to stop writes to it.</p>
  {/if}
</section>

<section class="card">
  <h3>Planned writes</h3>
  <p class="small muted">The last changes for the target calendars. In dry run they stay "planned". Failed writes are tried again for 24 hours.</p>
  {#each shown as w (w.id)}
    <div class="pw">
      <span class="pill" class:dry={w.mode === 'dry-run'} class:bad={w.status === 'failed'}>{w.op}</span>
      <div class="grow"><div class="small">{w.summary}</div><div class="tiny">{w.target_key} · {w.status} · {ago(w.created_at)}</div></div>
    </div>
  {:else}
    <div class="small muted">None yet.</div>
  {/each}
</section>

<style>
  h3 { font-size: 16px; }
  p { margin: 0; }
  code { font-size: 12px; background: var(--subtle); padding: 1px 4px; border-radius: 4px; }
  .card + .card { margin-top: 12px; }
  .pw { display: flex; gap: 10px; align-items: flex-start; padding: 6px 0; border-top: 1px solid var(--line); }
  .tiny { font-size: 11px; color: var(--ink-3); }
</style>
