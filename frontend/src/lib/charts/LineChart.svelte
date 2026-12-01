<script lang="ts">
  import Legend from './Legend.svelte';
  import Tip from './Tip.svelte';
  import { fmt, niceMax, ticks } from './palette';

  type Series = { name: string; color: string; values: number[] };
  /** partial: the last point is a period that is not over yet (drawn dashed, "so far"). */
  let { labels, series, unit = '', partial = false }: { labels: string[]; series: Series[]; unit?: string; partial?: boolean } = $props();

  let w = $state(320);
  const H = 190, padL = 30, padB = 22, padT = 10, padR = 10;
  const max = $derived(niceMax(Math.max(1, ...series.flatMap((s) => s.values))));
  const x = (i: number) => padL + (labels.length <= 1 ? 0 : ((w - padL - padR) * i) / (labels.length - 1));
  const y = (v: number) => padT + (H - padT - padB) * (1 - v / max);
  let hi = $state<number | null>(null);
  const every = $derived(Math.ceil(labels.length / Math.max(1, Math.floor((w - padL) / 44))));

  function move(e: PointerEvent) {
    const r = (e.currentTarget as SVGElement).getBoundingClientRect();
    const px = e.clientX - r.left;
    const step = labels.length <= 1 ? 1 : (w - padL - padR) / (labels.length - 1);
    hi = Math.max(0, Math.min(labels.length - 1, Math.round((px - padL) / step)));
  }
  function key(e: KeyboardEvent) {
    if (e.key === 'ArrowRight') hi = Math.min(labels.length - 1, (hi ?? -1) + 1);
    if (e.key === 'ArrowLeft') hi = Math.max(0, (hi ?? labels.length) - 1);
  }
  const full = (s: Series) => (partial ? s.values.slice(0, -1) : s.values);
  const d = (s: Series) => full(s).map((v, i) => `${i ? 'L' : 'M'}${x(i)},${y(v)}`).join(' ');
  const tail = (s: Series) => {
    const n = s.values.length;
    return partial && n >= 2 ? `M${x(n - 2)},${y(s.values[n - 2])} L${x(n - 1)},${y(s.values[n - 1])}` : '';
  };
</script>

<div class="chart" bind:clientWidth={w}>
  <Legend kind="line" items={series.map((s) => ({ name: s.name, color: s.color }))} />
  <!-- svelte-ignore a11y_no_noninteractive_tabindex, a11y_no_noninteractive_element_interactions -->
  <svg width={w} height={H} role="img" tabindex="0" aria-label="Lines: {series.map((s) => s.name).join(', ')}. Use the arrow keys to read values."
    onpointermove={move} onpointerleave={() => (hi = null)} onkeydown={key} onblur={() => (hi = null)}>
    {#each ticks(max) as t}
      <line x1={padL} x2={w - padR} y1={y(t)} y2={y(t)} style="stroke: var(--grid)" stroke-width="1" />
      <text x={padL - 6} y={y(t) + 3} text-anchor="end" class="ax">{fmt(t)}</text>
    {/each}
    {#each labels as lab, i}
      {#if i % every === 0}<text x={x(i)} y={H - 6} text-anchor="middle" class="ax">{lab}</text>{/if}
    {/each}
    {#if hi !== null}<line x1={x(hi)} x2={x(hi)} y1={padT} y2={H - padB} style="stroke: var(--crosshair)" stroke-width="1" />{/if}
    {#each series as s}
      <path d={d(s)} fill="none" stroke={s.color} stroke-width="2" stroke-linejoin="round" stroke-linecap="round" />
      {#if tail(s)}<path d={tail(s)} fill="none" stroke={s.color} stroke-width="2" stroke-dasharray="3 4" stroke-linecap="round" opacity="0.8" />{/if}
      {@const last = s.values.length - 1}
      {#if last >= 0}<circle cx={x(last)} cy={y(s.values[last])} r="4" fill={s.color} style="stroke: var(--surface)" stroke-width="2" />{/if}
      {#if hi !== null}<circle cx={x(hi)} cy={y(s.values[hi] ?? 0)} r="4" fill={s.color} style="stroke: var(--surface)" stroke-width="2" />{/if}
    {/each}
  </svg>
  {#if hi !== null}
    <Tip x={x(hi)} y={padT + 34} width={w} title={partial && hi === labels.length - 1 ? `${labels[hi]} (so far)` : labels[hi]}
      rows={[...series].sort((a, b) => (b.values[hi!] ?? 0) - (a.values[hi!] ?? 0)).map((s) => ({ color: s.color, label: s.name, value: `${fmt(s.values[hi!] ?? 0)}${unit}` }))} />
  {/if}
</div>

<style>
  .chart { position: relative; display: flex; flex-direction: column; gap: 8px; }
  svg { display: block; overflow: visible; touch-action: pan-y; }
  svg:focus { outline: none; }
  .ax { font-size: 10.5px; fill: var(--ink-3); font-variant-numeric: tabular-nums; }
</style>
