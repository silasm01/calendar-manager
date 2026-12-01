<script lang="ts">
  import { onMount } from 'svelte';
  import { api } from './api';
  import { toast } from './state.svelte';

  type Setup = { token: string; secret_line: string; yaml: string; scan_seconds: number };
  type State = { waiting: number; problems: number; next_shift: { summary: string; title: string } | null;
    working_now: unknown; hours: { paid_hours: number; pay: number; currency: string } | null };
  let setup = $state<Setup | null>(null);
  let preview = $state<State | null>(null);
  let show = $state(false);

  async function load() {
    [setup, preview] = await Promise.all([api<Setup>('/api/m/hass/setup'), api<State>('/api/m/hass/preview')]);
  }
  onMount(load);

  async function copy(text: string, what: string) {
    try { await navigator.clipboard.writeText(text); toast(`${what} copied`); }
    catch { toast('Copy failed: select the text and copy it', 'error'); }
  }
  async function newToken() {
    if (!confirm('Make a new token? The old one stops working, so you must change secrets.yaml in Home Assistant.')) return;
    await api('/api/m/hass/token', { method: 'POST' });
    await load();
    toast('New token made');
  }
</script>

{#if setup && preview}
  <div class="now small">
    <span>Waiting <strong>{preview.waiting}</strong></span>
    <span>Problems <strong>{preview.problems}</strong></span>
    <span>Next shift <strong>{preview.next_shift?.summary ?? '–'}</strong></span>
    {#if preview.hours}<span>Pay <strong>{Math.round(preview.hours.pay)} {preview.hours.currency}</strong></span>{/if}
  </div>
  <button class="btn small" onclick={() => (show = !show)}>{show ? 'Hide' : 'Show'} the setup for Home Assistant</button>
  {#if show}
    <ol class="steps small">
      <li>Add this line to <code>secrets.yaml</code> in Home Assistant:
        <pre>{setup.secret_line}</pre>
        <button class="btn small" onclick={() => copy(setup!.secret_line, 'The line')}>Copy</button></li>
      <li>Add this to <code>configuration.yaml</code>. If you already have a <code>rest:</code>, <code>rest_command:</code> or
        <code>template:</code> part, put the items under it.
        <pre>{setup.yaml}</pre>
        <button class="btn small" onclick={() => copy(setup!.yaml, 'The YAML')}>Copy</button></li>
      <li>In Home Assistant: Developer tools → YAML → <strong>Check configuration</strong>, then <strong>Restart</strong>.</li>
      <li>Search for "CalManage" in Settings → Entities. The values update every {setup.scan_seconds / 60} minutes.</li>
    </ol>
    <p class="tiny">Home Assistant must reach this address. The token can only read this summary and press Sync now / Scrape now.
      Turn on Work hours & pay or SameSystem shifts first if you want their sensors and buttons, then copy the YAML again.</p>
    <div><button class="btn ghost small danger" onclick={newToken}>Make a new token</button></div>
  {/if}
{/if}

<style>
  .now { display: flex; flex-wrap: wrap; gap: 6px 14px; }
  .steps { margin: 0; padding-left: 20px; display: flex; flex-direction: column; gap: 10px; }
  pre { background: var(--code-bg); color: var(--code-ink); border-radius: 10px; padding: 10px 12px; font-size: 11.5px; line-height: 1.45;
    overflow-x: auto; margin: 6px 0; white-space: pre; max-height: 320px; }
  code { font-size: 12px; background: var(--subtle); padding: 1px 4px; border-radius: 4px; }
  p { margin: 0; }
</style>
