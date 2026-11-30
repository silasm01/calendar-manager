<script lang="ts">
  import { onMount } from 'svelte';
  import { page } from '$app/state';
  import { goto } from '$app/navigation';
  import { api, ek, type Conditions, type EventDetail, type Rule, type RuleLogEntry } from '$lib/api';
  import { ago } from '$lib/format';
  import RuleEditor from '$lib/RuleEditor.svelte';
  import Suggestions from '$lib/Suggestions.svelte';
  import { savedMessage, store, toast } from '$lib/state.svelte';

  let list = $state<Rule[]>([]);
  let logs = $state<RuleLogEntry[]>([]);
  let editing = $state<Rule | null | undefined>(undefined); // undefined = closed, null = new
  let draft = $state<{ name: string; conditions: Partial<Conditions> } | null>(null);

  async function load() {
    try {
      [list, logs] = await Promise.all([api<Rule[]>('/api/rules'), api<RuleLogEntry[]>('/api/rule-log?limit=30')]);
    } catch (e) {
      toast((e as Error).message, 'error');
    }
  }

  onMount(async () => {
    await load();
    // "Make a rule from this" in the event sheet opens /rules?from=<event key>
    const from = page.url.searchParams.get('from');
    if (from) {
      try {
        const ev = await api<EventDetail>(`/api/events/${ek(from)}`);
        draft = { name: ev.title || 'New rule', conditions: { sources: [ev.source], title_any: ev.title ? [ev.title] : [] } };
        editing = null;
      } catch { /* the event is gone; open nothing */ }
      await goto('/rules', { replaceState: true, keepFocus: true, noScroll: true });
    }
  });

  async function toggle(r: Rule) {
    try {
      await api(`/api/rules/${r.id}`, { method: 'PUT', body: { name: r.name, enabled: !r.enabled, conditions: r.conditions,
        action: r.action, privacy: r.privacy, buffer_before: r.buffer_before, buffer_after: r.buffer_after } });
      await load();
    } catch (e) {
      toast((e as Error).message, 'error');
    }
  }

  async function move(r: Rule, direction: 'up' | 'down') {
    await api(`/api/rules/${r.id}/move`, { method: 'POST', body: { direction } });
    await load();
  }

  async function undo(h: RuleLogEntry) {
    try {
      const r = await api<{ write_mode: string }>(`/api/rule-log/${h.id}/undo`, { method: 'POST' });
      toast(savedMessage(r.write_mode, 'Undone: the event is back in the inbox'));
      await load();
    } catch (e) {
      toast((e as Error).message, 'error');
    }
  }

  const actionText = (r: Rule) => {
    if (r.action === 'skip') return 'Skip';
    if (r.action === 'ask') return 'Ask me';
    const p = r.privacy ? { busy: 'as busy', title: 'with title', full: 'with details' }[r.privacy] : '';
    const b = r.buffer_before || r.buffer_after ? `, ${r.buffer_before ?? 0}/${r.buffer_after ?? 0} min` : '';
    return `Share ${p}${b}`.trim();
  };
  const verb = { share: 'Shared', skip: 'Skipped', ask: 'Kept in inbox:' } as const;
</script>

<svelte:head><title>Rules · CalManage</title></svelte:head>

<div class="page">
  <header class="between head">
    <h1>Rules</h1>
    <button class="btn primary small" onclick={() => { draft = null; editing = null; }}>+ New rule</button>
  </header>
  <p class="small muted">Rules run first, top to bottom. The first rule that matches decides. If no rule matches, the event goes to the inbox.</p>
  {#if store.me?.modules?.some((m) => m.key === 'suggestions')}<Suggestions onmade={load} />{/if}

  {#each list as r, i (r.id)}
    <article class="card rule" class:off={!r.enabled}>
      <div class="between">
        <button class="name" onclick={() => (editing = r)}>
          <span class="tiny">{i + 1} · {r.hits} {r.hits === 1 ? 'decision' : 'decisions'}</span>
          <span class="title">{r.name}</span>
          <span class="small muted">{r.summary} → <strong class="act">{actionText(r)}</strong></span>
        </button>
        <label class="switch"><span class="sr-only">Rule {r.name} on</span>
          <input type="checkbox" checked={r.enabled} onchange={() => toggle(r)} /></label>
      </div>
      <div class="row">
        <button class="btn small" disabled={i === 0} aria-label="Move up" onclick={() => move(r, 'up')}>↑</button>
        <button class="btn small" disabled={i === list.length - 1} aria-label="Move down" onclick={() => move(r, 'down')}>↓</button>
        <span class="grow"></span>
        <button class="btn small" onclick={() => (editing = r)}>Edit</button>
      </div>
    </article>
  {:else}
    <div class="card empty">
      <p>No rules yet. A rule can, for example, skip all-day events from Family, or share "vagt" events as busy.</p>
      <p class="small muted">Tip: open an event and press "Make a rule from this".</p>
    </div>
  {/each}

  <div class="card dashed"><span class="tiny">No match</span><strong>Inbox (and later a push notification)</strong></div>

  <div class="eyebrow">Log</div>
  <div class="card log">
    {#each logs as h (h.id)}
      <div class="entry" class:undone={h.undone_at}>
        <div class="grow">
          <div class="small">{verb[h.action]} "{h.event_title || '(no title)'}"</div>
          <div class="tiny">{h.rule_name} · {ago(h.created_at)}{h.undone_at ? ' · undone' : ''}</div>
        </div>
        {#if !h.undone_at && h.action !== 'ask'}
          <button class="btn ghost small undo" onclick={() => undo(h)}>Undo</button>
        {/if}
      </div>
    {:else}
      <div class="small muted">No rule decisions yet.</div>
    {/each}
  </div>
  {#if store.me?.write_mode !== 'live'}<p class="tiny">Dry run: rules make planned writes only.</p>{/if}
</div>

{#if editing !== undefined}
  <RuleEditor rule={editing} {draft} onclose={() => (editing = undefined)} onsaved={load} />
{/if}

<style>
  .page { max-width: 640px; margin: 0 auto; padding-top: 24px; display: flex; flex-direction: column; gap: 10px; }
  .head { padding-bottom: 2px; }
  p { margin: 0; }
  .rule.off { opacity: 0.6; }
  .name { all: unset; cursor: pointer; display: flex; flex-direction: column; gap: 4px; flex: 1; min-width: 0; }
  .name:focus-visible { outline: 2px solid var(--accent); border-radius: 6px; }
  .title { font-size: 15px; font-weight: 600; }
  .act { color: var(--ink); }
  .tiny { font-size: 12px; color: var(--ink-3); }
  .switch { min-width: 44px; min-height: 44px; display: flex; align-items: center; justify-content: flex-end; }
  .switch input { width: 22px; height: 22px; accent-color: var(--accent); }
  .dashed { background: transparent; border-style: dashed; gap: 2px; }
  .eyebrow { padding: 10px 4px 0; }
  .log { gap: 0; padding: 4px 6px 4px 14px; }
  .entry { display: flex; align-items: center; gap: 8px; padding: 8px 0; border-bottom: 1px solid var(--line); }
  .entry:last-child { border-bottom: none; }
  .entry.undone { opacity: 0.6; }
  .undo { color: var(--accent); font-weight: 600; }
  .empty { gap: 6px; }
</style>
