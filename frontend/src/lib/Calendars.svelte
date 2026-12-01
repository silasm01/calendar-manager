<script lang="ts">
  import { onMount } from 'svelte';
  import { api, type Catalog, type PluginInfo, type SourceSetup, type TargetSetup } from './api';
  import { ago } from './format';
  import { loadSources, toast } from './state.svelte';
  import PluginForm from './PluginForm.svelte';
  import Sheet from './Sheet.svelte';
  import Routes, { type RouteState } from './Routes.svelte';

  let { onchange }: { onchange?: () => void } = $props();

  let catalog = $state<Catalog | null>(null);
  let sources = $state<SourceSetup[]>([]);
  let targets = $state<TargetSetup[]>([]);
  let rt = $state<RouteState | null>(null);   // routes: which calendar sends copies to which

  type Edit = { what: 'source' | 'target'; isNew: boolean; data: Record<string, any> };
  let edit = $state<Edit | null>(null);
  let sheet: Sheet | undefined = $state();
  let busy = $state(false);
  let tested = $state<{ ok: boolean; text: string } | null>(null);
  let confirmDelete = $state(false);

  async function load() {
    [catalog, sources, targets, rt] = await Promise.all([
      api<Catalog>('/api/catalog'), api<SourceSetup[]>('/api/config/sources'), api<TargetSetup[]>('/api/config/targets'),
      api<RouteState>('/api/routes')]);
  }
  onMount(load);

  const kinds = $derived(edit ? (edit.what === 'source' ? catalog?.sources : catalog?.targets) ?? [] : []);
  const info = $derived<PluginInfo | undefined>(kinds.find((k) => k.kind === edit?.data.kind));
  const label = (what: 'source' | 'target', kind: string) =>
    (what === 'source' ? catalog?.sources : catalog?.targets)?.find((k) => k.kind === kind)?.label ?? kind;

  const MODE = { ask: 'Ask me', always: 'Always' } as const;
  const SHOWS = { busy: 'Busy', title: 'Title', full: 'Full details' } as const;
  const routesOf = (key: string) => (rt?.routes ?? []).filter((r) => r.source_key === key && r.enabled)
    .map((r) => ({ ...r, name: rt?.targets.find((t) => t.key === r.target_key)?.name ?? r.target_key }));

  const COLORS = ['#0B7A84', '#7444C0', '#C2571A', '#2457D6', '#1F8A5B', '#B3261E', '#8A6D00', '#5C616A'];

  function slug(name: string) {
    return name.toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '').replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 40);
  }

  function openNew(what: 'source' | 'target') {
    const first = (what === 'source' ? catalog?.sources : catalog?.targets)?.[0]?.kind ?? '';
    const data = what === 'source'
      ? { key: '', name: '', kind: first, color: COLORS[sources.length % COLORS.length], enabled: true, protect: false, options: {} }
      : { key: '', name: '', kind: first, allow_writes: false, options: {} };
    tested = null; confirmDelete = false;
    edit = { what, isNew: true, data };
  }

  function openEdit(what: 'source' | 'target', row: SourceSetup | TargetSetup) {
    tested = null; confirmDelete = false;
    edit = { what, isNew: false, data: JSON.parse(JSON.stringify(row)) };
  }

  function body() {
    const d = edit!.data;
    if (edit!.isNew && !d.key) d.key = slug(d.name);
    return d;
  }

  async function test() {
    busy = true; tested = null;
    try {
      if (edit!.what === 'source') {
        const r = await api<{ ok: boolean; error?: string; count?: number; days?: number; first?: { title: string; start: string }[] }>(
          '/api/config/sources/test', { method: 'POST', body: body() });
        tested = r.ok
          ? { ok: true, text: `OK: ${r.count} events in the next ${r.days} days` + (r.first?.length ? ` (first: ${r.first[0].title || 'no title'})` : '') }
          : { ok: false, text: r.error ?? 'failed' };
      } else {
        const r = await api<{ ok: boolean; result: string }>('/api/config/targets/test', { method: 'POST', body: body() });
        tested = { ok: r.ok, text: r.result };
      }
    } catch (e) {
      tested = { ok: false, text: (e as Error).message };
    } finally {
      busy = false;
    }
  }

  async function save() {
    busy = true;
    try {
      const d = body();
      const base = edit!.what === 'source' ? '/api/config/sources' : '/api/config/targets';
      await api(edit!.isNew ? base : `${base}/${encodeURIComponent(d.key)}`, { method: edit!.isNew ? 'POST' : 'PUT', body: d });
      toast(edit!.isNew ? 'Added' : 'Saved');
      sheet?.close();
      await Promise.all([load(), loadSources()]);
      onchange?.();
    } catch (e) {
      toast((e as Error).message, 'error');
    } finally {
      busy = false;
    }
  }

  async function remove() {
    if (!confirmDelete) { confirmDelete = true; return; }
    busy = true;
    try {
      const d = edit!.data;
      const base = edit!.what === 'source' ? '/api/config/sources' : '/api/config/targets';
      const r = await api<{ copies_removed: number }>(`${base}/${encodeURIComponent(d.key)}`, { method: 'DELETE' });
      toast(r.copies_removed ? `Deleted. ${r.copies_removed} copies are removed from the calendars.` : 'Deleted');
      sheet?.close();
      await Promise.all([load(), loadSources()]);
      onchange?.();
    } catch (e) {
      toast((e as Error).message, 'error');
    } finally {
      busy = false;
    }
  }
