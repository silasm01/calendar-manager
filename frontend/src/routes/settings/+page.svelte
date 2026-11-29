<script lang="ts">
  import { onMount } from 'svelte';
  import { goto } from '$app/navigation';
  import { api, type PlannedWrite } from '$lib/api';
  import { ago } from '$lib/format';
  import { loadSources, store, toast } from '$lib/state.svelte';

  let writes = $state<PlannedWrite[]>([]);
  let syncing = $state(false);

  async function loadWrites() {
    writes = await api<PlannedWrite[]>('/api/planned-writes?limit=30');
  }
  onMount(() => { loadSources(); loadWrites(); });

  async function syncNow() {
    syncing = true;
    try {
      await api('/api/sync', { method: 'POST' });
      await Promise.all([loadSources(), loadWrites()]);
      toast('Synced');
    } catch (e) {
      toast((e as Error).message, 'error');
    } finally {
      syncing = false;
    }
  }

  async function logout() {
    await api('/api/logout', { method: 'POST' });
    await goto('/login');
  }

  const shown = $derived(writes.filter((w) => w.status !== 'superseded'));
</script>

<svelte:head><title>Settings · CalManage</title></svelte:head>

<div class="page">
  <h1>Settings</h1>

  <section class="card">
    <div class="between"><h3>Write mode</h3><span class="pill" class:dry={store.me?.write_mode !== 'live'}>{store.me?.write_mode}</span></div>
    {#if store.me?.write_mode !== 'live'}
      <p class="small muted">Dry run. The app saves your decisions and plans the writes below, but it sends nothing to any calendar.
        To go live later, set <code>CALMANAGE_WRITE_MODE=live</code> and <code>allow_writes: true</code> on the target, then run <code>calmanage replan</code>.</p>
    {:else}
      <p class="small muted">Live. Targets with <code>allow_writes: true</code> get real changes.</p>
    {/if}
  </section>

  <section class="card">
    <div class="between"><h3>Calendars</h3><button class="btn small" onclick={syncNow} disabled={syncing}>{syncing ? 'Syncing…' : 'Sync now'}</button></div>
    {#each store.sources as s (s.key)}
      <div class="src-row">
        <div class="row"><span class="dot" style="background: {s.color}"></span><strong>{s.name}</strong>
          {#if s.protect}<span class="pill">protected</span>{/if}{#if !s.enabled}<span class="pill">off</span>{/if}</div>
        {#if !s.last_sync}
          <div class="small muted">Not synced yet</div>
        {:else if s.last_sync.ok}
          <div class="small muted">OK · {ago(s.last_sync.finished_at)} · {s.last_sync.seen} events</div>
        {:else}
          <div class="small err">Failed {ago(s.last_sync.finished_at)}: {s.last_sync.error}</div>
        {/if}
      </div>
    {/each}
  </section>

  <section class="card">
    <h3>Planned writes</h3>
    <p class="small muted">The last changes for the target calendars. In dry run they stay "planned".</p>
    {#each shown as w (w.id)}
      <div class="pw">
        <span class="pill" class:dry={w.mode === 'dry-run'}>{w.op}</span>
        <div class="grow"><div class="small">{w.summary}</div><div class="tiny">{w.target_key} · {w.status} · {ago(w.created_at)}</div></div>
      </div>
    {:else}
      <div class="small muted">None yet.</div>
    {/each}
  </section>

  <section class="card">
    <div class="between"><span class="small muted">Version {store.me?.version} · {store.me?.timezone}</span>
      {#if store.me?.auth !== 'disabled'}<button class="btn small" onclick={logout}>Log out</button>{/if}</div>
  </section>
</div>

<style>
  .page { max-width: 640px; margin: 0 auto; padding-top: 24px; display: flex; flex-direction: column; gap: 12px; }
  h3 { font-size: 16px; }
  p { margin: 0; }
  code { font-size: 12px; background: var(--subtle); padding: 1px 4px; border-radius: 4px; }
  .src-row { display: flex; flex-direction: column; gap: 2px; padding: 6px 0; border-top: 1px solid var(--line); }
  .err { color: var(--bad); }
  .pw { display: flex; gap: 10px; align-items: flex-start; padding: 6px 0; border-top: 1px solid var(--line); }
  .tiny { font-size: 11px; color: var(--ink-3); }
</style>
