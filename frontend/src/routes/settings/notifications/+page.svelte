<script lang="ts">
  import { onMount } from 'svelte';
  import { api } from '$lib/api';
  import { ago } from '$lib/format';
  import SubHead from '$lib/SubHead.svelte';
  import { toast } from '$lib/state.svelte';
  import { info } from '$lib/settingsInfo.svelte';
  import { currentEndpoint, disable, enable, support, type PushInfo } from '$lib/push';

  let pushInfo = $state<PushInfo | null>(null);
  let thisDevice = $state<string | null>(null);
  let pushBusy = $state(false);
  const can = support();

  async function loadPush() {
    pushInfo = await api<PushInfo>('/api/push');
    info.push = pushInfo;
    thisDevice = await currentEndpoint().catch(() => null);
  }
  onMount(loadPush);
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
      info.push = pushInfo;
      toast('Saved');
    } catch (e) {
      toast((e as Error).message, 'error');
    }
  }
</script>

<SubHead title="Notifications" />

<section class="card">
  <div class="between"><h3>This device</h3>{#if subscribedHere}<span class="pill ok">on</span>{/if}</div>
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
        <button class="btn small" onclick={test}>Send a test</button>
        <button class="btn small" disabled={pushBusy} onclick={turnOff}>Turn off on this device</button>
      {:else}
        <button class="btn primary small" disabled={pushBusy} onclick={turnOn}>Turn on for this device</button>
      {/if}
    </div>
  {:else}
    <p class="small muted">Loading…</p>
  {/if}
</section>

{#if pushInfo}
  <section class="card">
    <h3>When</h3>
    <label class="check"><input type="checkbox" bind:checked={pushInfo.prefs.enabled} onchange={savePrefs} /> Send notifications</label>
    <div class="two">
      <label class="field"><span>Quiet from</span><input type="time" bind:value={pushInfo.prefs.quiet_start} onchange={savePrefs} /></label>
      <label class="field"><span>Quiet until</span><input type="time" bind:value={pushInfo.prefs.quiet_end} onchange={savePrefs} /></label>
    </div>
    <p class="tiny">During quiet hours, new items wait. You get one summary when quiet hours end.</p>
    <label class="field"><span>One summary when more than this many arrive at once</span>
      <input type="number" min="1" max="50" bind:value={pushInfo.prefs.summary_over} onchange={savePrefs} /></label>
    <div class="two">
      <label class="field"><span>Daily summary at</span><input type="time" bind:value={pushInfo.prefs.daily_at} onchange={savePrefs} /></label>
      <label class="field"><span>"Later" on a push waits (hours)</span>
        <input type="number" min="1" max="72" bind:value={pushInfo.prefs.later_hours} onchange={savePrefs} /></label>
    </div>
    <p class="tiny">The daily summary tells you what still waits, and any problems. Empty: no daily summary.</p>
  </section>

  {#if pushInfo.devices.length}
    <section class="card">
      <h3>Devices</h3>
      {#each pushInfo.devices as d (d.id)}
        <div class="between dev">
          <div><div class="small">{d.label || 'Device'}{d.endpoint === thisDevice ? ' (this one)' : ''}</div>
            <div class="tiny">added {ago(d.created_at)}{d.last_ok_at ? ` · last push ${ago(d.last_ok_at)}` : ''}{d.failures ? ` · ${d.failures} failures` : ''}</div></div>
          <button class="btn ghost small" onclick={() => forget(d.id)}>Remove</button>
        </div>
      {/each}
    </section>
  {/if}
{/if}

<style>
  h3 { font-size: 16px; }
  p { margin: 0; }
  .card + .card { margin-top: 12px; }
  .tiny { font-size: 12px; color: var(--ink-3); }
  .wrap { flex-wrap: wrap; }
  .two { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
  .field { display: flex; flex-direction: column; gap: 4px; font-size: 13px; color: var(--ink-2); }
  .field input { height: 44px; border: 1px solid var(--line-strong); border-radius: 10px; padding: 0 12px; background: var(--field); color: var(--ink); }
  .check { display: flex; gap: 10px; align-items: center; min-height: 40px; font-size: 14px; }
  .check input { width: 20px; height: 20px; accent-color: var(--accent); }
  .dev { padding: 6px 0; border-top: 1px solid var(--line); }
  .dev:first-of-type { border-top: none; }
</style>
