<script lang="ts">
  import '../app.css';
  import { page } from '$app/state';
  import { goto } from '$app/navigation';
  import { onMount } from 'svelte';
  import Icon from '$lib/Icon.svelte';
  import { store, loadMe, loadSources, initTheme } from '$lib/state.svelte';

  let { children } = $props();
  let ready = $state(false);

  // Core tabs, then one tab per menu item of each module that is on.
  const tabs = $derived([
    { href: '/', label: 'Inbox', icon: 'inbox' },
    { href: '/week', label: 'Week', icon: 'week' },
    ...(store.me?.modules ?? []).flatMap((m) => m.nav.map((n) => ({ href: n.path, label: n.label, icon: n.icon }))),
    { href: '/rules', label: 'Rules', icon: 'rules' },
    { href: '/settings', label: 'Settings', icon: 'settings' }
  ]);

  const isLogin = $derived(page.url.pathname === '/login');
  const active = (href: string) => (href === '/' ? page.url.pathname === '/' : page.url.pathname.startsWith(href));

  onMount(() => initTheme());

  onMount(async () => {
    try {
      const me = await loadMe();
      if (!me.logged_in) {
        if (!isLogin) await goto('/login');
      } else {
        await loadSources();
      }
    } finally {
      ready = true;
    }
  });
</script>

{#if ready}
  {#if isLogin}
    {@render children()}
  {:else}
    <div class="shell">
      <header class="top">
        <a class="brand" href="/">CalManage</a>
        <nav class="tabs" aria-label="Main">
          {#each tabs as t}
            <a href={t.href} aria-current={active(t.href) ? 'page' : undefined}>{t.label}</a>
          {/each}
        </nav>
        <span class="grow"></span>
        {#if store.me?.write_mode !== 'live'}
          <span class="pill dry" title="Nothing is sent to any calendar. Planned writes are on the Settings page.">Dry run</span>
        {/if}
      </header>
      <main>{@render children()}</main>
      <nav class="bottom" aria-label="Main" style="grid-template-columns: repeat({tabs.length}, minmax(0, 1fr))">
        {#each tabs as t}
          <a href={t.href} aria-current={active(t.href) ? 'page' : undefined}>
            <Icon name={t.icon} />{t.label}
          </a>
        {/each}
      </nav>
    </div>
  {/if}
{/if}

{#if store.toast}
  <div class="toast" class:error={store.toastKind === 'error'} role="status">{store.toast}</div>
{/if}

<style>
  .shell { min-height: 100dvh; display: flex; flex-direction: column; }
  main { flex: 1; width: 100%; max-width: 1240px; margin: 0 auto; padding: 0 16px calc(96px + env(safe-area-inset-bottom)); }
  .top { display: none; }
  .bottom { position: fixed; left: 0; right: 0; bottom: 0; z-index: 20; background: var(--surface); border-top: 1px solid var(--line); display: grid; padding-bottom: env(safe-area-inset-bottom); }
  .bottom a { height: 64px; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 4px; font-size: 11px; color: var(--ink-3); text-decoration: none; }
  .bottom a[aria-current='page'] { color: var(--accent); font-weight: 600; }
  .toast { position: fixed; left: 50%; transform: translateX(-50%); bottom: calc(80px + env(safe-area-inset-bottom)); z-index: 60; background: var(--ink); color: var(--on-ink); padding: 10px 16px; border-radius: 12px; font-size: 14px; max-width: calc(100vw - 32px); box-shadow: 0 4px 16px rgba(0,0,0,.2); }
  .toast.error { background: var(--bad); }

  @media (min-width: 900px) {
    .top { display: flex; align-items: center; gap: 16px; padding: 12px 24px; background: var(--surface); border-bottom: 1px solid var(--line); position: sticky; top: 0; z-index: 20; }
    .brand { font-family: var(--display); font-size: 20px; font-weight: 600; color: var(--ink); text-decoration: none; margin-right: 8px; }
    .tabs { display: flex; gap: 4px; background: var(--subtle); border-radius: 10px; padding: 3px; }
    .tabs a { height: 34px; padding: 0 14px; border-radius: 8px; display: flex; align-items: center; font-size: 13px; color: var(--ink-2); text-decoration: none; }
    .tabs a[aria-current='page'] { background: var(--surface); color: var(--ink); font-weight: 600; }
    .bottom { display: none; }
    main { padding: 0 24px 48px; }
    .toast { bottom: 24px; }
  }
</style>
