<script lang="ts">
  import { holiday } from './state.svelte';
  let { day, compact = false }: { day: string; compact?: boolean } = $props();
  const h = $derived(holiday(day));
</script>

{#if h}<span class="hol" class:obs={h.kind === 'observed'} class:compact title={h.kind === 'public' ? 'Public holiday' : 'Many people have this day off'}>{h.name}</span>{/if}

<style>
  .hol { display: inline-flex; align-items: center; height: 20px; padding: 0 8px; border-radius: 10px; font-size: 11px; font-weight: 600;
    background: var(--hol-bg); color: var(--hol-ink); white-space: nowrap; max-width: 100%; overflow: hidden; text-overflow: ellipsis; letter-spacing: 0; text-transform: none; }
  .hol.obs { background: var(--obs-bg); color: var(--obs-ink); }
  .hol.compact { height: 16px; padding: 0 5px; font-size: 10px; }
</style>
