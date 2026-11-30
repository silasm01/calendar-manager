<script lang="ts">
  let { items, kind = 'rect' }: { items: { name: string; color: string }[]; kind?: 'rect' | 'line' } = $props();
</script>
<div class="legend" aria-hidden="true">
  {#each items as it}<span><i class={kind} style="background:{it.color}"></i>{it.name}</span>{/each}
</div>
<style>
  .legend { display: flex; flex-wrap: wrap; gap: 4px 14px; font-size: 12px; color: var(--ink-2); }
  .legend span { display: inline-flex; align-items: center; gap: 6px; }
  i.rect { width: 10px; height: 10px; border-radius: 3px; }
  i.line { width: 14px; height: 2px; border-radius: 1px; }
</style>
