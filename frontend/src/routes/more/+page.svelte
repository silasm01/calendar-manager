<script lang="ts">
  import Icon from '$lib/Icon.svelte';
  import { rest } from '$lib/nav.svelte';
  const tools = $derived(rest());
</script>

<svelte:head><title>More · CalManage</title></svelte:head>

<div class="page">
  <header class="pagehead"><h1>More</h1></header>

  {#if tools.length}
    <div class="listhead">Tools</div>
    <nav class="listcard" aria-label="Tools">
      {#each tools as t (t.href)}
        <a class="li" href={t.href}>
          <span class="lic"><Icon name={t.icon} size={20} /></span>
          <span class="lt"><b>{t.label}</b><small>{t.desc}</small></span>
          <span class="chev"><Icon name="right" size={18} /></span>
        </a>
      {/each}
    </nav>
  {/if}

  <div class="listhead">App</div>
  <nav class="listcard" aria-label="App">
    <a class="li" href="/settings">
      <span class="lic"><Icon name="settings" size={20} /></span>
      <span class="lt"><b>Settings</b><small>Calendars, notifications, modules, backups</small></span>
      <span class="chev"><Icon name="right" size={18} /></span>
    </a>
    <a class="li" href="/more/menu">
      <span class="lic"><Icon name="grid" size={20} /></span>
      <span class="lt"><b>Change the menu</b><small>Choose the tabs at the bottom</small></span>
      <span class="chev"><Icon name="right" size={18} /></span>
    </a>
  </nav>
</div>

<style>
  .page { max-width: 640px; margin: 0 auto; }
</style>
