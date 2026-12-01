<script lang="ts">
  import '../app.css';
  import { page } from '$app/state';
  import { goto } from '$app/navigation';
  import { onMount } from 'svelte';
  import Icon from '$lib/Icon.svelte';
  import { store, loadMe, loadSources, loadWaiting, initTheme } from '$lib/state.svelte';
  import { allItems, initNav, nav, setRail, tabs } from '$lib/nav.svelte';

  let { children } = $props();
  let ready = $state(false);

  const path = $derived(page.url.pathname);
  const isLogin = $derived(path === '/login');
  const under = (href: string) => (href === '/' ? path === '/' : path === href || path.startsWith(href + '/'));

  // Phone: your tabs, then More. More is also "on" for pages that are not tabs.
  const bar = $derived(tabs());
  const onMore = $derived(path.startsWith('/more') || path.startsWith('/settings') || !bar.some((t) => under(t.href)));

  // Wide screen: every page in the rail. With room for both, Inbox and Week are one page.
  const rail = $derived.by(() => {
    const all = allItems();
    if (!nav.split) return all;
    return [{ ...all[0], label: 'Inbox & week' }, ...all.slice(2)];
  });
  const railActive = (href: string) => (href === '/' && nav.split ? path === '/' || path === '/week' : under(href));

  onMount(() => initTheme());
  onMount(() => initNav());

  onMount(() => {
    let timer: ReturnType<typeof setInterval> | undefined;
    (async () => {
      try {
        const me = await loadMe();
        if (!me.logged_in) {
          if (!isLogin) await goto('/login');
        } else {
          await loadSources();
          void loadWaiting();
          timer = setInterval(loadWaiting, 120_000);
        }
      } finally {
        ready = true;
      }
    })();
    return () => clearInterval(timer);
  });

  const badge = (href: string) => (href === '/' && store.waiting ? String(store.waiting > 99 ? '99+' : store.waiting) : '');
  const many = $derived(bar.length > 5);
</script>

