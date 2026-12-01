<script lang="ts">
  import { goto } from '$app/navigation';
  import { api } from '$lib/api';
  import { ago } from '$lib/format';
  import Icon from '$lib/Icon.svelte';
  import SettingsNav from '$lib/SettingsNav.svelte';
  import { nav } from '$lib/nav.svelte';
  import { info } from '$lib/settingsInfo.svelte';
  import { store } from '$lib/state.svelte';

  const lastSync = $derived(store.sources.map((s) => s.last_sync?.finished_at ?? null).filter(Boolean).sort().at(-1) ?? null);
  const lastBackup = $derived(info.backups?.files?.[0]?.created ?? null);
  const problems = $derived(info.problems ?? []);
  const live = $derived(store.me?.write_mode === 'live');

  async function logout() {
    await api('/api/logout', { method: 'POST' });
    await goto('/login');
  }
</script>

<svelte:head><title>Settings · CalManage</title></svelte:head>

{#if !nav.wide}<header class="pagehead"><h1>Settings</h1></header>{:else}<div class="gap"></div>{/if}

<section class="card status" class:bad={problems.length > 0}>
  <div class="between">
    <strong>{info.problems === null ? 'Status' : problems.length ? `${problems.length} ${problems.length === 1 ? 'problem' : 'problems'}` : 'Everything is OK'}</strong>
    <a class="pill" class:ok={live} class:dry={!live} href="/settings/writes">{live ? 'live' : 'dry run'}</a>
  </div>
  {#each problems as pr (pr.key)}
    <a class="prob" href={pr.link}><Icon name="warn" size={16} /><span><b>{pr.title}</b>{pr.detail ? ` · ${pr.detail}` : ''}</span></a>
  {/each}
  <div class="facts">
    <span>Synced {ago(lastSync)}</span>
    <span>{problems.length} {problems.length === 1 ? 'problem' : 'problems'}</span>
    <span>Backup {lastBackup ? ago(lastBackup) : 'none yet'}</span>
  </div>
</section>

{#if !nav.wide}<SettingsNav />{/if}

<div class="listhead">About</div>
<section class="card">
  <div class="between">
    <span class="small muted">Version {store.me?.version} · {store.me?.timezone}</span>
    {#if store.me?.auth !== 'disabled'}<button class="btn small" onclick={logout}>Log out</button>{/if}
  </div>
</section>

<style>
  .gap { height: 18px; }
  .status { gap: 6px; }
  .status.bad { border-color: var(--warn-line); }
  .status .pill { text-decoration: none; }
  .facts { display: flex; flex-wrap: wrap; gap: 4px 16px; font-size: 13px; color: var(--ink-2); }
  .prob { display: flex; gap: 8px; align-items: flex-start; font-size: 13px; color: var(--warn-ink); background: var(--warn-bg);
    border-radius: 10px; padding: 8px 10px; text-decoration: none; }
  .prob b { font-weight: 600; }
</style>
