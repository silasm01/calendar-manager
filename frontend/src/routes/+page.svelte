<script lang="ts">
  import { onMount } from 'svelte';
  import { page } from '$app/state';
  import { goto } from '$app/navigation';
  import { api, ek, type EventItem } from '$lib/api';
  import { ago, dayKey, dayLabel, inTime, when } from '$lib/format';
  import EventSheet from '$lib/EventSheet.svelte';
  import Icon from '$lib/Icon.svelte';
  import HolidayTag from '$lib/HolidayTag.svelte';
  import WeekView from '$lib/WeekView.svelte';
  import { nav } from '$lib/nav.svelte';
  import { color, inkFor, loadSources, savedMessage, sourceName, store, toast } from '$lib/state.svelte';

  type Item = { lead: EventItem; count: number };

  let events = $state<EventItem[]>([]);
  let loading = $state(true);
  let syncing = $state(false);
  let filter = $state<string | null>(null);
  let open = $state<string | null>(null);
  let working = $state<string | null>(null);

  type Problem = { key: string; kind: string; title: string; detail: string; link: string };
  let problems = $state<Problem[]>([]);
  let snoozed = $state<EventItem[]>([]);
  let showSnoozed = $state(false);

  // Wide screens: the week is beside the inbox. A click on a card shows that event in the week.
  let picked = $state<{ key: string; start: string } | null>(null);
  let weekVersion = $state(0);
  const pick = (e: EventItem) => (picked = picked?.key === e.key ? null : { key: e.key, start: e.start });

  async function load() {
    api<Problem[]>('/api/problems').then((p) => (problems = p)).catch(() => {});
    api<EventItem[]>('/api/inbox?include_snoozed=1').then((all) => {
      const now = Date.now();
      snoozed = all.filter((e) => e.snoozed_until && Date.parse(e.snoozed_until) > now);
    }).catch(() => {});
    try {
      events = await api<EventItem[]>('/api/inbox');
      store.waiting = events.length;
      weekVersion++;
    } catch (e) {
      toast((e as Error).message, 'error');
    } finally {
      loading = false;
    }
  }
  onMount(async () => {
    await load();
    // A tap on a push notification opens /?event=<key>
    const key = page.url.searchParams.get('event');
    if (key) {
      open = key;
      await goto('/', { replaceState: true, keepFocus: true, noScroll: true });
    }
  });

  const visible = $derived(filter ? events.filter((e) => e.source === filter) : events);
  const changed = $derived(visible.filter((e) => e.state === 'changed'));

  // New events: one card per series (first date), grouped by day.
  const groups = $derived.by(() => {
    const seen = new Map<string, Item>();
    const items: Item[] = [];
    for (const e of visible) {
      if (e.state !== 'new') continue;
      const sk = e.is_recurring ? `${e.source}|${e.uid}` : e.key;
      const hit = seen.get(sk);
      if (hit) hit.count++;
      else {
        const it = { lead: e, count: 1 };
        seen.set(sk, it);
        items.push(it);
      }
    }
    const days = new Map<string, Item[]>();
    for (const it of items) {
      const d = dayKey(it.lead);
      if (!days.has(d)) days.set(d, []);
      days.get(d)!.push(it);
    }
    return [...days.entries()];
  });

  const counts = $derived.by(() => {
    const m = new Map<string, number>();
    for (const e of events) m.set(e.source, (m.get(e.source) ?? 0) + 1);
    return m;
  });

  const lastSync = $derived(
    store.sources.map((s) => s.last_sync?.finished_at ?? null).filter(Boolean).sort().at(-1) ?? null
  );
  const failing = $derived(store.sources.filter((s) => s.enabled && s.last_sync && !s.last_sync.ok));

  async function syncNow() {
    syncing = true;
    try {
      await api('/api/sync', { method: 'POST' });
      await Promise.all([load(), loadSources()]);
      toast('Synced');
    } catch (e) {
      toast((e as Error).message, 'error');
    } finally {
      syncing = false;
    }
  }

  async function quick(e: EventItem, action: 'share' | 'skip', series = false) {
    working = e.key;
    try {
      const r = await api<{ keys: string[]; write_mode: string }>(`/api/events/${ek(e.key)}/${action}`, {
        method: 'POST',
        body: { series }
      });
      const n = r.keys.length > 1 ? ` ${r.keys.length} events` : '';
      toast(savedMessage(r.write_mode, action === 'share' ? `Shared${n}` : `Skipped${n}`));
      await load();
    } catch (err) {
      toast((err as Error).message, 'error');
    } finally {
      working = null;
    }
  }
