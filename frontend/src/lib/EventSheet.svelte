<script lang="ts">
  import { onMount } from 'svelte';
  import { api, ek, type EventDetail, type Privacy } from './api';
  import { dayKey, longWhen, minutesOfDay, clock } from './format';
  import Icon from './Icon.svelte';
  import HolidayTag from './HolidayTag.svelte';
  import { color, inkFor, savedMessage, sourceName, store, toast } from './state.svelte';

  let { eventKey, onclose, onchanged }: { eventKey: string; onclose: () => void; onchanged: () => void } = $props();

  let ev = $state<EventDetail | null>(null);
  let error = $state('');
  let busy = $state(false);
  let privacy = $state<Privacy>('busy');
  let before = $state(0);
  let after = $state(0);
  let series = $state(false);
  let dialog: HTMLDialogElement;

  const levels: { id: Privacy; label: string }[] = [
    { id: 'busy', label: 'Busy' },
    { id: 'title', label: 'Title only' },
    { id: 'full', label: 'Full details' }
  ];

  onMount(async () => {
    dialog.showModal();
    try {
      ev = await api<EventDetail>(`/api/events/${ek(eventKey)}`);
      const t = ev.targets[0];
      privacy = ev.privacy ?? t?.privacy ?? 'busy';
      before = ev.buffer_before ?? t?.buffer_before ?? 0;
      after = ev.buffer_after ?? t?.buffer_after ?? 0;
    } catch (e) {
      error = (e as Error).message;
    }
  });

  const shownAs = $derived(
    !ev ? '' : privacy === 'busy' ? 'Busy' : privacy === 'title' ? ev.title || 'Busy' : `${ev.title || 'Busy'} + details`
  );
  const blocked = $derived(
    !ev || ev.all_day ? '' : `${clock(minutesOfDay(ev.start) - before)}–${clock(minutesOfDay(ev.end) + after)}`
  );
  const overlaps = $derived(ev ? [...new Set(ev.targets.flatMap((t) => t.overlaps))] : []);
  const step = (v: number, d: number) => Math.max(0, Math.min(120, v + d));

  async function decide(action: 'share' | 'skip') {
    if (!ev) return;
    busy = true;
    try {
      const body = action === 'share' ? { privacy, buffer_before: before, buffer_after: after, series } : { series };
      const r = await api<{ keys: string[]; write_mode: string }>(`/api/events/${ek(ev.key)}/${action}`, { method: 'POST', body });
      const n = r.keys.length > 1 ? ` ${r.keys.length} events` : '';
      toast(savedMessage(r.write_mode, action === 'share' ? `Shared${n}` : `Skipped${n}`));
      onchanged();
      close();
    } catch (e) {
      toast((e as Error).message, 'error');
    } finally {
      busy = false;
    }
  }

  async function later(until: string) {
    if (!ev) return;
    busy = true;
    try {
      await api(`/api/events/${ek(ev.key)}/snooze`, { method: 'POST', body: { until, series } });
      toast(until === 'tomorrow' ? 'Put off until tomorrow' : until === 'next-week' ? 'Put off until next week' : 'Put off for 3 hours');
      onchanged();
      close();
    } catch (e) {
      toast((e as Error).message, 'error');
    } finally {
      busy = false;
    }
  }

  function close() {
    dialog?.close();
    onclose();
  }
</script>

