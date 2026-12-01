<script lang="ts">
  import Legend from './Legend.svelte';
  import Tip from './Tip.svelte';
  import { fmt, niceMax, ticks } from './palette';

  type Series = { name: string; color: string; values: number[] };
  let { labels, series, unit = '', partial = false }: { labels: string[]; series: Series[]; unit?: string; partial?: boolean } = $props();

  let w = $state(320);
  const H = 180, padL = 30, padB = 22, padT = 8;
  const totals = $derived(labels.map((_, i) => series.reduce((s, x) => s + (x.values[i] ?? 0), 0)));
  const max = $derived(niceMax(Math.max(...totals, 1)));
  const band = $derived((w - padL) / Math.max(1, labels.length));
  const bw = $derived(Math.min(24, band * 0.62));
  const y = (v: number) => padT + (H - padT - padB) * (1 - v / max);
  let hover = $state<{ i: number; x: number; y: number } | null>(null);
  const every = $derived(Math.ceil(labels.length / Math.max(1, Math.floor((w - padL) / 44))));

  function segs(i: number) {
    let acc = 0;
    const out: { s: Series; y0: number; y1: number; top: boolean }[] = [];
    const nonzero = series.filter((s) => (s.values[i] ?? 0) > 0);
    for (const s of series) {
      const v = s.values[i] ?? 0;
      if (v <= 0) continue;
      out.push({ s, y0: y(acc), y1: y(acc + v), top: s === nonzero[nonzero.length - 1] });
      acc += v;
    }
    return out;
  }
  function path(x: number, y0: number, y1: number, top: boolean, gap: boolean) {
    const r = top ? Math.min(4, (y0 - y1) / 2, bw / 2) : 0;
    const yb = gap ? y0 - 1 : y0, yt = y1 + (top ? 0 : 1);
    if (yb - yt < 0.5) return '';
    return `M${x},${yb} V${yt + r} Q${x},${yt} ${x + r},${yt} H${x + bw - r} Q${x + bw},${yt} ${x + bw},${yt + r} V${yb} Z`;
  }
</script>

<div class="chart" bind:clientWidth={w}>
  <Legend items={series.map((s) => ({ name: s.name, color: s.color }))} />
  <svg width={w} height={H} role="img" aria-label="Stacked columns: {series.map((s) => s.name).join(', ')}">
    {#each ticks(max) as t}
      <line x1={padL} x2={w} y1={y(t)} y2={y(t)} style="stroke: var(--grid)" stroke-width="1" />
      <text x={padL - 6} y={y(t) + 3} text-anchor="end" class="ax">{fmt(t)}</text>
    {/each}
    {#each labels as lab, i}
      {@const x = padL + band * i + (band - bw) / 2}
      <g role="button" tabindex="0" aria-label="{lab}: {series.map((s) => `${s.name} ${s.values[i] ?? 0}`).join(', ')}"
        onpointerenter={() => (hover = { i, x: x + bw, y: y(totals[i]) })} onpointerleave={() => (hover = null)}
        onfocus={() => (hover = { i, x: x + bw, y: y(totals[i]) })} onblur={() => (hover = null)}>
        <rect x={padL + band * i} y={padT} width={band} height={H - padT - padB} fill="transparent" />
        {#each segs(i) as sg, j}
          <path d={path(x, sg.y0, sg.y1, sg.top, j > 0)} fill={sg.s.color}
            opacity={hover && hover.i !== i ? 0.55 : partial && i === labels.length - 1 ? 0.7 : 1} />
        {/each}
      </g>
      {#if i % every === 0}<text x={x + bw / 2} y={H - 6} text-anchor="middle" class="ax">{lab}</text>{/if}
    {/each}
    <line x1={padL} x2={w} y1={y(0)} y2={y(0)} style="stroke: var(--axis)" stroke-width="1" />
  </svg>
  {#if hover}
    <Tip x={hover.x} y={hover.y} width={w} title={partial && hover.i === labels.length - 1 ? `${labels[hover.i]} (so far)` : labels[hover.i]}
      rows={[...series.map((s) => ({ color: s.color, label: s.name, value: `${fmt(s.values[hover!.i] ?? 0)}${unit}` })),
             { label: 'total', value: `${fmt(totals[hover.i])}${unit}` }]} />
  {/if}
</div>

<style>
  .chart { position: relative; display: flex; flex-direction: column; gap: 8px; }
  svg { display: block; overflow: visible; }
  .ax { font-size: 10.5px; fill: var(--ink-3); font-variant-numeric: tabular-nums; }
  g:focus { outline: none; }
</style>
