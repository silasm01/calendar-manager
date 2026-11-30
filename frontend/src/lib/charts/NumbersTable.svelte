<script lang="ts">
  /** The table view of a chart: every value without hover. */
  let { head, rows }: { head: string[]; rows: (string | number)[][] } = $props();
  let open = $state(false);
</script>
<button class="link tiny" onclick={() => (open = !open)} aria-expanded={open}>{open ? 'Hide numbers' : 'Show numbers'}</button>
{#if open}
  <div class="wrap"><table>
    <thead><tr>{#each head as h}<th>{h}</th>{/each}</tr></thead>
    <tbody>{#each rows as r}<tr>{#each r as c, i}<td class:num={i > 0}>{c}</td>{/each}</tr>{/each}</tbody>
  </table></div>
{/if}
<style>
  .link { background: none; border: none; color: var(--accent); padding: 2px 0; align-self: flex-start; }
  .wrap { overflow-x: auto; }
  table { border-collapse: collapse; font-size: 12px; width: 100%; }
  th, td { padding: 4px 8px; border-bottom: 1px solid var(--line); text-align: left; white-space: nowrap; }
  th { color: var(--ink-3); font-weight: 600; }
  td.num { text-align: right; font-variant-numeric: tabular-nums; }
</style>
