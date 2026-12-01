<script lang="ts">
  import { onMount } from 'svelte';
  import { goto } from '$app/navigation';
  import { api, type PlannedWrite } from '$lib/api';
  import { ago } from '$lib/format';
  import { loadSources, store, toast } from '$lib/state.svelte';
  import { currentEndpoint, disable, enable, support, type PushInfo } from '$lib/push';
  import Routes from '$lib/Routes.svelte';
  import Calendars from '$lib/Calendars.svelte';
  import Modules from '$lib/Modules.svelte';
  import Backups from '$lib/Backups.svelte';
  import { setTheme, type Theme } from '$lib/state.svelte';
  const THEMES: { v: Theme; label: string }[] = [{ v: 'system', label: 'System' }, { v: 'light', label: 'Light' }, { v: 'dark', label: 'Dark' }];

  let routesVersion = $state(0);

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
        summary_over: Number(p.summary_over) || 3, daily_at: p.daily_at || null,
        later_hours: Number(p.later_hours) || 3 } });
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
        To go live later, set <code>CALMANAGE_WRITE_MODE=live</code>, turn on "Allow writes" on the target, then run <code>calmanage replan</code>.</p>
    {:else}
      <p class="small muted">Live. Targets with "Allow writes" on get real changes.</p>
    {/if}
  </section>

  <section class="card">
    <h3>Routes</h3>
    <p class="small muted">Which calendar sends copies to which.</p>
    {#key routesVersion}<Routes />{/key}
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
        <div class="two">
          <label class="field"><span>Daily summary at</span><input type="time" bind:value={pushInfo.prefs.daily_at} onchange={savePrefs} /></label>
          <label class="field"><span>"Later" on a push waits (hours)</span>
            <input type="number" min="1" max="72" bind:value={pushInfo.prefs.later_hours} onchange={savePrefs} /></label>
        </div>
        <p class="tiny">The daily summary tells you what still waits, and any problems. Empty: no daily summary.</p>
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
    <h3>Appearance</h3>
    <div class="segmented" role="radiogroup" aria-label="Theme">
      {#each THEMES as t}<button role="radio" aria-checked={store.theme === t.v} onclick={() => setTheme(t.v)}>{t.label}</button>{/each}
    </div>
    <p class="tiny">"System" follows the setting of your phone or computer. This is kept on this device only.</p>
  </section>

  <section class="card">
    <div class="between"><h3>Calendars</h3><button class="btn small" onclick={syncNow} disabled={syncing}>{syncing ? 'Syncing…' : 'Sync now'}</button></div>
    <p class="small muted">Sources are the calendars the app reads. Targets are the calendars it writes copies to.</p>
    <Calendars onchange={() => routesVersion++} />
  </section>

  <section class="card">
    <h3>Modules</h3>
    <p class="small muted">Extra features. Turn on only the ones you use.</p>
    <Modules onchange={() => routesVersion++} />
  </section>

  <section class="card">
    <h3>Backups</h3>
    <Backups />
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
  .pw { display: flex; gap: 10px; align-items: flex-start; padding: 6px 0; border-top: 1px solid var(--line); }
  .tiny { font-size: 11px; color: var(--ink-3); }
  .wrap { flex-wrap: wrap; }
  .prefs { display: flex; flex-direction: column; gap: 8px; border-top: 1px solid var(--line); padding-top: 10px; }
  .two { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
  .field { display: flex; flex-direction: column; gap: 4px; font-size: 13px; color: var(--ink-2); }
  .field input { height: 44px; border: 1px solid var(--line-strong); border-radius: 10px; padding: 0 12px; background: var(--field); color: var(--ink); }
  .check { display: flex; gap: 10px; align-items: center; min-height: 40px; font-size: 14px; }
  .check input { width: 20px; height: 20px; accent-color: var(--accent); }
  .dev { padding: 4px 0; border-top: 1px solid var(--line); }
</style>
