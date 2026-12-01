<script lang="ts">
  import { onMount } from 'svelte';
  import { api, emptyConditions, type Conditions, type Preview, type Privacy, type Rule, type RuleAction } from './api';
  import { when } from './format';
  import Icon from './Icon.svelte';
  import { savedMessage, store, toast } from './state.svelte';

  let { rule, draft, onclose, onsaved }: {
    rule: Rule | null;                       // null = new rule
    draft?: { name: string; conditions: Partial<Conditions> } | null;
    onclose: () => void;
    onsaved: () => void;
  } = $props();

  let dialog: HTMLDialogElement;
  let name = $state('');
  let enabled = $state(true);
  let c = $state<Conditions>(emptyConditions());
  let action = $state<RuleAction>('share');
  let privacy = $state<Privacy | 'default'>('default');
  let before = $state<number | null>(null);
  let after = $state<number | null>(null);
  let applyNow = $state(true);
  let titleAny = $state('');
  let titleNone = $state('');
  let preview = $state<Preview | null>(null);
  let busy = $state(false);
  let error = $state('');

  onMount(() => {
    if (rule) {
      name = rule.name; enabled = rule.enabled; c = structuredClone($state.snapshot(rule.conditions));
      action = rule.action; privacy = rule.privacy ?? 'default';
      before = rule.buffer_before; after = rule.buffer_after; applyNow = false;
    } else if (draft) {
      name = draft.name; c = { ...emptyConditions(), ...draft.conditions };
    }
    titleAny = c.title_any.join(', ');
    titleNone = c.title_none.join(', ');
    dialog.showModal();
  });

  const words = (s: string) => s.split(',').map((w) => w.trim()).filter(Boolean);
  const days = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];

  function payload() {
    return {
      ...c,
      title_any: words(titleAny),
      title_none: words(titleNone),
      start_after: c.start_after || null,
      end_before: c.end_before || null,
      min_minutes: c.min_minutes === null || (c.min_minutes as unknown) === '' ? null : Number(c.min_minutes),
      max_minutes: c.max_minutes === null || (c.max_minutes as unknown) === '' ? null : Number(c.max_minutes)
    };
  }

  // Live preview, a short time after the last change.
  let timer: ReturnType<typeof setTimeout> | undefined;
  $effect(() => {
    const body = { conditions: payload() };
    clearTimeout(timer);
    timer = setTimeout(async () => {
      try {
        preview = await api<Preview>('/api/rules/preview', { method: 'POST', body });
        error = '';
      } catch (e) {
        preview = null;
        error = (e as Error).message;
      }
    }, 300);
    return () => clearTimeout(timer);
  });

  function toggle<T>(list: T[], v: T): T[] {
    return list.includes(v) ? list.filter((x) => x !== v) : [...list, v];
  }

  async function save() {
    busy = true;
    try {
      const body = {
        name: name.trim() || 'Rule', enabled, conditions: payload(), action,
        privacy: action === 'share' && privacy !== 'default' ? privacy : null,
        buffer_before: action === 'share' ? before : null,
        buffer_after: action === 'share' ? after : null,
        apply_now: applyNow
      };
      const r = await api<Rule & { applied: { shared: number; skipped: number; asked: number } | null }>(
        rule ? `/api/rules/${rule.id}` : '/api/rules', { method: rule ? 'PUT' : 'POST', body });
      const a = r.applied;
      const done = a ? a.shared + a.skipped : 0;
      toast(done ? savedMessage(store.me?.write_mode, `Rule saved, ${done} events decided`) : 'Rule saved');
      onsaved();
      close();
    } catch (e) {
      toast((e as Error).message, 'error');
    } finally {
      busy = false;
    }
  }

  async function remove() {
    if (!rule || !confirm(`Delete the rule "${rule.name}"? Its decisions stay.`)) return;
    await api(`/api/rules/${rule.id}`, { method: 'DELETE' });
    toast('Rule deleted');
    onsaved();
    close();
  }

  function close() {
    dialog?.close();
    onclose();
  }

  const tri = (v: boolean | null, yes: string, no: string) => [
    { v: null, label: 'Any' }, { v: true, label: yes }, { v: false, label: no }
  ] as { v: boolean | null; label: string }[];
