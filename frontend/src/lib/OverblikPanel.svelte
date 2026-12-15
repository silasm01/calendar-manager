<script lang="ts">
  import { onMount } from 'svelte';
  import { api } from './api';
  import { toast } from './state.svelte';

  type Info = { token: boolean; scopes: string[]; central: boolean };
  let st = $state<Info | null>(null);
  let write = $state(false);
  let hass = $state(true);
  let token = $state('');
  const origin = typeof location !== 'undefined' ? location.origin : '';

  async function load() { st = await api<Info>('/api/m/overblik/info'); }
  onMount(load);

  async function issue() {
    if (st?.token && !confirm('Make a new token? The old one stops working, so you must paste the new one in Overblik.')) return;
    token = (await api<{ token: string }>('/api/m/overblik/token', { method: 'POST', body: { write, hass } })).token;
    await load();
  }
  async function remove() {
    await api('/api/m/overblik/token', { method: 'DELETE' });
    token = '';
    toast('Token removed');
    await load();
  }
  async function copy() {
    try { await navigator.clipboard.writeText(token); toast('Token copied'); }
    catch { toast('Copy failed: select the text and copy it', 'error'); }
  }
</script>

{#if st?.central}
  <p class="small"><strong>Connected to Central</strong> (CENTRAL_URL and CENTRAL_TOKEN in .env). Central uses that token for the Overblik card, Claude and Home Assistant, so you need no token below.</p>
{/if}
{#if st}
  <div class="col small">
    {#if st.token && !token}<span class="muted">Token made · {st.scopes.join(', ')}</span>{/if}
    <label class="check"><input type="checkbox" bind:checked={write} /> Claude may share, skip and sync</label>
    <label class="check"><input type="checkbox" bind:checked={hass} /> Home Assistant may read through Overblik</label>
    <div class="row wrap">
      <button class="btn small" onclick={issue}>{st.token ? 'Make a new token' : 'Make a token'}</button>
      {#if st.token}<button class="btn ghost small danger" onclick={remove}>Remove token</button>{/if}
    </div>
    {#if token}
      <pre>{token}</pre>
      <div><button class="btn small" onclick={copy}>Copy</button></div>
      <p>Shown only now. In Overblik: <strong>Settings → Apps → Add app</strong>, with the address <code>{origin}</code> and this token.</p>
    {/if}
    <p class="tiny">Overblik has its own switch for writing too. Both must be on before Claude can decide events.</p>
  </div>
{/if}

<style>
  .col { display: flex; flex-direction: column; gap: 8px; }
  pre { background: var(--code-bg); color: var(--code-ink); border-radius: 10px; padding: 10px 12px; font-size: 11.5px;
    overflow-x: auto; margin: 0; white-space: pre-wrap; word-break: break-all; }
  code { font-size: 12px; background: var(--subtle); padding: 1px 4px; border-radius: 4px; }
  p { margin: 0; }
</style>
