<script lang="ts">
  import { onMount } from 'svelte';
  import { api } from './api';
  import { toast } from './state.svelte';

  let { onmade }: { onmade?: () => void } = $props();
  type S = { id: string; text: string; count: number; action: 'share' | 'skip'; summary: string };
  let list = $state<S[]>([]);
  let busy = $state('');

  async function load() { list = await api<S[]>('/api/m/suggestions').catch(() => []); }
  onMount(load);

  async function accept(s: S) {
    busy = s.id;
    try {
      const r = await api<{ applied: { shared: number; skipped: number } | null }>('/api/m/suggestions/accept', { method: 'POST', body: { id: s.id } });
      const n = (r.applied?.shared ?? 0) + (r.applied?.skipped ?? 0);
      toast(n ? `Rule made. It decided ${n} waiting events.` : 'Rule made');
      await load();
      onmade?.();
    } catch (e) {
      toast((e as Error).message, 'error');
    } finally {
      busy = '';
    }
  }
  async function dismiss(s: S) {
    await api('/api/m/suggestions/dismiss', { method: 'POST', body: { id: s.id } });
    await load();
  }
</script>

{#each list as s (s.id)}
  <article class="card sug">
    <div class="row"><span class="pill warn">suggestion</span><span class="tiny">{s.summary} → {s.action === 'share' ? 'Share' : 'Skip'}</span></div>
    <p class="small">{s.text}</p>
    <div class="row">
      <button class="btn primary small" disabled={busy === s.id} onclick={() => accept(s)}>Make the rule</button>
      <button class="btn ghost small" disabled={busy === s.id} onclick={() => dismiss(s)}>Not now</button>
    </div>
  </article>
{/each}

<style>
  .sug { border-style: dashed; }
  p { margin: 0; }
</style>
