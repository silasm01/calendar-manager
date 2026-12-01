<script lang="ts">
  /** One tooltip for a chart. Values lead, labels follow; line keys, not boxes. */
  let { x, y, title, rows, width }: { x: number; y: number; title: string;
    rows: { color?: string; label: string; value: string }[]; width: number } = $props();
  const left = $derived(Math.min(Math.max(8, x + 12), width - 180));
</script>

<div class="tip" style="left:{left}px; top:{Math.max(0, y - 10)}px" role="status">
  <div class="tt">{title}</div>
  {#each rows as r}
    <div class="tr">{#if r.color}<i style="background:{r.color}"></i>{/if}<strong>{r.value}</strong><span>{r.label}</span></div>
  {/each}
</div>

<style>
  .tip { position: absolute; z-index: 5; pointer-events: none; min-width: 120px; max-width: 200px; background: var(--surface); border: 1px solid var(--line-strong);
    border-radius: 10px; box-shadow: var(--shadow-pop); padding: 8px 10px; font-size: 12px; }
  .tt { color: var(--ink-3); margin-bottom: 4px; }
  .tr { display: flex; align-items: center; gap: 6px; line-height: 1.6; }
  .tr i { width: 12px; height: 2px; border-radius: 1px; flex: none; }
  .tr strong { color: var(--ink); font-variant-numeric: tabular-nums; }
  .tr span { color: var(--ink-2); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
</style>
