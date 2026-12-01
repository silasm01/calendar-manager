<script lang="ts">
  import { onMount } from 'svelte';
  import { api, ApiError } from '$lib/api';
  import Icon from '$lib/Icon.svelte';
  import Sheet from '$lib/Sheet.svelte';
  import { store, toast } from '$lib/state.svelte';

  type Bonus = { name: string; days: number[]; start: string; end: string; per_hour: number };
  type BreakRule = { min_shift_minutes: number; unpaid_minutes: number };
  type PaySettings = { sources: string[]; hourly_rate: number; currency: string; period_start_day: number;
    breaks: BreakRule[]; bonuses: Bonus[] };
  type Shift = { key: string; title: string; start: string; end: string; done: boolean; minutes: number;
    break: number; paid: number; base: number; pay: number; bonuses: { name: string; minutes: number; amount: number }[] };
  type Summary = {
    period: { start: string; end: string; prev: string; next: string };
    sources: string[]; currency: string; rate: number; shifts: Shift[];
    totals: { minutes: number; break: number; paid: number; base: number; pay: number; done_pay: number; done_paid: number; count: number };
    bonuses: { name: string; minutes: number; amount: number }[];
    history: { start: string; end: string; paid_hours: number; pay: number }[];
  };

  let day = $state<string | null>(null);
  let sm = $state<Summary | null>(null);
  let off = $state(false);
  let setup = $state<{ settings: PaySettings; sources: { key: string; name: string; protect: boolean }[] } | null>(null);
  let editing = $state<PaySettings | null>(null);
  let sheet: Sheet | undefined = $state();
  let saving = $state(false);

  async function load() {
    try {
      sm = await api<Summary>(`/api/m/hours/summary${day ? `?day=${day}` : ''}`);
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) off = true;
      else toast((e as Error).message, 'error');
    }
  }
  onMount(load);

  const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
  const nf = new Intl.NumberFormat('en-GB', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const money = (v: number) => `${nf.format(v)} ${sm?.currency ?? 'kr'}`;
  const hm = (min: number) => { const m = Math.round(min); return `${Math.floor(m / 60)}:${String(m % 60).padStart(2, '0')}`; };
  const dfmt = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short' });
  const timeZone = store.me?.timezone;   // the app's time zone, not the browser's
  const dlong = new Intl.DateTimeFormat('en-GB', { weekday: 'short', day: 'numeric', month: 'short', timeZone });
  const tfmt = new Intl.DateTimeFormat('en-GB', { hour: '2-digit', minute: '2-digit', hour12: false, timeZone });
  const pd = (iso: string) => new Date(`${iso}T12:00:00`);
  const label = $derived(sm ? `${dfmt.format(pd(sm.period.start))} – ${dfmt.format(pd(sm.period.end))} ${pd(sm.period.end).getFullYear()}` : '');
  const maxPay = $derived(Math.max(1, ...(sm?.history ?? []).map((h) => (sm!.rate ? h.pay : h.paid_hours))));
  const isNow = $derived(!day);

  function go(to: string | null) { day = to; load(); }

  async function openSettings() {
    setup = await api('/api/m/hours/settings');
    editing = JSON.parse(JSON.stringify(setup!.settings));
  }

  async function saveSettings() {
    saving = true;
    try {
      const e = editing!;
      await api('/api/m/hours/settings', { method: 'PUT', body: {
        ...e, hourly_rate: Number(e.hourly_rate) || 0, period_start_day: Number(e.period_start_day) || 1,
        breaks: e.breaks.map((b) => ({ min_shift_minutes: Math.round(Number(b.min_shift_minutes) || 0), unpaid_minutes: Math.round(Number(b.unpaid_minutes) || 0) })),
        bonuses: e.bonuses.map((b) => ({ ...b, per_hour: Number(b.per_hour) || 0 })) } });
      toast('Saved');
      sheet?.close();
      await load();
    } catch (err) {
      toast((err as Error).message, 'error');
    } finally {
      saving = false;
    }
  }

  function toggleDay(b: Bonus, d: number) {
    b.days = b.days.includes(d) ? b.days.filter((x) => x !== d) : [...b.days, d].sort();
  }
  function toggleSource(k: string) {
    const e = editing!;
    e.sources = e.sources.includes(k) ? e.sources.filter((x) => x !== k) : [...e.sources, k];
  }
</script>

<svelte:head><title>Hours · CalManage</title></svelte:head>

<div class="page">
  <div class="between head">
    <h1>Hours</h1>
    {#if !off}<button class="btn small" onclick={openSettings}>Pay settings</button>{/if}
  </div>

  {#if off}
    <section class="card"><p class="small">The Work hours & pay module is off. Turn it on in <a href="/settings/modules">Settings → Modules</a>.</p></section>
  {:else if sm}
    <div class="between nav">
      <button class="btn small" aria-label="Previous period" onclick={() => go(sm!.period.prev)}><Icon name="left" size={18} /></button>
      <div class="center"><div class="plabel">{label}</div>
        {#if !isNow}<button class="link small" onclick={() => go(null)}>This period</button>{/if}</div>
      <button class="btn small" aria-label="Next period" onclick={() => go(sm!.period.next)}><Icon name="right" size={18} /></button>
    </div>

    {#if !sm.sources.length}
      <div class="banner"><Icon name="warn" size={16} /><span>No work calendar chosen. Open Pay settings, or mark your work source as protected.</span></div>
    {/if}

    <section class="card total">
      {#if sm.rate}
        <div class="eyebrow">Estimated pay before tax</div>
        <div class="big">{money(sm.totals.pay)}</div>
        <div class="small muted">Worked so far: {money(sm.totals.done_pay)} · Planned: {money(sm.totals.pay - sm.totals.done_pay)}</div>
      {:else}
        <div class="eyebrow">Paid hours</div>
        <div class="big">{hm(sm.totals.paid)}</div>
        <div class="small muted">Set your hourly rate in Pay settings to see the pay.</div>
      {/if}
      <div class="stats">
        <div><div class="num">{sm.totals.count}</div><div class="tiny">shifts</div></div>
        <div><div class="num">{hm(sm.totals.paid)}</div><div class="tiny">paid hours</div></div>
        <div><div class="num">{hm(sm.totals.break)}</div><div class="tiny">unpaid breaks</div></div>
      </div>
    </section>

    {#if sm.rate}
      <section class="card">
        <h3>Breakdown</h3>
        <div class="line"><span>Base · {hm(sm.totals.paid)} × {money(sm.rate)}</span><span>{money(sm.totals.base)}</span></div>
        {#each sm.bonuses as b (b.name)}
          <div class="line"><span>{b.name} · {hm(b.minutes)}</span><span>{money(b.amount)}</span></div>
        {/each}
        <div class="line sum"><span>Total</span><span>{money(sm.totals.pay)}</span></div>
      </section>
    {/if}

    {#if sm.history.some((h) => h.paid_hours > 0)}
      <section class="card">
        <h3>Last 6 periods</h3>
        <div class="bars" role="img" aria-label="Pay per period">
          {#each sm.history as h (h.start)}
            {@const v = sm.rate ? h.pay : h.paid_hours}
            <div class="bar" title="{dfmt.format(pd(h.start))}: {sm.rate ? money(h.pay) : `${h.paid_hours} h`}">
              <span class="val tiny">{sm.rate ? Math.round(h.pay).toLocaleString('en-GB') : h.paid_hours}</span>
              <span class="fill" class:cur={h.start === sm.period.start} style="height: {Math.max(2, (v / maxPay) * 100)}%"></span>
              <span class="tiny">{dfmt.format(pd(h.start)).split(' ')[1]}</span>
            </div>
          {/each}
        </div>
      </section>
    {/if}

    <section class="card">
      <h3>Shifts</h3>
      {#each sm.shifts as s (s.key)}
        <div class="shift" class:planned={!s.done}>
          <div class="grow">
            <div class="small"><strong>{dlong.format(new Date(s.start))}</strong> · {tfmt.format(new Date(s.start))}–{tfmt.format(new Date(s.end))}
              {#if !s.done}<span class="pill">planned</span>{/if}</div>
            <div class="tiny">{[`${hm(s.paid)} paid`, s.break ? `${hm(s.break)} break` : '', ...s.bonuses.map((b) => `${b.name} ${hm(b.minutes)}`)].filter(Boolean).join(' · ')}</div>
          </div>
          {#if sm.rate}<div class="small amt">{money(s.pay)}</div>{/if}
        </div>
      {:else}
        <p class="small muted">No shifts in this period.</p>
      {/each}
    </section>
    <p class="tiny">Estimates. The unpaid break is taken from bonus time and other time in the same proportion. Bonuses that overlap are added together.</p>
  {/if}
</div>

{#if editing && setup}
  <Sheet bind:this={sheet} title="Pay settings" onclose={() => (editing = null)}>
    <div class="field"><span>Work calendars</span>
      <div class="chips">{#each setup.sources as s (s.key)}
        <button class:on={editing.sources.includes(s.key)} onclick={() => toggleSource(s.key)}>{s.name}</button>{/each}</div>
      <span class="help">None chosen: the protected sources ({setup.sources.filter((s) => s.protect).map((s) => s.name).join(', ') || 'none'}).</span></div>
    <div class="two">
      <label class="field"><span>Hourly rate</span><input type="number" min="0" step="0.01" inputmode="decimal" bind:value={editing.hourly_rate} /></label>
      <label class="field"><span>Currency</span><input bind:value={editing.currency} maxlength="8" /></label>
    </div>
    <label class="field"><span>A pay period starts on day</span><input type="number" min="1" max="28" bind:value={editing.period_start_day} />
      <span class="help">1 = calendar month. 20 = from the 20th to the 19th.</span></label>

    <div class="group">
      <div class="between"><div class="label">Unpaid breaks</div>
        <button class="btn small" onclick={() => editing!.breaks.push({ min_shift_minutes: 360, unpaid_minutes: 30 })}>Add</button></div>
      {#each editing.breaks as b, i}
        <div class="rowform">
          <label class="field"><span>Shift of at least (min)</span><input type="number" min="0" bind:value={b.min_shift_minutes} /></label>
          <label class="field"><span>Unpaid (min)</span><input type="number" min="0" bind:value={b.unpaid_minutes} /></label>
          <button class="btn ghost small danger" aria-label="Remove" onclick={() => editing!.breaks.splice(i, 1)}><Icon name="close" size={16} /></button>
        </div>
      {:else}<p class="tiny">No unpaid breaks.</p>{/each}
    </div>

    <div class="group">
      <div class="between"><div class="label">Bonuses (extra per hour)</div>
        <button class="btn small" onclick={() => editing!.bonuses.push({ name: 'Evening', days: [0, 1, 2, 3, 4], start: '18:00', end: '24:00', per_hour: 0 })}>Add</button></div>
      {#each editing.bonuses as b, i}
        <div class="bonus">
          <div class="rowform">
            <label class="field"><span>Name</span><input bind:value={b.name} maxlength="40" /></label>
            <label class="field"><span>Extra per hour</span><input type="number" min="0" step="0.01" inputmode="decimal" bind:value={b.per_hour} /></label>
            <button class="btn ghost small danger" aria-label="Remove" onclick={() => editing!.bonuses.splice(i, 1)}><Icon name="close" size={16} /></button>
          </div>
          <div class="chips days">{#each DAYS as d, di}<button class:on={b.days.includes(di)} onclick={() => toggleDay(b, di)}>{d}</button>{/each}</div>
          <div class="two">
            <label class="field"><span>From</span><input type="text" inputmode="numeric" placeholder="18:00" bind:value={b.start} /></label>
            <label class="field"><span>To</span><input type="text" inputmode="numeric" placeholder="24:00" bind:value={b.end} /></label>
          </div>
          <p class="tiny">Use 24:00 for midnight. A "To" before "From" goes past midnight (for example 23:00 to 06:00).</p>
        </div>
      {:else}<p class="tiny">No bonuses.</p>{/each}
    </div>
    {#snippet footer()}
      <button class="btn primary small" disabled={saving} onclick={saveSettings}>Save</button>
    {/snippet}
  </Sheet>
{/if}

<style>
  .page { max-width: 640px; margin: 0 auto; padding-top: 24px; display: flex; flex-direction: column; gap: 12px; }
  h3 { font-size: 16px; }
  p { margin: 0; }
  .nav .center { text-align: center; }
  .plabel { font-family: var(--display); font-weight: 600; font-size: 17px; }
  .link { background: none; border: none; color: var(--accent); padding: 2px; }
  .total { gap: 4px; }
  .big { font-family: var(--display); font-size: 34px; font-weight: 600; letter-spacing: -0.5px; }
  .stats { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; border-top: 1px solid var(--line); padding-top: 10px; margin-top: 6px; }
  .num { font-weight: 600; font-size: 17px; }
  .line { display: flex; justify-content: space-between; gap: 8px; font-size: 14px; padding: 4px 0; border-top: 1px solid var(--line); }
  .line span:last-child { font-variant-numeric: tabular-nums; white-space: nowrap; }
  .line.sum { font-weight: 600; }
  .bars { display: grid; grid-template-columns: repeat(6, 1fr); gap: 8px; height: 140px; align-items: end; }
  .bar { display: flex; flex-direction: column; align-items: center; gap: 4px; height: 100%; justify-content: flex-end; }
  .fill { width: 100%; max-width: 44px; background: var(--soft-bar); border-radius: 6px 6px 2px 2px; }
  .fill.cur { background: var(--accent); }
  .val { white-space: nowrap; }
  .shift { display: flex; gap: 10px; align-items: center; padding: 8px 0; border-top: 1px solid var(--line); }
  .shift.planned { color: var(--ink-2); }
  .amt { font-variant-numeric: tabular-nums; white-space: nowrap; }
  .group { display: flex; flex-direction: column; gap: 8px; border-top: 1px solid var(--line); padding-top: 10px; }
  .label { font-size: 14px; font-weight: 600; }
  .two { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
  .rowform { display: grid; grid-template-columns: 1fr 1fr auto; gap: 8px; align-items: end; }
  .bonus { display: flex; flex-direction: column; gap: 8px; background: var(--subtle); border-radius: 12px; padding: 10px; }
  .chips { display: flex; gap: 6px; flex-wrap: wrap; }
  .chips button { height: 36px; padding: 0 12px; border-radius: 18px; border: 1px solid var(--line-strong); background: var(--field); font-size: 13px; }
  .chips button.on { background: var(--ink); color: var(--on-ink); border-color: var(--ink); }
  .days button { min-width: 44px; }
</style>