{#if ready}
  {#if isLogin}
    {@render children()}
  {:else}
    <div class="shell" class:wide={nav.wide} class:open={nav.railOpen}>
      {#if nav.wide}
        <nav class="rail" aria-label="Main">
          <a class="brand" href="/" aria-label="CalManage, inbox">
            <span class="logo">C</span>{#if nav.railOpen}<span class="name">CalManage</span>{/if}
          </a>
          {#if store.me?.write_mode !== 'live'}
            <a class="pill dry drypill" href="/settings/writes" title="Nothing is sent to any calendar. See the planned writes.">{nav.railOpen ? 'Dry run' : 'Dry'}</a>
          {/if}
          {#each rail as r (r.href)}
            <a href={r.href} class="ri" aria-current={railActive(r.href) ? 'page' : undefined} title={nav.railOpen ? undefined : r.label}>
              <span class="ic"><Icon name={r.icon} size={21} />{#if badge(r.href)}<span class="badge">{badge(r.href)}</span>{/if}</span>
              {#if nav.railOpen}<span>{r.label}</span>{:else}<span class="sr">{r.label}</span>{/if}
            </a>
          {/each}
          <span class="grow"></span>
          <a href="/settings" class="ri" aria-current={under('/settings') ? 'page' : undefined} title={nav.railOpen ? undefined : 'Settings'}>
            <span class="ic"><Icon name="settings" size={21} /></span>{#if nav.railOpen}<span>Settings</span>{:else}<span class="sr">Settings</span>{/if}
          </a>
          <button class="ri" onclick={() => setRail(!nav.railOpen)} aria-expanded={nav.railOpen}
            title={nav.railOpen ? undefined : 'Show the names'}>
            <span class="ic"><Icon name={nav.railOpen ? 'left' : 'right'} size={18} /></span>
            {#if nav.railOpen}<span>Hide the names</span>{:else}<span class="sr">Show the names</span>{/if}
          </button>
        </nav>
      {/if}
      <main class:full={nav.wide && nav.split && path === '/'}>{@render children()}</main>
      {#if !nav.wide}
        <nav class="bottom" aria-label="Main">
          <div class="tabs" class:many style={many ? '' : `grid-template-columns: repeat(${bar.length}, minmax(0, 1fr))`}>
            {#each bar as t (t.href)}
              <a href={t.href} aria-current={under(t.href) ? 'page' : undefined}>
                <span class="ic"><Icon name={t.icon} />{#if badge(t.href)}<span class="badge">{badge(t.href)}</span>{/if}</span>{t.short}
              </a>
            {/each}
          </div>
          <a class="more" href="/more" aria-current={onMore ? 'page' : undefined}><span class="ic"><Icon name="more" /></span>More</a>
        </nav>
      {/if}
    </div>
  {/if}
{/if}

{#if store.toast}
  <div class="toast" class:low={nav.wide} class:error={store.toastKind === 'error'} role="status">{store.toast}</div>
{/if}

<style>
  .shell { min-height: 100dvh; display: flex; flex-direction: column; }
  main { flex: 1; width: 100%; max-width: 1240px; margin: 0 auto; padding: 0 16px calc(96px + env(safe-area-inset-bottom)); box-sizing: border-box; }

  /* Phone: bottom bar */
  .bottom { position: fixed; left: 0; right: 0; bottom: 0; z-index: 20; background: var(--surface); border-top: 1px solid var(--line);
    display: flex; padding-bottom: env(safe-area-inset-bottom); }
  .tabs { flex: 1; min-width: 0; display: grid; }
  .tabs.many { display: flex; overflow-x: auto; scrollbar-width: none; scroll-snap-type: x proximity; }
  .tabs.many::-webkit-scrollbar { display: none; }
  .tabs.many a { flex: 0 0 calc(100% / 4.5); scroll-snap-align: start; }
  .bottom a { height: 64px; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 4px;
    font-size: 11px; color: var(--ink-3); text-decoration: none; white-space: nowrap; }
  .bottom a[aria-current='page'] { color: var(--accent); font-weight: 600; }
  .more { flex: 0 0 72px; border-left: 1px solid var(--line); }
  .ic { position: relative; display: inline-flex; }
  .badge { position: absolute; top: -6px; left: 14px; background: var(--accent); color: var(--on-accent); font-size: 10px; font-weight: 600;
    line-height: 16px; min-width: 16px; padding: 0 4px; border-radius: 8px; text-align: center; box-sizing: border-box; }

  .toast { position: fixed; left: 50%; transform: translateX(-50%); bottom: calc(80px + env(safe-area-inset-bottom)); z-index: 60; background: var(--ink); color: var(--on-ink); padding: 10px 16px; border-radius: 12px; font-size: 14px; max-width: calc(100vw - 32px); box-shadow: 0 4px 16px rgba(0,0,0,.2); }
  .toast.error { background: var(--bad); }

  /* Wide: icon rail */
  .shell.wide { flex-direction: row; }
  .rail { position: sticky; top: 0; height: 100dvh; flex: none; width: 64px; box-sizing: border-box; padding: 14px 10px;
    display: flex; flex-direction: column; gap: 4px; background: var(--surface); border-right: 1px solid var(--line); z-index: 20; overflow-y: auto; }
  .shell.open .rail { width: 220px; }
  .brand { height: 40px; display: flex; align-items: center; gap: 10px; padding: 0 8px; margin-bottom: 6px; text-decoration: none; color: var(--ink); }
  .logo { width: 28px; height: 28px; flex: none; border-radius: 8px; background: var(--accent); color: var(--on-accent); font: 600 14px var(--display);
    display: flex; align-items: center; justify-content: center; }
  .name { font: 600 17px var(--display); }
  .drypill { align-self: center; margin-bottom: 6px; text-decoration: none; }
  .shell.open .drypill { align-self: flex-start; margin-left: 8px; }
  .ri { display: flex; align-items: center; gap: 12px; height: 42px; padding: 0 11px; border-radius: 10px; border: none; background: none;
    font-size: 14px; color: var(--ink-2); text-decoration: none; white-space: nowrap; cursor: pointer; text-align: left; width: 100%; box-sizing: border-box; }
  .ri:hover { background: var(--subtle); }
  .ri[aria-current='page'] { background: var(--dry-bg); color: var(--accent-ink); font-weight: 600; }
  .ri .ic { width: 22px; justify-content: center; flex: none; }
  .ri .badge { left: 12px; }
  .sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; }
  .grow { flex: 1; }
  .shell.wide main { padding: 0 28px 48px; min-width: 0; }
  .shell.wide main.full { max-width: none; }
  .toast.low { bottom: 24px; }
</style>