</script>

<div class="group">
  <div class="between"><div class="eyebrow">Read from</div><button class="btn small" onclick={() => openNew('source')}>Add source</button></div>
  {#each sources as s (s.key)}
    <button class="item" onclick={() => openEdit('source', s)}>
      <span class="dot" style="background: {s.color}"></span>
      <span class="grow">
        <span class="row"><strong>{s.name}</strong><span class="tiny">{label('source', s.kind)}</span>
          {#if s.protect}<span class="pill">protected</span>{/if}{#if !s.enabled}<span class="pill">off</span>{/if}</span>
        {#if s.error}<span class="small err">{s.error}</span>
        {:else if !s.last_sync}<span class="small muted">Not synced yet</span>
        {:else if s.last_sync.ok}<span class="small muted">OK · {ago(s.last_sync.finished_at ?? s.last_sync.started_at)} · {s.last_sync.seen} events</span>
        {:else}<span class="small err">Failed {ago(s.last_sync.finished_at ?? s.last_sync.started_at)}: {s.last_sync.error}</span>{/if}
        {#each routesOf(s.key) as r (r.target_key)}
          <span class="route small">→ {r.name} · {MODE[r.mode]} · {SHOWS[r.default_privacy]}{r.buffer_before || r.buffer_after ? ' · buffer' : ''}</span>
        {:else}
          <span class="route small muted">Sends no copies</span>
        {/each}
      </span>
      <span class="tiny">Edit</span>
    </button>
  {:else}
    <div class="small muted">No sources yet.</div>
  {/each}
</div>

<div class="group">
  <div class="between"><div class="eyebrow">Write to</div><button class="btn small" onclick={() => openNew('target')}>Add target</button></div>
  {#each targets as t (t.key)}
    <button class="item" onclick={() => openEdit('target', t)}>
      <span class="grow">
        <span class="row"><strong>{t.name}</strong><span class="tiny">{label('target', t.kind)}</span>
          {#if t.live}<span class="pill ok">live</span>{:else if t.allow_writes}<span class="pill dry">dry run</span>{:else}<span class="pill">writes off</span>{/if}</span>
        {#if t.error}<span class="small err">{t.error}</span>{/if}
      </span>
      <span class="tiny">Edit</span>
    </button>
  {:else}
    <div class="small muted">No targets yet.</div>
  {/each}
  {#if catalog?.service_account}
    <p class="tiny">Google service account: <code>{catalog.service_account}</code>. Share a Google calendar with this email to use it.</p>
  {/if}
</div>

{#if edit}
  <Sheet bind:this={sheet} title={edit.isNew ? (edit.what === 'source' ? 'Add source' : 'Add target') : edit.data.name}
    onclose={() => (edit = null)}>
    <label class="field"><span>Type</span>
      <select bind:value={edit.data.kind} onchange={() => { edit!.data.options = {}; tested = null; }}>
        {#each kinds as k}<option value={k.kind}>{k.label}</option>{/each}
      </select>
      {#if info?.description}<span class="help">{info.description}</span>{/if}
    </label>
    <label class="field"><span>Name</span><input bind:value={edit.data.name} maxlength="80" /></label>
    {#if edit.isNew}
      <label class="field"><span>Key</span><input value={edit.data.key || slug(edit.data.name)} maxlength="40"
        oninput={(e) => (edit!.data.key = (e.currentTarget as HTMLInputElement).value)} />
        <span class="help">A short ID (a–z, 0–9, -). You cannot change it later.</span></label>
    {/if}
    {#if info}<PluginForm fields={info.fields} bind:values={edit.data.options} />{/if}
    {#if edit.what === 'source'}
      <div class="field"><span>Colour</span>
        <div class="row wrap">{#each COLORS as c}
          <button class="sw" class:on={edit.data.color === c} style="background: {c}" aria-label="Colour {c}"
            onclick={() => (edit!.data.color = c)}></button>{/each}
          <input type="color" bind:value={edit.data.color} aria-label="Other colour" /></div></div>
      <label class="check"><input type="checkbox" bind:checked={edit.data.protect} /> Protected (for example work shifts)</label>
      <p class="tiny">Its events need no decision, and other events that move onto them are not updated by themselves.</p>
      <label class="check"><input type="checkbox" bind:checked={edit.data.enabled} /> Sync this source</label>
      {#if !edit.isNew}
        <div class="sends">
          <div class="eyebrow">Sends copies to</div>
          <p class="tiny">These changes are saved at once. You do not need to push Save.</p>
          <Routes source={edit.data.key} bind:st={rt} />
        </div>
      {/if}
    {:else}
      <label class="check"><input type="checkbox" bind:checked={edit.data.allow_writes} /> Allow writes</label>
      <p class="tiny">The second write lock. Changes are sent only when this is on and CALMANAGE_WRITE_MODE is live.</p>
    {/if}
    {#if tested}<div class="small" class:err={!tested.ok} class:okc={tested.ok}>{tested.text}</div>{/if}
    {#snippet footer()}
      {#if !edit!.isNew}
        <button class="btn small danger" disabled={busy} onclick={remove}>{confirmDelete ? 'Delete, and remove its copies' : 'Delete'}</button>
        <span class="grow"></span>
      {/if}
      <button class="btn small" disabled={busy} onclick={test}>Test</button>
      <button class="btn primary small" disabled={busy || !edit!.data.name} onclick={save}>{edit!.isNew ? 'Add' : 'Save'}</button>
    {/snippet}
  </Sheet>
{/if}

<style>
  .group { display: flex; flex-direction: column; gap: 6px; }
  .group + .group { border-top: 1px solid var(--line); padding-top: 10px; }
  .item { display: flex; gap: 10px; align-items: center; text-align: left; width: 100%; min-height: 52px; padding: 8px 10px; border: 1px solid var(--line); border-radius: 12px; background: var(--surface); }
  .item:hover { border-color: var(--line-strong); }
  .item .grow { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
  .item .row { flex-wrap: wrap; }
  .wrap { flex-wrap: wrap; }
  .route { color: var(--ink-2); }
  .route.muted { color: var(--ink-3); }
  .sends { display: flex; flex-direction: column; gap: 6px; border-top: 1px solid var(--line); padding-top: 12px; margin-top: 4px; }
  .sw { width: 32px; height: 32px; border-radius: 16px; border: 2px solid var(--surface); box-shadow: 0 0 0 1px var(--line-strong); }
  .sw.on { box-shadow: 0 0 0 2px var(--ink); }
  p { margin: 0; }
  code { font-size: 12px; background: var(--subtle); padding: 1px 4px; border-radius: 4px; word-break: break-all; }
</style>
