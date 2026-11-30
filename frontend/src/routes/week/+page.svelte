<script lang="ts">
  import { api, type EventItem } from '$lib/api';
  import { dayKey, isoDay, minutesOfDay, time } from '$lib/format';
  import EventSheet from '$lib/EventSheet.svelte';
  import Icon from '$lib/Icon.svelte';
  import { color, sourceOf, store, toast } from '$lib/state.svelte';

  const START_H = 7, END_H = 23, PX = 40; // 07:00-23:00, 40 px per hour

  let offset = $state(0);
  let events = $state<EventItem[]>([]);
  let open = $state<string | null>(null);

  // Monday of the shown week (local calendar of the browser).
  const monday = $derived.by(() => {
    const d = new Date();
    d.setHours(12, 0, 0, 0);
    d.setDate(d.getDate() - ((d.getDay() + 6) % 7) + offset * 7);
    return d;
  });
  const days = $derived(Array.from({ length: 7 }, (_, i) => {
    const d = new Date(monday);
    d.setDate(d.getDate() + i);
    return d;
  }));
  const today = isoDay(new Date());

  async function load() {
    const start = new Date(monday); start.setHours(0, 0, 0, 0);
    const end = new Date(start); end.setDate(end.getDate() + 7);
    try {
      const q = new URLSearchParams({ start: start.toISOString(), end: end.toISOString(), limit: '2000' });
      events = await api<EventItem[]>(`/api/events?${q}`);
    } catch (e) {
      toast((e as Error).message, 'error');
    }
  }
  $effect(() => { void monday; load(); });

  type Placed = { ev: EventItem; top: number; height: number; lane: number; lanes: number };

  function placeDay(day: string): Placed[] {
    const items = events
      .filter((e) => !e.all_day && dayKey(e) === day)
      .map((ev) => {
        const s = Math.max(minutesOfDay(ev.start), START_H * 60);
        const sameDay = isoDay(new Date(ev.end)) === day;
        const e = Math.min(sameDay ? minutesOfDay(ev.end) : END_H * 60, END_H * 60);
        return { ev, s, e: Math.max(e, s + 20) };
      })
      .sort((a, b) => a.s - b.s);
    // Greedy lanes for overlapping events.
    const out: Placed[] = [];
    let cluster: typeof items = [];
    let clusterEnd = -1;
    const flush = () => {
      const laneEnds: number[] = [];
      const placed = cluster.map((it) => {
        let lane = laneEnds.findIndex((end) => end <= it.s);
        if (lane === -1) { lane = laneEnds.length; laneEnds.push(it.e); } else laneEnds[lane] = it.e;
        return { ev: it.ev, top: ((it.s - START_H * 60) / 60) * PX, height: ((it.e - it.s) / 60) * PX, lane, lanes: 0 };
      });
      placed.forEach((p) => (p.lanes = laneEnds.length));
      out.push(...placed);
      cluster = [];
    };
    for (const it of items) {
      if (cluster.length && it.s >= clusterEnd) flush();
      cluster.push(it);
      clusterEnd = Math.max(clusterEnd, it.e);
    }
    if (cluster.length) flush();
    return out;
  }

  const allDay = (day: string) => events.filter((e) => e.all_day && e.start_date && e.end_date && e.start_date <= day && day < e.end_date);
  const label = (d: Date) => new Intl.DateTimeFormat('en-GB', { weekday: 'short' }).format(d);
  const range = $derived(`${new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short' }).format(days[0])} – ${new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', year: 'numeric' }).format(days[6])}`);
  const hours = Array.from({ length: END_H - START_H }, (_, i) => START_H + i);

  function style(ev: EventItem): string {
    const c = color(ev.source);
    // Protected sources (work) need no decision: show them as plain context.
    if (sourceOf(ev.source)?.protect) return `background:${c}26;color:var(--ink);border:1px solid ${c}`;
    switch (ev.state) {
      case 'shared': return `background:${c};color:#fff;border:1px solid ${c}`;
      case 'changed': return `background:var(--warn-bg);color:var(--warn-ink);border:2px solid #C07A00`;
      case 'skipped': return `background:var(--subtle);color:var(--ink-3);border:1px solid var(--line);text-decoration:line-through`;
      default: return `background:#fff;color:var(--ink);border:1.5px dashed ${c}`;
    }
  }
</script>

<svelte:head><title>Week · CalManage</title></svelte:head>

