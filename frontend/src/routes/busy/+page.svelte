<script lang="ts">
  import { onMount } from 'svelte';
  import { api, ApiError } from '$lib/api';
  import Icon from '$lib/Icon.svelte';
  import HolidayTag from '$lib/HolidayTag.svelte';
  import { toast } from '$lib/state.svelte';

  type Block = { start: string; end: string; title: string; all_day: boolean };
  type Lane = { source: string; name: string; color: string; blocks: Block[]; all_day: { title: string; busy: boolean }[] };
  type Day = { date: string; lanes: Lane[]; free: { start: string; end: string; minutes: number }[] };
  type Week = { start: string; sources: string[]; day_start: string; day_end: string; min_free: number; days: Day[];
    all_sources: { key: string; name: string; color: string }[] };

  let wk = $state<Week | null>(null);
  let off = $state(false);
  let start = $state<string | null>(null);
  let chosen = $state<string[]>([]);

  async function load() {
    const q = new URLSearchParams();
    if (start) q.set('start', start);
    if (chosen.length) q.set('sources', chosen.join(','));
    try {
      wk = await api<Week>(`/api/m/busy/week?${q}`);
      if (!chosen.length) chosen = [...wk.sources];
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) off = true;
      else toast((e as Error).message, 'error');
    }
  }
  onMount(load);

  const toMin = (hhmm: string) => { const [h, m] = hhmm.split(':').map(Number); return h * 60 + m; };
  const lo = $derived(wk ? toMin(wk.day_start) : 480);
  const hi = $derived(wk ? toMin(wk.day_end) : 1320);
  const ticks = $derived.by(() => {
    const out: number[] = [];
    for (let h = Math.ceil(lo / 60); h * 60 <= hi; h += 2) out.push(h);
    return out;
  });
  /** Minutes after midnight of the day `date` (ISO times already use the app's time zone). */
  function minOf(iso: string, date: string) {
    const m = toMin(iso.slice(11, 16));
    return iso.slice(0, 10) > date ? 24 * 60 : m;
  }
  function pos(b: { start: string; end: string }, date: string) {
    const a = Math.max(lo, minOf(b.start, date));
    const z = Math.min(hi, minOf(b.end, date));
    if (z <= a) return null;
    return `left: ${((a - lo) / (hi - lo)) * 100}%; width: ${((z - a) / (hi - lo)) * 100}%`;
  }
  const hm = (iso: string) => iso.slice(11, 16);
  const dur = (m: number) => (m >= 60 ? `${Math.floor(m / 60)} h${m % 60 ? ` ${m % 60} min` : ''}` : `${m} min`);
  const dayName = (d: string) => new Intl.DateTimeFormat('en-GB', { weekday: 'long', day: 'numeric', month: 'short' }).format(new Date(`${d}T12:00:00`));
  const today = new Date().toLocaleDateString('sv-SE');
  const range = $derived(wk ? `${dayName(wk.days[0].date).split(' ').slice(1).join(' ')} – ${dayName(wk.days[6].date).split(' ').slice(1).join(' ')}` : '');

  function shift(days: number) {
    const d = new Date(`${wk!.start}T12:00:00`);
    d.setDate(d.getDate() + days);
    start = d.toLocaleDateString('sv-SE');
    load();
  }
  function toggle(k: string) {
    chosen = chosen.includes(k) ? chosen.filter((x) => x !== k) : [...chosen, k];
    if (chosen.length) load();
  }
</script>

<svelte:head><title>Who is busy · CalManage</title></svelte:head>

