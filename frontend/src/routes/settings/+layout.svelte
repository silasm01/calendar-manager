<script lang="ts">
  import { onMount } from 'svelte';
  import { afterNavigate } from '$app/navigation';
  import SettingsNav from '$lib/SettingsNav.svelte';
  import { nav } from '$lib/nav.svelte';
  import { loadInfo } from '$lib/settingsInfo.svelte';
  let { children } = $props();
  onMount(loadInfo);
  // Come back to the hub: show fresh status lines.
  afterNavigate((n) => { if (n.from && n.to?.url.pathname === '/settings') void loadInfo(); });
</script>

{#if nav.wide}
  <div class="two">
    <aside class="side">
      <header class="pagehead"><h1><a href="/settings">Settings</a></h1></header>
      <SettingsNav />
    </aside>
    <div class="content">{@render children()}</div>
  </div>
{:else}
  <div class="one">{@render children()}</div>
{/if}

<style>
  .one { max-width: 640px; margin: 0 auto; }
  .two { display: grid; grid-template-columns: minmax(260px, 320px) minmax(0, 1fr); gap: 28px; align-items: start; }
  .side { position: sticky; top: 0; padding-bottom: 24px; }
  .side h1 a { color: inherit; text-decoration: none; }
  .content { max-width: 760px; min-width: 0; }
</style>
