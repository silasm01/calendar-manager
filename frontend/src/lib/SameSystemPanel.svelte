<script lang="ts">
  import { onMount } from 'svelte';
  import { api } from './api';
  import { ago } from './format';
  import { toast } from './state.svelte';

  type St = { source: string; name: string; ok: boolean; error?: string; last_try?: string; last_success?: string;
    last_error?: string | null; shifts?: number; running?: boolean };
  let rows = $state<St[] | null>(null);
  let busy = $state(false);

  async function load() { rows = await api<St[]>('/api/m/samesystem/status').catch(() => []); }
  onMount(load);

  async function run() {
    busy = true;
    try {
      await api('/api/m/samesystem/run', { method: 'POST' });
      toast('The scraper started. The shifts come with the next sync.');
      setTimeout(load, 4000);
    } catch (e) {
      toast((e as Error).message, 'error');
    } finally {
      busy = false;
    }
  }
</script>

{#if rows}
  {#each rows as r (r.source)}
    <div class="small">
      <strong>{r.name}</strong>:
      {#if !r.ok}<span class="err">scraper not reached ({r.error})</span>
      {:else if r.running}scraping now…
      {:else if r.last_success}{r.shifts} shifts · last good scrape {ago(r.last_success)}{#if r.last_error} · <span class="err">last try failed: {r.last_error}</span>{/if}
      {:else}<span class="err">no good scrape yet{r.last_error ? `: ${r.last_error}` : ''}</span>{/if}
    </div>
  {:else}
    <p class="small muted">No SameSystem source yet. Add one in Calendars → Add source → "SameSystem shifts".</p>
  {/each}
  {#if rows.length}<div><button class="btn small" disabled={busy} onclick={run}>Scrape now</button></div>{/if}
{/if}

<style>p { margin: 0; }</style>