<div class="head between">
  <div class="row">
    <button class="btn small" aria-label="Previous week" onclick={() => offset--}><Icon name="left" size={18} /></button>
    <button class="btn small" aria-label="Next week" onclick={() => offset++}><Icon name="right" size={18} /></button>
    {#if offset !== 0}<button class="btn small" onclick={() => (offset = 0)}>Today</button>{/if}
    <h2>{range}</h2>
  </div>
  <div class="legend small muted">
    <span><i class="k pend"></i>New</span><span><i class="k shared"></i>Shared</span><span><i class="k chg"></i>Changed</span><span><i class="k skip"></i>Skipped</span>
    {#each store.sources as s}<span><span class="dot" style="background:{s.color}"></span>{s.name}</span>{/each}
  </div>
</div>

<section class="cal" aria-label="Week">
  <div class="inner">
    <div class="grid headrow">
      <div></div>
      {#each days as d}
        <div class="dh" class:today={isoDay(d) === today}><div>{label(d)}</div><div class="num">{d.getDate()}</div></div>
      {/each}
    </div>
    <div class="grid alldayrow">
      <div class="hl">all day</div>
      {#each days as d}
        <div class="adcell">
          {#each allDay(isoDay(d)) as ev (ev.key)}
            <button class="ad" style={style(ev)} onclick={() => (open = ev.key)}>{ev.title || '(no title)'}</button>
          {/each}
        </div>
      {/each}
    </div>
    <div class="grid body">
      <div class="hours">{#each hours as h}<div style="height:{PX}px">{String(h).padStart(2, '0')}</div>{/each}</div>
      {#each days as d}
        <div class="col" style="height:{(END_H - START_H) * PX}px; background-size: 100% {PX}px">
          {#each placeDay(isoDay(d)) as p (p.ev.key)}
            <button class="ev" style="{style(p.ev)}; top:{p.top + 1}px; height:{p.height - 2}px; left:calc({(p.lane / p.lanes) * 100}% + 3px); width:calc({100 / p.lanes}% - 6px)"
              onclick={() => (open = p.ev.key)} title="{p.ev.title} {time(p.ev.start)}–{time(p.ev.end)}">
              <span class="t">{p.ev.title || '(no title)'}</span>
              {#if p.height > 34}<span class="tm">{time(p.ev.start)}–{time(p.ev.end)}</span>{/if}
            </button>
          {/each}
        </div>
      {/each}
    </div>
  </div>
</section>

{#if open}
  <EventSheet eventKey={open} onclose={() => (open = null)} onchanged={load} />
{/if}

<style>
  .head { padding: 20px 0 12px; flex-wrap: wrap; }
  .head h2 { font-size: 18px; margin-left: 8px; }
  .legend { display: flex; flex-wrap: wrap; gap: 12px; }
  .legend span { display: inline-flex; align-items: center; gap: 6px; }
  .k { width: 14px; height: 10px; border-radius: 3px; display: inline-block; }
  .k.pend { border: 1.5px dashed var(--ink-2); }
  .k.shared { background: var(--ink-2); }
  .k.chg { border: 2px solid #C07A00; background: var(--warn-bg); }
  .k.skip { background: var(--subtle); border: 1px solid var(--line); }
  .cal { background: var(--surface); border: 1px solid var(--line); border-radius: 16px; overflow-x: auto; }
  .inner { min-width: 720px; }
  .grid { display: grid; grid-template-columns: 52px repeat(7, minmax(0, 1fr)); }
  .headrow { border-bottom: 1px solid var(--line); font-size: 12px; color: var(--ink-3); }
  .dh { padding: 10px 8px; }
  .dh .num { font-size: 18px; font-weight: 600; color: var(--ink); }
  .dh.today .num { color: var(--accent); }
  .alldayrow { border-bottom: 1px solid var(--line); min-height: 34px; }
  .hl { font-size: 11px; color: var(--ink-3); padding: 10px 8px; }
  .adcell { padding: 4px; display: flex; flex-direction: column; gap: 3px; border-left: 1px solid #ededE8; }
  .ad { border-radius: 6px; padding: 3px 6px; font-size: 11px; font-weight: 600; text-align: left; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; min-height: 22px; }
  .hours { font-size: 11px; color: var(--ink-3); }
  .hours div { padding: 2px 8px; }
  .col { position: relative; border-left: 1px solid #ededE8; background-image: linear-gradient(to bottom, #ededE8 1px, transparent 1px); }
  .ev { position: absolute; border-radius: 8px; padding: 4px 6px; font-size: 12px; text-align: left; overflow: hidden; display: flex; flex-direction: column; align-items: flex-start; }
  .ev .t { font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 100%; }
  .ev .tm { font-size: 11px; opacity: 0.9; }
</style>
