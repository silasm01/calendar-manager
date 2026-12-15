<script lang="ts">
  import { onMount } from 'svelte';
  import { api } from './api';

  let st = $state<{ central: boolean } | null>(null);
  const origin = typeof location !== 'undefined' ? location.origin : '';
  onMount(async () => { st = await api<{ central: boolean }>('/api/m/overblik/info'); });
</script>

{#if st?.central}
  <p class="small"><strong>Connected to Central.</strong> Central uses CalManage's token for the Overblik card, Claude and Home Assistant. Whether Claude may share, skip and sync is set in Overblik.</p>
{:else if st}
  <p class="small"><strong>Not connected to Central.</strong> In Overblik: <strong>Settings → Add app</strong>, with the address <code>{origin}</code> and CalManage's internal address. Put the two lines it shows (<code>CENTRAL_URL</code>, <code>CENTRAL_TOKEN</code>) in <code>.env</code> and restart CalManage.</p>
{/if}

<style>
  code { font-size: 12px; background: var(--subtle); padding: 1px 4px; border-radius: 4px; }
  p { margin: 0; }
</style>