<div class="page">
  <div class="between head">
    <h1>Who is busy</h1>
  </div>

  {#if off}
    <section class="card"><p class="small">The Who is busy module is off. Turn it on in <a href="/settings/modules">Settings → Modules</a>.</p></section>
  {:else if wk}
    <div class="between nav">
      <button class="btn small" aria-label="Previous week" onclick={() => shift(-7)}><Icon name="left" size={18} /></button>
      <div class="center"><div class="plabel">{range}</div>
        {#if start}<button class="link small" onclick={() => { start = null; load(); }}>This week</button>{/if}</div>
      <button class="btn small" aria-label="Next week" onclick={() => shift(7)}><Icon name="right" size={18} /></button>
    </div>

    <div class="chips" role="group" aria-label="Calendars to compare">
      {#each wk.all_sources as s (s.key)}
        <button class:on={chosen.includes(s.key)} onclick={() => toggle(s.key)}><span class="dot" style="background: {s.color}"></span>{s.name}</button>
      {/each}
    </div>
    <p class="tiny">Free time between {wk.day_start} and {wk.day_end}, at least {dur(wk.min_free)}. Change this in <a href="/settings/modules">Settings → Modules</a>.</p>

    {#each wk.days as d (d.date)}
      <section class="card day" class:today={d.date === today} aria-label={dayName(d.date)}>
        <div class="between dh"><div class="row"><h3>{dayName(d.date)}</h3><HolidayTag day={d.date} /></div>
          {#if d.date === today}<span class="pill dry">today</span>{/if}</div>
        <div class="grid">
          <div></div>
          <div class="axis" aria-hidden="true">
            {#each ticks as h}<span style="left: {((h * 60 - lo) / (hi - lo)) * 100}%">{String(h).padStart(2, '0')}</span>{/each}
          </div>
          {#each d.lanes as l (l.source)}
            <div class="who"><span class="dot" style="background: {l.color}"></span><span class="nm">{l.name}</span></div>
            <div class="track">
              {#each ticks as h}<i class="tick" style="left: {((h * 60 - lo) / (hi - lo)) * 100}%"></i>{/each}
              {#each l.blocks as b}
                {@const p = pos(b, d.date)}
                {#if p}<span class="blk" style="{p}; background: {l.color}" title="{b.title || 'Busy'} {b.all_day ? '(all day)' : `${hm(b.start)}–${hm(b.end)}`}"></span>{/if}
              {/each}
            </div>
            {#if l.all_day.length}
              <div></div><div class="tiny allday">All day: {l.all_day.map((a) => a.title || 'event').join(', ')}</div>
            {/if}
          {/each}
          <div class="who free"><span class="nm">Free</span></div>
          <div class="track ftrack">
            {#each d.free as f}
              {@const p = pos(f, d.date)}
              {#if p}<span class="blk fblk" style={p} title="Free {hm(f.start)}–{f.end.slice(0, 10) > d.date ? '24:00' : hm(f.end)}"></span>{/if}
            {/each}
          </div>
        </div>
        <div class="small">
          {#if d.free.length}
            <strong>Free together:</strong> {d.free.map((f) => `${hm(f.start)}–${f.end.slice(0, 10) > d.date ? '24:00' : hm(f.end)}`).join(', ')}
          {:else}
            <span class="muted">No shared free time.</span>
          {/if}
        </div>
      </section>
    {/each}
  {/if}
</div>

<style>
  .page { max-width: 760px; margin: 0 auto; padding-top: 24px; display: flex; flex-direction: column; gap: 12px; }
  h3 { font-size: 15px; }
  p { margin: 0; }
  .nav .center { text-align: center; }
  .plabel { font-family: var(--display); font-weight: 600; font-size: 17px; }
  .link { background: none; border: none; color: var(--accent); padding: 2px; }
  .chips { display: flex; gap: 8px; flex-wrap: wrap; }
  .chips button { height: 32px; padding: 0 14px; border-radius: 16px; border: 1px solid var(--line-strong); background: var(--surface); font-size: 13px; display: inline-flex; align-items: center; gap: 6px; }
  .chips button.on { background: var(--ink); border-color: var(--ink); color: var(--on-ink); }
  .day.today { border-color: var(--today-line); }
  .grid { display: grid; grid-template-columns: 76px 1fr; gap: 6px 8px; align-items: center; }
  .axis { position: relative; height: 14px; }
  .axis span { position: absolute; transform: translateX(-50%); font-size: 11px; color: var(--ink-3); font-variant-numeric: tabular-nums; }
  .who { display: flex; align-items: center; gap: 6px; min-width: 0; font-size: 13px; }
  .nm { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .who.free { color: var(--ok); font-weight: 600; }
  .track { position: relative; height: 22px; background: var(--subtle); border-radius: 6px; overflow: hidden; }
  .tick { position: absolute; top: 0; bottom: 0; width: 1px; background: var(--line-strong); opacity: .6; }
  .blk { position: absolute; top: 3px; bottom: 3px; border-radius: 4px; opacity: .9; min-width: 3px; }
  .ftrack { background: var(--free-bg); }
  .fblk { background: var(--free-fill); }
  .allday { margin-top: -4px; }
  @media (max-width: 420px) { .grid { grid-template-columns: 58px 1fr; } }
</style>
