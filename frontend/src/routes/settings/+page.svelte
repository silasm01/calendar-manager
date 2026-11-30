<script lang="ts">
  import { onMount } from 'svelte';
  import { goto } from '$app/navigation';
  import { api, type PlannedWrite } from '$lib/api';
  import { ago } from '$lib/format';
  import { loadSources, store, toast } from '$lib/state.svelte';
  import { currentEndpoint, disable, enable, support, type PushInfo } from '$lib/push';
  import Routes from '$lib/Routes.svelte';

  let pushInfo = $state<PushInfo | null>(null);
  let thisDevice = $state<string | null>(null);
  let pushBusy = $state(false);
  const can = support();

  async function loadPush() {
    pushInfo = await api<PushInfo>('/api/push');
    thisDevice = await currentEndpoint().catch(() => null);
  }
  const subscribedHere = $derived(!!thisDevice && !!pushInfo?.devices.some((d) => d.endpoint === thisDevice));

  async function turnOn() {
    if (!pushInfo) return;
    pushBusy = true;
    try {
      await enable(pushInfo.public_key);
      await loadPush();
      toast('Notifications are on for this device');
    } catch (e) {
      toast((e as Error).message, 'error');
    } finally {
      pushBusy = false;
    }
  }

  async function turnOff() {
    pushBusy = true;
    try {
      await disable();
      await loadPush();
      toast('Notifications are off for this device');
    } finally {
      pushBusy = false;
    }
  }

  async function forget(id: number) {
    await api(`/api/push/devices/${id}`, { method: 'DELETE' });
    await loadPush();
  }

  async function test() {
    try {
      const r = await api<{ sent: number }>('/api/push/test', { method: 'POST' });
      toast(`Test sent to ${r.sent} ${r.sent === 1 ? 'device' : 'devices'}`);
    } catch (e) {
      toast((e as Error).message, 'error');
    }
  }

  async function savePrefs() {
    if (!pushInfo) return;
    try {
      const p = pushInfo.prefs;
      pushInfo.prefs = await api('/api/push/prefs', { method: 'PUT', body: {
        enabled: p.enabled, quiet_start: p.quiet_start || null, quiet_end: p.quiet_end || null,
        summary_over: Number(p.summary_over) || 3 } });
      toast('Saved');
    } catch (e) {
      toast((e as Error).message, 'error');
    }
  }

  let writes = $state<PlannedWrite[]>([]);
  let syncing = $state(false);

  async function loadWrites() {
    writes = await api<PlannedWrite[]>('/api/planned-writes?limit=30');
  }
  onMount(() => { loadSources(); loadWrites(); loadPush(); });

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
    <h3>Routes</h3>
    <p class="small muted">Which calendar sends copies to which.</p>
    <Routes />
  </section>

  <section class="card">
    <div class="between"><h3>Notifications</h3>
      {#if subscribedHere}<span class="pill ok">on for this device</span>{/if}</div>
    {#if can === 'insecure'}
      <p class="small muted">Push needs HTTPS. Open the app through your HTTPS address (for example behind Nginx Proxy Manager).</p>
    {:else if can === 'install-first'}
      <p class="small muted">On iPhone, add the app to the home screen first (Share → Add to Home Screen), then open it from there.</p>
    {:else if can === 'unsupported'}
      <p class="small muted">This browser cannot get push notifications.</p>
    {:else if pushInfo}
      <p class="small muted">You get a push when a new event needs a decision, with Share and Skip buttons. On Android you can install the app from the browser menu (Add to Home screen).</p>
      <div class="row wrap">
        {#if subscribedHere}
          <button class="btn small" disabled={pushBusy} onclick={turnOff}>Turn off on this device</button>
          <button class="btn small" onclick={test}>Send a test</button>
        {:else}
          <button class="btn primary small" disabled={pushBusy} onclick={turnOn}>Turn on for this device</button>
        {/if}
      </div>
      <div class="prefs">
        <label class="check"><input type="checkbox" bind:checked={pushInfo.prefs.enabled} onchange={savePrefs} /> Send notifications</label>
        <div class="two">
          <label class="field"><span>Quiet from</span><input type="time" bind:value={pushInfo.prefs.quiet_start} onchange={savePrefs} /></label>
          <label class="field"><span>Quiet until</span><input type="time" bind:value={pushInfo.prefs.quiet_end} onchange={savePrefs} /></label>
        </div>
        <label class="field"><span>One summary when more than this many arrive at once</span>
          <input type="number" min="1" max="50" bind:value={pushInfo.prefs.summary_over} onchange={savePrefs} /></label>
        <p class="tiny">During quiet hours, new items wait. You get one summary when quiet hours end.</p>
      </div>
      {#if pushInfo.devices.length}
        <div class="tiny">Devices</div>
        {#each pushInfo.devices as d (d.id)}
          <div class="between dev">
            <div><div class="small">{d.label || 'Device'}{d.endpoint === thisDevice ? ' (this one)' : ''}</div>
              <div class="tiny">added {ago(d.created_at)}{d.last_ok_at ? ` · last push ${ago(d.last_ok_at)}` : ''}{d.failures ? ` · ${d.failures} failures` : ''}</div></div>
            <button class="btn ghost small" onclick={() => forget(d.id)}>Remove</button>
          </div>
        {/each}
      {/if}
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
  .wrap { flex-wrap: wrap; }
  .pill.ok { background: #e3f4ea; color: #12643f; }
  .prefs { display: flex; flex-direction: column; gap: 8px; border-top: 1px solid var(--line); padding-top: 10px; }
  .two { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
  .field { display: flex; flex-direction: column; gap: 4px; font-size: 13px; color: var(--ink-2); }
  .field input { height: 44px; border: 1px solid var(--line-strong); border-radius: 10px; padding: 0 12px; background: #fff; color: var(--ink); }
  .check { display: flex; gap: 10px; align-items: center; min-height: 40px; font-size: 14px; }
  .check input { width: 20px; height: 20px; accent-color: var(--accent); }
  .dev { padding: 4px 0; border-top: 1px solid var(--line); }
</style>
