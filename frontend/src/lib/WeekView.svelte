<script lang="ts">
  import { api, type EventItem } from '$lib/api';
  import { dayKey, isoDay, minutesOfDay, time } from '$lib/format';
  import EventSheet from '$lib/EventSheet.svelte';
  import Icon from '$lib/Icon.svelte';
  import HolidayTag from '$lib/HolidayTag.svelte';
  import { color, holiday, sourceOf, store, toast } from '$lib/state.svelte';
  import { onMount, tick } from 'svelte';

  // focus: an event to show with a ring (the inbox card you clicked). The week jumps to it.
  // version: change it to load the week again (after a decision in the inbox).
  let { focus = null, version = 0, compact = false, onchanged }: {
    focus?: { key: string; start: string } | null; version?: number; compact?: boolean; onchanged?: () => void } = $props();

  const START_H = 7, END_H = 23, PX = 40; // 07:00-23:00, 40 px per hour

  // Phones get a list (scroll up and down only); wide screens get the grid.
  let narrow = $state(false);
  let active = $state('');                 // the day the strip shows as current
  const sections: Record<string, HTMLElement> = {};
  onMount(() => {
    const mq = window.matchMedia('(max-width: 719px)');
    narrow = mq.matches;
    const on = (e: MediaQueryListEvent) => (narrow = e.matches);
    mq.addEventListener('change', on);
    return () => mq.removeEventListener('change', on);
  });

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
  // Jump to the week of the focused event, then bring it into view.
  $effect(() => {
    if (!focus) return;
    const d = new Date(focus.start);
    const mon = (x: Date) => { const m = new Date(x); m.setHours(12, 0, 0, 0); m.setDate(m.getDate() - ((m.getDay() + 6) % 7)); return m; };
    offset = Math.round((mon(d).getTime() - mon(new Date()).getTime()) / (7 * 86400000));
  });
  let root: HTMLElement | undefined = $state();
  $effect(() => {
    const key = focus?.key;
    void events;
    if (!key || !root) return;
    tick().then(() => root?.querySelector<HTMLElement>(`[data-key="${CSS.escape(key)}"]`)?.scrollIntoView({ block: 'nearest', inline: 'nearest', behavior: 'smooth' }));
  });

  $effect(() => {
    void monday;
    void version;
    load();
    const keys = days.map(isoDay);
    active = keys.includes(today) ? today : keys[0];
  });

  // Day sections in the list: the strip marks the day at the top of the screen.
  $effect(() => {
    if (!narrow) return;
    void events;
    const obs = new IntersectionObserver((entries) => {
      const seen = entries.filter((e) => e.isIntersecting).map((e) => (e.target as HTMLElement).dataset.day!);
      if (seen.length) active = seen.sort()[0];
    }, { rootMargin: '-90px 0px -60% 0px' });
    Object.values(sections).forEach((el) => el && obs.observe(el));
    return () => obs.disconnect();
  });

  function jump(day: string) {
    active = day;
    const el = sections[day];
    if (el) window.scrollTo({ top: el.getBoundingClientRect().top + window.scrollY - 84, behavior: 'smooth' });
  }

  // The list: all-day first, then by start time. A timed event shows on each day it touches.
  function dayList(day: string): EventItem[] {
    const timed = events.filter((e) => !e.all_day && isoDay(new Date(e.start)) <= day
      && isoDay(new Date(new Date(e.end).getTime() - 1)) >= day);
    return [...allDay(day), ...timed.sort((a, b) => a.start.localeCompare(b.start))];
  }
  const dotsFor = (day: string) => {
    const seen = new Set<string>();
    for (const e of dayList(day)) seen.add(e.source);
    return [...seen].slice(0, 4);
  };
  const STATE_TEXT: Record<string, string> = { new: 'decide', shared: 'shared', changed: 'changed', skipped: 'skipped' };
  const long = (d: Date) => new Intl.DateTimeFormat('en-GB', { weekday: 'long', day: 'numeric', month: 'long' }).format(d);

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
      case 'changed': return `background:var(--warn-bg);color:var(--warn-ink);border:2px solid var(--warn-strong)`;
      case 'skipped': return `background:var(--subtle);color:var(--ink-3);border:1px solid var(--line);text-decoration:line-through`;
      default: return `background:var(--surface);color:var(--ink);border:1.5px dashed ${c}`;
    }
  }
</script>

