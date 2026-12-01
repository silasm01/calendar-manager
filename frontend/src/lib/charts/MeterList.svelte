<script lang="ts">
  /** One row per item: name, a bar of its share, and the figures. */
  let { rows }: { rows: { name: string; color: string; part: number; whole: number; text: string }[] } = $props();
</script>
<div class="list">
  {#each rows as r}
    <div class="row" role="img" aria-label="{r.name}: {r.text}">
      <span class="nm"><i style="background:{r.color}"></i>{r.name}</span>
      <span class="track"><span class="fill" style="width:{r.whole ? (r.part / r.whole) * 100 : 0}%; background:{r.color}"></span></span>
      <span class="fig">{r.text}</span>
    </div>
  {/each}
</div>
<style>
  .list { display: flex; flex-direction: column; gap: 10px; }
  .row { display: grid; grid-template-columns: minmax(70px, 110px) 1fr auto; gap: 10px; align-items: center; font-size: 13px; }
  .nm { display: flex; align-items: center; gap: 6px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--ink); }
  .nm i { width: 8px; height: 8px; border-radius: 4px; flex: none; }
  .track { height: 8px; border-radius: 4px; background: var(--track); overflow: hidden; }
  .fill { display: block; height: 100%; border-radius: 4px; }
  .fig { font-size: 12px; color: var(--ink-2); font-variant-numeric: tabular-nums; white-space: nowrap; }
  @media (max-width: 420px) { .row { grid-template-columns: 1fr auto; } .track { grid-column: 1 / -1; grid-row: 2; } }
</style>
