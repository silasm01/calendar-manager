<script lang="ts">
  import { onMount } from 'svelte';
  import { api } from './api';
  import { toast } from './state.svelte';

  type Feed = { key: string; name: string; events: number; allow_writes: boolean; url: string | null };
  let feeds = $state<Feed[] | null>(null);

  async function load() { feeds = await api<Feed[]>('/api/m/feeds').catch(() => []); }
  onMount(load);

  async function copy(url: string) {
    try { await navigator.clipboard.writeText(url); toast('Address copied'); }
    catch { toast('Copy failed: select the address and copy it', 'error'); }
  }
  async function renew(f: Feed) {
    if (!confirm(`Make a new address for "${f.name}"? Everyone who uses the old address must subscribe again.`)) return;
    await api(`/api/m/feeds/${f.key}/new-address`, { method: 'POST' });
    toast('New address made');
    await load();
  }
</script>

{#if feeds}
  {#each feeds as f (f.key)}
    <div class="feed">
      <div class="between"><strong class="small">{f.name}</strong><span class="tiny">{f.events} events</span></div>
      {#if !f.allow_writes}<div class="tiny err">"Allow writes" is off for this target, so the feed stays empty.</div>{/if}
      {#if f.url}
        <code class="url">{f.url}</code>
        <div class="row"><button class="btn small" onclick={() => copy(f.url!)}>Copy address</button>
          <button class="btn ghost small" onclick={() => renew(f)}>New address</button></div>
      {/if}
    </div>
  {:else}
    <p class="small muted">No feed yet. Add one in Calendars → Add target → "iCal feed", then give it routes in Routes.</p>
  {/each}
  <p class="tiny">Anyone with the address can read the feed, so share it only with the people it is for. The app that subscribes
    must reach this server: a phone on Tailscale can; Google Calendar ("From URL") fetches from Google's own servers.</p>
{/if}

<style>
  .feed { display: flex; flex-direction: column; gap: 6px; background: var(--subtle); border-radius: 12px; padding: 10px; }
  .url { font-size: 11.5px; word-break: break-all; background: var(--field); border: 1px solid var(--line); border-radius: 8px; padding: 6px 8px; }
  p { margin: 0; }
</style>