<div class="wv" class:compact bind:this={root}>
<div class="head between">
  <div class="row">
    <button class="btn small" aria-label="Previous week" onclick={() => offset--}><Icon name="left" size={18} /></button>
    <button class="btn small" aria-label="Next week" onclick={() => offset++}><Icon name="right" size={18} /></button>
    {#if offset !== 0}<button class="btn small" onclick={() => (offset = 0)}>Today</button>{/if}
    <h2>{range}</h2>
  </div>
  <div class="legend small muted" class:hide={narrow}>
    <span><i class="k pend"></i>New</span><span><i class="k shared"></i>Shared</span><span><i class="k chg"></i>Changed</span><span><i class="k skip"></i>Skipped</span>
    {#each store.sources as s}<span><span class="dot" style="background:{s.color}"></span>{s.name}</span>{/each}
  </div>
</div>

{#if narrow}
  <nav class="strip" aria-label="Days">
    {#each days as d}
      {@const k = isoDay(d)}
      <button class:on={active === k} class:today={k === today} onclick={() => jump(k)} aria-label={long(d)}>
        <span class="wd">{label(d).slice(0, 2)}</span><span class="dn">{d.getDate()}</span>
        <span class="dots">{#if holiday(k)}<i class="hd" title={holiday(k)?.name}></i>{/if}{#each dotsFor(k) as src}<i style="background:{color(src)}"></i>{/each}</span>
      </button>
    {/each}
  </nav>

  <section class="agenda" aria-label="Week as a list">
    {#each days as d}
      {@const k = isoDay(d)}
      {@const list = dayList(k)}
      <div class="dsec" data-day={k} bind:this={sections[k]}>
        <h3 class:today={k === today}>{long(d)}{#if k === today}<span class="pill dry">today</span>{/if}<HolidayTag day={k} /></h3>
        {#each list as ev (ev.key + k)}
          {@const prot = sourceOf(ev.source)?.protect}
          <button class="arow" class:ring={focus?.key === ev.key} data-key={ev.key} class:skipped={ev.state === 'skipped'} onclick={() => (open = ev.key)}>
            <span class="atime">
              {#if ev.all_day}All day
              {:else}
                <span>{isoDay(new Date(ev.start)) < k ? '…' : time(ev.start)}</span>
                <span class="muted">{isoDay(new Date(new Date(ev.end).getTime() - 1)) > k ? '…' : time(ev.end)}</span>
              {/if}
            </span>
            <span class="bar" style="--c:{color(ev.source)}" class:dashed={ev.state === 'new' && !prot}></span>
            <span class="abody">
              <span class="at">{ev.title || '(no title)'}</span>
              <span class="tiny">{sourceOf(ev.source)?.name ?? ev.source}{#if ev.location} · {ev.location}{/if}</span>
            </span>
            {#if !prot}<span class="pill st-{ev.state}">{STATE_TEXT[ev.state] ?? ev.state}</span>{/if}
          </button>
        {:else}
          <div class="tiny empty">Nothing</div>
        {/each}
      </div>
    {/each}
  </section>
{:else}
<section class="cal" aria-label="Week">
  <div class="inner">
    <div class="grid headrow">
      <div></div>
      {#each days as d}
        <div class="dh" class:today={isoDay(d) === today}><div>{label(d)}</div><div class="num">{d.getDate()}</div><HolidayTag day={isoDay(d)} compact /></div>
      {/each}
    </div>
    <div class="grid alldayrow">
      <div class="hl">all day</div>
      {#each days as d}
        <div class="adcell">
          {#each allDay(isoDay(d)) as ev (ev.key)}
            <button class="ad" class:ring={focus?.key === ev.key} data-key={ev.key} style={style(ev)} onclick={() => (open = ev.key)}>{ev.title || '(no title)'}</button>
          {/each}
        </div>
      {/each}
    </div>
    <div class="grid body">
      <div class="hours">{#each hours as h}<div style="height:{PX}px">{String(h).padStart(2, '0')}</div>{/each}</div>
      {#each days as d}
        <div class="col" style="height:{(END_H - START_H) * PX}px; background-size: 100% {PX}px">
          {#each placeDay(isoDay(d)) as p (p.ev.key)}
            <button class="ev" class:ring={focus?.key === p.ev.key} data-key={p.ev.key} style="{style(p.ev)}; top:{p.top + 1}px; height:{p.height - 2}px; left:calc({(p.lane / p.lanes) * 100}% + 3px); width:calc({100 / p.lanes}% - 6px)"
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
{/if}

</div>

{#if open}
  <EventSheet eventKey={open} onclose={() => (open = null)} onchanged={() => { load(); onchanged?.(); }} />
{/if}

<style>
  .head { padding: 20px 0 12px; flex-wrap: wrap; }
  .head h2 { font-size: 18px; margin-left: 8px; }
  .legend { display: flex; flex-wrap: wrap; gap: 12px; }
  .legend span { display: inline-flex; align-items: center; gap: 6px; }
  .k { width: 14px; height: 10px; border-radius: 3px; display: inline-block; }
  .k.pend { border: 1.5px dashed var(--ink-2); }
  .k.shared { background: var(--ink-2); }
  .k.chg { border: 2px solid var(--warn-strong); background: var(--warn-bg); }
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
  .adcell { padding: 4px; display: flex; flex-direction: column; gap: 3px; border-left: 1px solid var(--hour-line); }
  .ad { border-radius: 6px; padding: 3px 6px; font-size: 11px; font-weight: 600; text-align: left; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; min-height: 22px; }
  .hours { font-size: 11px; color: var(--ink-3); }
  .hours div { padding: 2px 8px; }
  .col { position: relative; border-left: 1px solid var(--hour-line); background-image: linear-gradient(to bottom, var(--hour-line) 1px, transparent 1px); }
  .ev { position: absolute; border-radius: 8px; padding: 4px 6px; font-size: 12px; text-align: left; overflow: hidden; display: flex; flex-direction: column; align-items: flex-start; }
  .ev .t { font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 100%; }
  .ev .tm { font-size: 11px; opacity: 0.9; }
  .hide { display: none; }
  .ring { box-shadow: 0 0 0 2px var(--surface), 0 0 0 4px var(--accent); z-index: 3; }
  .compact .head { padding-top: 0; }
  .compact .inner { min-width: 560px; }
  .compact .legend { gap: 8px; font-size: 12px; }

  /* Phone list */
  .strip { position: sticky; top: 0; z-index: 10; display: grid; grid-template-columns: repeat(7, 1fr); gap: 4px;
    background: var(--bg); padding: 6px 0 8px; margin: 0 -2px; }
  .strip button { display: flex; flex-direction: column; align-items: center; gap: 1px; padding: 6px 0 5px; border-radius: 12px;
    border: 1px solid transparent; background: none; min-height: 58px; }
  .strip .wd { font-size: 11px; color: var(--ink-3); text-transform: uppercase; letter-spacing: .04em; }
  .strip .dn { font-size: 17px; font-weight: 600; color: var(--ink); }
  .strip button.today .dn { color: var(--accent); }
  .strip button.on { background: var(--surface); border-color: var(--line-strong); }
  .strip .dots { display: flex; gap: 3px; height: 6px; }
  .strip .dots i { width: 6px; height: 6px; border-radius: 3px; }
  .strip .dots i.hd { background: none; border: 1.5px solid #c2571a; width: 4px; height: 4px; }
  .agenda { display: flex; flex-direction: column; gap: 14px; padding-bottom: 8px; }
  .dsec h3 { font-size: 14px; font-weight: 600; color: var(--ink-2); margin: 0 0 6px; display: flex; gap: 8px; align-items: center; }
  .dsec h3.today { color: var(--accent); }
  .arow { display: grid; grid-template-columns: 48px 4px 1fr auto; gap: 10px; align-items: center; width: 100%; text-align: left;
    background: var(--surface); border: 1px solid var(--line); border-radius: 12px; padding: 10px 12px; min-height: 56px; margin-bottom: 6px; }
  .arow.skipped .at { text-decoration: line-through; color: var(--ink-3); }
  .atime { display: flex; flex-direction: column; font-size: 12px; font-variant-numeric: tabular-nums; line-height: 1.3; }
  .bar { align-self: stretch; border-radius: 2px; background: var(--c); }
  .bar.dashed { background: repeating-linear-gradient(to bottom, var(--c) 0 5px, transparent 5px 9px); }
  .abody { display: flex; flex-direction: column; min-width: 0; }
  .at { font-weight: 600; font-size: 15px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .abody .tiny { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .st-new { background: var(--surface); border: 1.5px dashed var(--ink-3); color: var(--ink-2); }
  .st-shared { background: var(--ok-bg); color: var(--ok-ink); }
  .st-changed { background: var(--warn-bg); color: var(--warn-ink); }
  .st-skipped { background: var(--subtle); color: var(--ink-3); }
  .empty { padding: 2px 2px 4px; }
  @media (max-width: 719px) { .head { padding: 14px 0 4px; } .head h2 { font-size: 16px; } }
</style>