</script>

<dialog bind:this={dialog} onclose={onclose} onclick={(e) => e.target === dialog && close()} aria-labelledby="rule-title">
  <section class="sheet">
    <div class="between">
      <h2 id="rule-title">{rule ? 'Edit rule' : 'New rule'}</h2>
      <button class="btn ghost icon" aria-label="Close" onclick={close}><Icon name="close" size={20} /></button>
    </div>

    <label class="field"><span>Name</span><input bind:value={name} maxlength="80" placeholder="For example: Skip birthdays" /></label>

    <div class="group">
      <div class="label">When the event…</div>
      <div class="sub">is in calendar <span class="muted">(none = all)</span></div>
      <div class="chips">
        {#each store.sources.filter((s) => s.enabled) as s}
          <button class:on={c.sources.includes(s.key)} aria-pressed={c.sources.includes(s.key)}
            onclick={() => (c.sources = toggle(c.sources, s.key))}><span class="dot" style="background:{s.color}"></span>{s.name}</button>
        {/each}
      </div>
      <label class="field"><span>title contains one of <span class="muted">(comma between words)</span></span>
        <input bind:value={titleAny} placeholder="for example: vagt, fødselsdag" /></label>
      <label class="field"><span>title contains none of</span><input bind:value={titleNone} placeholder="for example: møde" /></label>

      <div class="tri">
        <span class="sub">all-day</span>
        <div class="seg" role="radiogroup" aria-label="All-day">
          {#each tri(c.all_day, 'Only', 'Never') as o}<button role="radio" aria-checked={c.all_day === o.v} onclick={() => (c.all_day = o.v)}>{o.label}</button>{/each}
        </div>
        <span class="sub">repeats</span>
        <div class="seg" role="radiogroup" aria-label="Repeats">
          {#each tri(c.recurring, 'Only', 'Never') as o}<button role="radio" aria-checked={c.recurring === o.v} onclick={() => (c.recurring = o.v)}>{o.label}</button>{/each}
        </div>
        <span class="sub">free / busy</span>
        <div class="seg" role="radiogroup" aria-label="Free or busy">
          {#each tri(c.free, 'Free', 'Busy') as o}<button role="radio" aria-checked={c.free === o.v} onclick={() => (c.free = o.v)}>{o.label}</button>{/each}
        </div>
      </div>

      <div class="sub">weekday <span class="muted">(none = all)</span></div>
      <div class="chips days">
        {#each days as d, i}
          <button class:on={c.weekdays.includes(i)} aria-pressed={c.weekdays.includes(i)} onclick={() => (c.weekdays = toggle(c.weekdays, i).sort())}>{d}</button>
        {/each}
      </div>
      <div class="two">
        <label class="field"><span>starts at or after</span><input type="time" bind:value={c.start_after} /></label>
        <label class="field"><span>ends at or before</span><input type="time" bind:value={c.end_before} /></label>
        <label class="field"><span>at least (min)</span><input type="number" min="0" bind:value={c.min_minutes} /></label>
        <label class="field"><span>at most (min)</span><input type="number" min="0" bind:value={c.max_minutes} /></label>
      </div>
    </div>

    <div class="group">
      <div class="label">…then</div>
      <div class="segmented" role="radiogroup" aria-label="Action">
        <button role="radio" aria-checked={action === 'share'} onclick={() => (action = 'share')}>Share</button>
        <button role="radio" aria-checked={action === 'skip'} onclick={() => (action = 'skip')}>Skip</button>
        <button role="radio" aria-checked={action === 'ask'} onclick={() => (action = 'ask')}>Ask me</button>
      </div>
      {#if action === 'share'}
        <div class="seg four" role="radiogroup" aria-label="Privacy">
          {#each [['default', 'Default'], ['busy', 'Busy'], ['title', 'Title'], ['full', 'Full']] as [v, l]}
            <button role="radio" aria-checked={privacy === v} onclick={() => (privacy = v as Privacy | 'default')}>{l}</button>
          {/each}
        </div>
        <div class="two">
          <label class="field"><span>buffer before (min)</span><input type="number" min="0" max="720" bind:value={before} placeholder="default" /></label>
          <label class="field"><span>buffer after (min)</span><input type="number" min="0" max="720" bind:value={after} placeholder="default" /></label>
        </div>
      {:else if action === 'ask'}
        <p class="small muted">The event stays in the inbox, and later rules do not decide it. Put this rule above a broader rule to make an exception.</p>
      {/if}
    </div>

    <div class="group preview">
      {#if error}
        <div class="small err">{error}</div>
      {:else if preview}
        <div class="label">Matches {preview.count} {preview.count === 1 ? 'event' : 'events'} in the next 90 days
          {#if preview.open !== preview.count}<span class="muted">({preview.open} still undecided)</span>{/if}</div>
        {#each preview.events.slice(0, 5) as e (e.key)}
          <div class="pv small"><span class="dot" style="background: {store.sources.find((s) => s.key === e.source)?.color}"></span>
            <span class="grow">{e.title || '(no title)'} · <span class="muted">{when(e)}</span></span>
            <span class="pill">{e.would_decide ? 'undecided' : e.state}</span></div>
        {/each}
        {#if preview.count > 5}<div class="tiny">and {preview.count - 5} more</div>{/if}
      {:else}
        <div class="small muted">Checking…</div>
      {/if}
    </div>

    <label class="check"><input type="checkbox" bind:checked={enabled} /> Rule is on</label>
    <label class="check"><input type="checkbox" bind:checked={applyNow} /> Also decide the events that are already in the inbox</label>

    <div class="row">
      {#if rule}<button class="btn" onclick={remove}>Delete</button>{/if}
      <button class="btn primary grow" disabled={busy} onclick={save}>Save rule</button>
    </div>
  </section>
</dialog>

<style>
  dialog { border: none; padding: 0; margin: auto 0 0; width: 100%; max-width: 100%; max-height: 94dvh; background: transparent; }
  dialog::backdrop { background: var(--scrim); }
  .sheet { background: var(--surface); border-radius: 24px 24px 0 0; padding: 16px 20px calc(20px + env(safe-area-inset-bottom)); display: flex; flex-direction: column; gap: 14px; max-height: 94dvh; overflow: auto; }
  .icon { width: 44px; padding: 0; margin: -8px -12px -8px 0; }
  .group { display: flex; flex-direction: column; gap: 8px; }
  .label { font-size: 14px; font-weight: 600; }
  .sub { font-size: 13px; color: var(--ink-2); }
  .field { display: flex; flex-direction: column; gap: 4px; font-size: 13px; color: var(--ink-2); }
  .field input { height: 44px; border: 1px solid var(--line-strong); border-radius: 10px; padding: 0 12px; background: var(--field); color: var(--ink); font-size: 15px; }
  .chips { display: flex; gap: 6px; flex-wrap: wrap; }
  .chips button { height: 36px; padding: 0 12px; border-radius: 18px; border: 1px solid var(--line-strong); background: var(--field); font-size: 13px; display: inline-flex; align-items: center; gap: 6px; }
  .chips button.on { background: var(--ink); color: var(--on-ink); border-color: var(--ink); }
  .days button { min-width: 44px; justify-content: center; }
  .tri { display: grid; grid-template-columns: auto 1fr; gap: 6px 12px; align-items: center; }
  .seg { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 3px; background: var(--subtle); border-radius: 10px; padding: 3px; }
  .seg.four { grid-template-columns: repeat(4, minmax(0, 1fr)); }
  .seg button { height: 36px; border: none; border-radius: 8px; background: transparent; font-size: 13px; color: var(--ink-2); }
  .seg button[aria-checked='true'] { background: var(--surface); color: var(--ink); font-weight: 600; box-shadow: var(--shadow); }
  .two { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
  .preview { background: var(--subtle); border-radius: 12px; padding: 12px; }
  .pv { display: flex; gap: 8px; align-items: center; }
  .tiny { font-size: 12px; color: var(--ink-3); }
  .err { color: var(--bad); }
  .check { display: flex; gap: 10px; align-items: center; min-height: 40px; font-size: 14px; }
  .check input { width: 20px; height: 20px; accent-color: var(--accent); }
  p { margin: 0; }
  @media (min-width: 700px) {
    dialog { margin: auto; max-width: 560px; }
    .sheet { border-radius: 20px; }
  }
</style>