<dialog bind:this={dialog} onclose={onclose} onclick={(e) => e.target === dialog && close()} aria-labelledby="sheet-title">
  <section class="sheet">
    <div class="grab" aria-hidden="true"></div>
    {#if error}
      <p class="muted">{error}</p>
      <button class="btn" onclick={close}>Close</button>
    {:else if !ev}
      <p class="muted">Loading…</p>
    {:else}
      <div class="between">
        <span class="src" style="color: {inkFor(color(ev.source))}"><span class="dot" style="background: {color(ev.source)}"></span>{sourceName(ev.source)} · {ev.state}</span>
        <button class="btn ghost icon" aria-label="Close" onclick={close}><Icon name="close" size={20} /></button>
      </div>
      <div>
        <h2 id="sheet-title">{ev.title || '(no title)'}</h2>
        <div class="muted small" style="margin-top: 4px">{longWhen(ev)}{ev.location ? ` · ${ev.location}` : ''}</div>
        <div style="margin-top: 6px"><HolidayTag day={dayKey(ev)} /></div>
      </div>

      {#if ev.conflict}
        <div class="banner"><Icon name="warn" size={16} /><span>Not updated automatically. {ev.conflict}</span></div>
      {:else if overlaps.length}
        <div class="banner"><Icon name="warn" size={16} /><span>Overlaps {overlaps.join('; ')}</span></div>
      {/if}

      <div class="group">
        <div class="label">What the other calendar shows</div>
        <div class="segmented" role="radiogroup" aria-label="Privacy level">
          {#each levels as lv}
            <button role="radio" aria-checked={privacy === lv.id} onclick={() => (privacy = lv.id)}>{lv.label}</button>
          {/each}
        </div>
        <div class="small muted">Shows as: <strong style="color: var(--ink)">{shownAs}</strong></div>
      </div>

      {#if !ev.all_day}
        <div class="group">
          <div class="label">Buffers</div>
          <div class="steppers">
            <div class="stepper">
              <div><div class="tiny">Before</div><div class="val">{before} min</div></div>
              <div class="row">
                <button aria-label="Less time before" onclick={() => (before = step(before, -5))}>−</button>
                <button aria-label="More time before" onclick={() => (before = step(before, 5))}>+</button>
              </div>
            </div>
            <div class="stepper">
              <div><div class="tiny">After</div><div class="val">{after} min</div></div>
              <div class="row">
                <button aria-label="Less time after" onclick={() => (after = step(after, -5))}>−</button>
                <button aria-label="More time after" onclick={() => (after = step(after, 5))}>+</button>
              </div>
            </div>
          </div>
          <div class="bar" aria-hidden="true">
            <div class="buf" style="flex: {Math.max(before, 0.01) / 30}"></div>
            <div class="core" style="background: {color(ev.source)}">Event</div>
            <div class="buf" style="flex: {Math.max(after, 0.01) / 30}"></div>
          </div>
          <div class="small muted">Blocked time: <strong style="color: var(--ink)">{blocked}</strong></div>
        </div>
      {/if}

      <div class="group">
        <div class="label">Send to</div>
        {#each ev.targets as t}
          <div class="between target">
            <span>{t.name}{t.mode === 'always' ? ' · always' : ''}{t.has_copy ? ' · has a copy' : ''}</span>
            <span class="pill" class:dry={!t.live}>{t.live ? 'live' : 'dry run'}</span>
          </div>
        {:else}
          <div class="small muted">No route from this source. Add one in <a href="/settings/calendars">Settings → Calendars</a>: tap the calendar.</div>
        {/each}
        {#if ev.is_recurring && ev.series_count > 1}
          <label class="check"><input type="checkbox" bind:checked={series} /> Apply to all {ev.series_count} dates in this series</label>
        {/if}
      </div>

      <div class="row actions">
        <button class="btn big" disabled={busy} onclick={() => decide('skip')}>Skip</button>
        <button class="btn primary big grow" disabled={busy || !ev.targets.length} onclick={() => decide('share')}>
          {ev.state === 'shared' ? 'Update copy' : 'Share'}
        </button>
      </div>
      {#if ev.state === 'new' || ev.state === 'changed'}
        <div class="row later"><span class="small muted">Decide later:</span>
          <button class="btn small" disabled={busy} onclick={() => later('3h')}>In 3 hours</button>
          <button class="btn small" disabled={busy} onclick={() => later('tomorrow')}>Tomorrow</button>
          <button class="btn small" disabled={busy} onclick={() => later('next-week')}>Next week</button>
        </div>
      {/if}
      <a class="rule-link small" href="/rules?from={ek(ev.key)}" onclick={() => dialog?.close()}>Make a rule from this</a>
      {#if store.me?.write_mode !== 'live'}
        <p class="tiny center">Dry run: the app saves the decision but sends nothing to the calendars.</p>
      {/if}
    {/if}
  </section>
</dialog>

<style>
  .later { flex-wrap: wrap; justify-content: center; }
  dialog { border: none; padding: 0; margin: auto 0 0; width: 100%; max-width: 100%; max-height: 92dvh; background: transparent; }
  dialog::backdrop { background: var(--scrim); }
  .sheet { background: var(--surface); border-radius: 24px 24px 0 0; padding: 10px 20px calc(20px + env(safe-area-inset-bottom)); display: flex; flex-direction: column; gap: 14px; max-height: 92dvh; overflow: auto; }
  .grab { width: 40px; height: 4px; border-radius: 2px; background: var(--grab); align-self: center; }
  .icon { width: 44px; padding: 0; margin: -8px -12px -8px 0; }
  .group { display: flex; flex-direction: column; gap: 8px; }
  .label { font-size: 13px; font-weight: 600; }
  .steppers { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
  .stepper { border: 1px solid var(--line); border-radius: 12px; padding: 6px 6px 6px 12px; display: flex; align-items: center; justify-content: space-between; }
  .stepper button { width: 38px; height: 44px; border: none; background: var(--subtle); border-radius: 8px; font-size: 18px; }
  .tiny { font-size: 11px; color: var(--ink-3); }
  .val { font-size: 15px; font-weight: 600; }
  .bar { display: flex; height: 24px; border-radius: 6px; overflow: hidden; font-size: 11px; font-weight: 600; }
  .buf { background: repeating-linear-gradient(135deg, var(--buf-a) 0 4px, var(--buf-b) 4px 8px); }
  .core { flex: 8; color: #fff; display: flex; align-items: center; justify-content: center; }
  .target { min-height: 36px; font-size: 14px; }
  .check { display: flex; gap: 10px; align-items: center; min-height: 44px; font-size: 14px; color: var(--ink-2); border-top: 1px solid var(--line); }
  .check input { width: 20px; height: 20px; accent-color: var(--accent); }
  .big { height: 52px; border-radius: 14px; font-size: 15px; }
  .center { text-align: center; margin: -4px 0 0; }
  .rule-link { align-self: center; padding: 8px; min-height: 44px; display: inline-flex; align-items: center; }
  @media (min-width: 700px) {
    dialog { margin: auto; max-width: 480px; }
    .sheet { border-radius: 20px; padding-bottom: 20px; }
    .grab { display: none; }
  }
</style>
