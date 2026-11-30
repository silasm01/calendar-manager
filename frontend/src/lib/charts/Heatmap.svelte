<script lang="ts">
  import Tip from './Tip.svelte';
  import { BLUE } from './palette';

  /** minutes[weekday 0=Mon][hour 0..23] = average busy minutes per week in that hour. */
  let { minutes, fromHour = 6, toHour = 24 }: { minutes: number[][]; fromHour?: number; toHour?: number } = $props();
  const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
  let w = $state(320);
  const padL = 34, padT = 4, padB = 18;
  const hours = $derived(Array.from({ length: toHour - fromHour }, (_, i) => fromHour + i));
  const cw = $derived((w - padL) / hours.length);
  const ch = $derived(Math.min(26, Math.max(16, cw * 1.1)));
  const H = $derived(padT + ch * 7 + padB);
  let hover = $state<{ d: number; h: number } | null>(null);

  const STEPS = [BLUE[0], BLUE[2], BLUE[4], BLUE[6], BLUE[8], BLUE[10], BLUE[12]];
  function fill(v: number) {
    if (v < 1) return '#f4f4f1';
    const i = Math.min(STEPS.length - 1, Math.floor((v / 60) * STEPS.length));
    return STEPS[i];
  }
  const pct = (v: number) => `${Math.round((v / 60) * 100)}%`;
</script>

<div class="chart" bind:clientWidth={w}>
  <svg width={w} height={H} role="img" aria-label="Busy time by weekday and hour">
    {#each DAYS as day, d}
      <text x={padL - 6} y={padT + ch * d + ch / 2 + 3.5} text-anchor="end" class="ax">{day}</text>
      {#each hours as h, i}
        {@const v = minutes[d]?.[h] ?? 0}
        <rect x={padL + cw * i + 1} y={padT + ch * d + 1} width={Math.max(1, cw - 2)} height={ch - 2} rx="3"
          fill={fill(v)} stroke={hover?.d === d && hover?.h === h ? '#1d1f23' : 'none'} stroke-width="1.5"
          role="button" tabindex="-1" aria-label="{day} {String(h).padStart(2, '0')}:00, busy {pct(v)}"
          onpointerenter={() => (hover = { d, h })} onpointerleave={() => (hover = null)} />
      {/each}
    {/each}
    {#each hours as h, i}
      {#if h % 3 === 0}<text x={padL + cw * i} y={H - 4} class="ax">{String(h).padStart(2, '0')}</text>{/if}
    {/each}
  </svg>
  <div class="scale tiny" aria-hidden="true"><span>Free</span>{#each STEPS as c}<i style="background:{c}"></i>{/each}<span>Busy the whole hour</span></div>
  {#if hover}
    <Tip x={padL + cw * (hover.h - fromHour)} y={padT + ch * hover.d} width={w}
      title="{DAYS[hover.d]} {String(hover.h).padStart(2, '0')}:00–{String(hover.h + 1).padStart(2, '0')}:00"
      rows={[{ label: 'of this hour busy, on average', value: pct(minutes[hover.d]?.[hover.h] ?? 0) }]} />
  {/if}
</div>

<style>
  .chart { position: relative; display: flex; flex-direction: column; gap: 6px; }
  svg { display: block; overflow: visible; }
  rect:focus { outline: none; }
  .ax { font-size: 10.5px; fill: var(--ink-3); font-variant-numeric: tabular-nums; }
  .scale { display: flex; align-items: center; gap: 2px; }
  .scale i { width: 16px; height: 10px; border-radius: 2px; }
  .scale span { margin: 0 6px; }
</style>
