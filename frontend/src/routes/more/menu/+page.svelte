<script lang="ts">
  import Icon from '$lib/Icon.svelte';
  import { move, pin, rest, tabs, unpin } from '$lib/nav.svelte';
  const inMenu = $derived(tabs());
  const inMore = $derived(rest());
</script>

<svelte:head><title>Menu · CalManage</title></svelte:head>

<div class="page">
  <header class="pagehead">
    <a class="backlink" href="/more"><Icon name="left" size={18} />More</a>
    <h1>Menu</h1>
    <p class="small muted">Put as many pages in the menu as you like. All other pages are in More.
      The order from top to bottom is the order from left to right. With more than five tabs, the menu scrolls to the side.</p>
  </header>

  <div class="listhead">In the menu · {inMenu.length}</div>
  <div class="listcard">
    {#each inMenu as t, i (t.href)}
      <div class="li">
        <span class="lic"><Icon name={t.icon} size={20} /></span>
        <span class="lt"><b>{t.label}</b>{#if t.href === '/'}<small>Always first</small>{/if}</span>
        {#if t.href !== '/'}
          <button class="btn small icon" aria-label="Move {t.label} up" disabled={i <= 1} onclick={() => move(t.href, -1)}><Icon name="up" size={18} /></button>
          <button class="btn small icon" aria-label="Move {t.label} down" disabled={i === inMenu.length - 1} onclick={() => move(t.href, 1)}><Icon name="down" size={18} /></button>
          <button class="btn small icon" aria-label="Remove {t.label} from the menu" onclick={() => unpin(t.href)}><Icon name="minus" size={18} /></button>
        {/if}
      </div>
    {/each}
  </div>

  <div class="listhead">In More · {inMore.length}</div>
  <div class="listcard">
    {#each inMore as t (t.href)}
      <div class="li">
        <span class="lic"><Icon name={t.icon} size={20} /></span>
        <span class="lt"><b>{t.label}</b><small>{t.desc}</small></span>
        <button class="btn small icon" aria-label="Add {t.label} to the menu" onclick={() => pin(t.href)}><Icon name="plus" size={18} /></button>
      </div>
    {:else}
      <div class="li"><span class="lt"><small>All pages are in the menu.</small></span></div>
    {/each}
  </div>
  <p class="tiny">More and Settings are always at the end. The menu is kept on this device, so your phone and your computer can be different.
    Pages of modules that are off do not show.</p>
</div>

<style>
  .page { max-width: 640px; margin: 0 auto; }
  .pagehead p { margin: 6px 0 0; }
  .icon { width: 40px; padding: 0; justify-content: center; }
  .tiny { font-size: 12px; color: var(--ink-3); margin: 10px 4px 0; }
</style>
