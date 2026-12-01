<script lang="ts">
  import type { Snippet } from 'svelte';
  import Icon from './Icon.svelte';
  import { nav } from './nav.svelte';
  let { title, children }: { title: string; children?: Snippet } = $props();
</script>

<svelte:head><title>{title} · CalManage</title></svelte:head>
<header class="pagehead">
  {#if !nav.wide}<a class="backlink" href="/settings"><Icon name="left" size={18} />Settings</a>{/if}
  <div class="between"><h1>{title}</h1>{@render children?.()}</div>
</header>
