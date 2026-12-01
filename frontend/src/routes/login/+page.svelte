<script lang="ts">
  import { goto } from '$app/navigation';
  import { api } from '$lib/api';
  import { loadMe, loadSources, store } from '$lib/state.svelte';

  let password = $state('');
  let error = $state('');
  let busy = $state(false);

  async function submit(e: SubmitEvent) {
    e.preventDefault();
    busy = true;
    error = '';
    try {
      await api('/api/login', { method: 'POST', body: { password } });
      await loadMe();
      await loadSources();
      await goto('/');
    } catch (err) {
      error = (err as Error).message;
    } finally {
      busy = false;
    }
  }
</script>

<svelte:head><title>Log in · CalManage</title></svelte:head>

<main>
  <form class="card" onsubmit={submit}>
    <h1>CalManage</h1>
    {#if store.me && !store.me.password_set}
      <p class="muted small">No password is set. On the server, run <code>calmanage set-password</code>, then reload this page.</p>
    {:else}
      <label for="pw" class="small">Password</label>
      <input id="pw" type="password" autocomplete="current-password" bind:value={password} required />
      {#if error}<p class="err small" role="alert">{error}</p>{/if}
      <button class="btn primary" type="submit" disabled={busy || !password}>{busy ? 'Logging in…' : 'Log in'}</button>
    {/if}
  </form>
</main>

<style>
  main { min-height: 100dvh; display: grid; place-items: center; padding: 16px; }
  form { width: 100%; max-width: 360px; gap: 12px; padding: 24px; }
  input { height: 48px; border: 1px solid var(--line-strong); border-radius: 12px; padding: 0 14px; background: var(--field); }
  p { margin: 0; }
  .err { color: var(--bad); }
  code { font-size: 12px; background: var(--subtle); padding: 1px 4px; border-radius: 4px; }
</style>
