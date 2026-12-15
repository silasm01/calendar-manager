<script lang="ts">
  import { onMount } from 'svelte';
  import { api, type ModuleInfo } from './api';
  import { loadMe, toast } from './state.svelte';
  import PluginForm from './PluginForm.svelte';
  import SameSystemPanel from './SameSystemPanel.svelte';
  import HassPanel from './HassPanel.svelte';
  import OverblikPanel from './OverblikPanel.svelte';
  import FeedsPanel from './FeedsPanel.svelte';

  let { onchange }: { onchange?: () => void } = $props();
  let mods = $state<ModuleInfo[]>([]);
  let busy = $state('');

  onMount(async () => (mods = await api<ModuleInfo[]>('/api/modules')));

  async function put(m: ModuleInfo, body: { enabled?: boolean; settings?: Record<string, unknown> }) {
    busy = m.key;
    try {
      const got = await api<ModuleInfo>(`/api/modules/${m.key}`, { method: 'PUT', body });
      mods = mods.map((x) => (x.key === m.key ? got : x));
      if (body.enabled !== undefined) {
        await loadMe();
        onchange?.();
        toast(`${m.name} is ${got.enabled ? 'on' : 'off'}`);
      } else {
        toast('Saved');
      }
    } catch (e) {
      toast((e as Error).message, 'error');
    } finally {
      busy = '';
    }
  }
</script>

{#each mods as m (m.key)}
  <div class="mod">
    <div class="between">
      <div class="row wrap"><strong>{m.name}</strong>{#if m.trial}<span class="pill warn">trial</span>{/if}</div>
      <label class="toggle"><input type="checkbox" checked={m.enabled} disabled={busy === m.key}
        aria-label="{m.name} on or off" onchange={(e) => put(m, { enabled: (e.currentTarget as HTMLInputElement).checked })} /><span></span></label>
    </div>
    <p class="small muted">{m.description}</p>
    {#if m.enabled}
      {#if m.nav.length}
        <div class="row wrap">{#each m.nav as n}<a class="btn small" href={n.path}>Open {n.label}</a>{/each}</div>
      {/if}
      {#if m.key === 'samesystem'}<SameSystemPanel />{/if}
      {#if m.key === 'hass'}<HassPanel />{/if}
      {#if m.key === 'overblik'}<OverblikPanel />{/if}
      {#if m.key === 'feeds'}<FeedsPanel />{/if}
      {#if m.fields.length}
        <div class="form">
          <PluginForm fields={m.fields} bind:values={m.settings} />
          <div><button class="btn small" disabled={busy === m.key} onclick={() => put(m, { settings: m.settings })}>Save</button></div>
        </div>
      {/if}
    {/if}
  </div>
{/each}

<style>
  .mod { display: flex; flex-direction: column; gap: 6px; padding: 10px 0; border-top: 1px solid var(--line); }
  .mod:first-child { border-top: none; padding-top: 0; }
  .form { display: flex; flex-direction: column; gap: 8px; background: var(--subtle); border-radius: 12px; padding: 10px; }
  .wrap { flex-wrap: wrap; }
  p { margin: 0; }
</style>