</script>

<svelte:head><title>Inbox · CalManage</title></svelte:head>

<div class="split" class:on={nav.split}>
<div class="page">
  <header class="head">
    <div class="between">
      <h1>Inbox</h1>
      <button class="btn small sync" onclick={syncNow} disabled={syncing} aria-label="Sync now">
        <span class:spin={syncing}><Icon name="sync" size={14} color="var(--ok)" /></span>
        {syncing ? 'Syncing…' : `Synced ${ago(lastSync)}`}
      </button>
    </div>
    <p class="muted small">
      {#if loading}Loading…{:else if events.length === 0}Nothing needs a decision.{:else}{events.length} {events.length === 1 ? 'event needs' : 'events need'} a decision{/if}
    </p>
    {#each problems as pr (pr.key)}
      <a class="banner" href={pr.link}><Icon name="warn" size={16} /><span><strong>{pr.title}</strong>{pr.detail ? ` · ${pr.detail}` : ''}</span></a>
    {:else}
      {#if failing.length}
        <a class="banner" href="/settings/calendars"><Icon name="warn" size={16} /><span>Sync failed for {failing.map((s) => s.name).join(', ')}. See Settings → Calendars.</span></a>
      {/if}
    {/each}
    {#if store.sources.length > 1}
      <div class="chips" role="group" aria-label="Filter by calendar">
        <button class:on={!filter} onclick={() => (filter = null)}>All {events.length}</button>
        {#each store.sources.filter((s) => counts.get(s.key)) as s}
          <button class:on={filter === s.key} onclick={() => (filter = filter === s.key ? null : s.key)}>
            <span class="dot" style="background: {s.color}"></span>{s.name} {counts.get(s.key)}
          </button>
        {/each}
      </div>
    {/if}
  </header>

  <div class="list">
    {#if changed.length}
      <div class="eyebrow">Changed</div>
      {#each changed as e (e.key)}
        <article class="card warn" class:sel={picked?.key === e.key}>
          <div class="between">
            <span class="src" style="color: {inkFor(color(e.source))}"><span class="dot" style="background: {color(e.source)}"></span>{sourceName(e.source)}</span>
            <span class="pill warn">Needs a check</span>
          </div>
          <svelte:element this={nav.split ? 'button' : 'div'} class="pick" onclick={nav.split ? () => pick(e) : undefined}
            aria-pressed={nav.split ? picked?.key === e.key : undefined} role={nav.split ? undefined : 'none'}>
            <div class="title">{e.title || '(no title)'}</div>
            <div class="muted small">{when(e)}</div>
            {#if e.conflict}<div class="small conflict">{e.conflict}</div>{/if}
          </svelte:element>
          <div class="row">
            <button class="btn primary grow" disabled={working === e.key} onclick={() => quick(e, 'share')}>Update copy</button>
            <button class="btn" onclick={() => (open = e.key)}>Details</button>
            <button class="btn ghost" disabled={working === e.key} onclick={() => quick(e, 'skip')}>Remove</button>
          </div>
        </article>
      {/each}
    {/if}

    {#each groups as [day, items] (day)}
      <div class="eyebrow dayhead">{dayLabel(day)} <HolidayTag {day} /></div>
      {#each items as it (it.lead.key)}
        {@const e = it.lead}
        <article class="card" class:sel={picked?.key === e.key}>
          <div class="between">
            <span class="src" style="color: {inkFor(color(e.source))}"><span class="dot" style="background: {color(e.source)}"></span>{sourceName(e.source)}</span>
            {#if it.count > 1}
              <span class="row tiny"><Icon name="repeat" size={13} color="var(--ink-3)" />{it.count} dates</span>
            {:else if e.all_day}
              <span class="tiny">All day</span>
            {/if}
          </div>
          <svelte:element this={nav.split ? 'button' : 'div'} class="pick" onclick={nav.split ? () => pick(e) : undefined}
            aria-pressed={nav.split ? picked?.key === e.key : undefined} role={nav.split ? undefined : 'none'}>
            <div class="title">{e.title || '(no title)'}</div>
            <div class="muted small">{when(e)}{it.count > 1 ? ' · first date' : ''}</div>
          </svelte:element>
          <div class="row">
            {#if it.count > 1}
              <button class="btn primary grow" disabled={working === e.key} onclick={() => quick(e, 'share', true)}>Share all</button>
              <button class="btn" disabled={working === e.key} onclick={() => quick(e, 'share')}>This one</button>
            {:else}
              <button class="btn primary grow" disabled={working === e.key} onclick={() => quick(e, 'share')}>Share</button>
            {/if}
            <button class="btn" onclick={() => (open = e.key)}>Details</button>
            <button class="btn ghost" disabled={working === e.key} onclick={() => quick(e, 'skip', it.count > 1)}>Skip</button>
          </div>
        </article>
      {/each}
    {/each}

    {#if snoozed.length}
      <button class="btn ghost small later-toggle" onclick={() => (showSnoozed = !showSnoozed)}>
        {snoozed.length} put off for later · {showSnoozed ? 'Hide' : 'Show'}</button>
      {#if showSnoozed}
        {#each snoozed as e (e.key)}
          <div class="card snz">
            <div class="between"><div><div class="small"><strong>{e.title || '(no title)'}</strong> · {sourceName(e.source)}</div>
              <div class="tiny">{when(e)} · back {inTime(e.snoozed_until)}</div></div>
              <button class="btn small" onclick={async () => { await api(`/api/events/${ek(e.key)}/snooze`, { method: 'DELETE' }); await load(); }}>Now</button></div>
          </div>
        {/each}
      {/if}
    {/if}

    {#if !loading && events.length === 0}
      <div class="empty">
        <p>All done. New events show here after the next sync.</p>
        {#if !nav.split}<a href="/week">Open the week view</a>{/if}
      </div>
    {/if}
  </div>
</div>

{#if nav.split}
  <aside class="weekcol" aria-label="Week">
    <WeekView focus={picked} version={weekVersion} compact onchanged={load} />
    {#if events.length}<p class="tiny hint">Click an event in the inbox to see it in the week.</p>{/if}
  </aside>
{/if}
</div>

{#if open}
  <EventSheet eventKey={open} onclose={() => (open = null)} onchanged={load} />
{/if}

<style>
  .dayhead { display: flex; align-items: center; gap: 8px; }
  .later-toggle { align-self: center; }
  .snz { padding: 8px 12px; }
  .page { max-width: 640px; margin: 0 auto; }
  .pick { all: unset; display: block; width: 100%; box-sizing: border-box; text-align: left; cursor: default; }
  button.pick { cursor: pointer; border-radius: 8px; }
  button.pick:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  .card.sel { border-color: var(--accent); box-shadow: 0 0 0 1px var(--accent); }
  .split.on { display: grid; grid-template-columns: minmax(330px, 400px) minmax(0, 1fr); gap: 24px; align-items: start; }
  .split.on .page { max-width: none; margin: 0; padding-bottom: 24px; }
  .weekcol { position: sticky; top: 0; max-height: 100dvh; overflow-y: auto; padding: 22px 2px 16px; box-sizing: border-box; }
  .hint { margin: 8px 4px 0; }
  .head { padding: 24px 4px 10px; display: flex; flex-direction: column; gap: 10px; }
  .head p { margin: 0; }
  .sync { border-radius: 18px; font-size: 12px; color: var(--ink-2); }
  .spin { display: inline-flex; animation: spin 1s linear infinite; }
  @keyframes spin { to { transform: rotate(360deg); } }
  .chips { display: flex; gap: 8px; flex-wrap: wrap; }
  .chips button { height: 32px; padding: 0 14px; border-radius: 16px; border: 1px solid var(--line-strong); background: var(--surface); font-size: 13px; display: inline-flex; align-items: center; gap: 6px; }
  .chips button.on { background: var(--ink); border-color: var(--ink); color: var(--on-ink); }
  .list { display: flex; flex-direction: column; gap: 8px; }
  .eyebrow { padding: 10px 4px 0; }
  .title { font-size: 16px; font-weight: 600; }
  .tiny { font-size: 12px; color: var(--ink-3); gap: 4px; }
  .conflict { color: var(--warn-ink); margin-top: 2px; }
  .empty { text-align: center; padding: 48px 16px; color: var(--ink-2); }
  @media (max-width: 380px) { .row :global(.btn) { padding: 0 10px; } }
</style>
