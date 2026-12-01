<script lang="ts">
  import Tip from './Tip.svelte';
  import { fmt, niceMax, ticks, series as seriesColors } from './palette';

  let { labels, values, unit = '', color: given }: { labels: string[]; values: number[]; unit?: string; color?: string } = $props();
  const color = $derived(given ?? seriesColors()[0]);
  let w = $state(320);
  const H = 170, padL = 30, padB = 22, padT = 16;
  const max = $derived(niceMax(Math.max(1, ...values)));
  const band = $derived((w - padL) / Math.max(1, labels.length));
  const bw = $derived(Math.min(24, band * 0.62));
  const y = (v: number) => padT + (H - padT - padB) * (1 - v / max);
  let hover = $state<number | null>(null);
  const top = $derived(values.indexOf(Math.max(...values)));
  const lastI = $derived(values.length - 1);
  function path(x: number, v: number) {
    const yb = y(0), yt = y(v);
    if (yb - yt < 0.5) return '';
    const r = Math.min(4, (yb - yt) / 2, bw / 2);
    return `M${x},${yb} V${yt + r} Q${x},${yt} ${x + r},${yt} H${x + bw - r} Q${x + bw},${yt} ${x + bw},${yt + r} V${yb} Z`;
  }
</script>

<div class="chart" bind:clientWidth={w}>
  <svg width={w} height={H} role="img" aria-label="Columns">
    {#each ticks(max) as t}
      <line x1={padL} x2={w} y1={y(t)} y2={y(t)} style="stroke: var(--grid)" stroke-width="1" />
      <text x={padL - 6} y={y(t) + 3} text-anchor="end" class="ax">{fmt(t)}</text>
    {/each}
    {#each labels as lab, i}
      {@const x = padL + band * i + (band - bw) / 2}
      <g role="button" tabindex="0" aria-label="{lab}: {fmt(values[i])}{unit}" onpointerenter={() => (hover = i)}
        onpointerleave={() => (hover = null)} onfocus={() => (hover = i)} onblur={() => (hover = null)}>
        <rect x={padL + band * i} y={padT} width={band} height={H - padT - padB} fill="transparent" />
        <path d={path(x, values[i])} fill={color} opacity={hover !== null && hover !== i ? 0.55 : 1} />
      </g>
      {#if (i === top || i === lastI) && values[i] > 0}
        <text x={x + bw / 2} y={y(values[i]) - 4} text-anchor="middle" class="val">{fmt(values[i])}</text>
      {/if}
      <text x={x + bw / 2} y={H - 6} text-anchor="middle" class="ax">{lab}</text>
    {/each}
    <line x1={padL} x2={w} y1={y(0)} y2={y(0)} style="stroke: var(--axis)" stroke-width="1" />
  </svg>
  {#if hover !== null}
    <Tip x={padL + band * hover + band / 2} y={y(values[hover])} width={w} title={labels[hover]}
      rows={[{ color, label: unit.trim() || 'value', value: `${fmt(values[hover])}${unit}` }]} />
  {/if}
</div>

<style>
  .chart { position: relative; }
  svg { display: block; overflow: visible; }
  g:focus { outline: none; }
  .ax { font-size: 10.5px; fill: var(--ink-3); font-variant-numeric: tabular-nums; }
  .val { font-size: 11px; fill: var(--ink-2); font-weight: 600; font-variant-numeric: tabular-nums; }
</style>
