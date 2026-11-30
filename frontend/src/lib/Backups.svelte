<script lang="ts">
  import { onMount } from 'svelte';
  import { api } from './api';
  import { ago } from './format';
  import { toast } from './state.svelte';

  type Info = { available: boolean; error: string; folder?: string; keep_days?: number;
    files: { name: string; size: number; created: string }[] };
  let info = $state<Info | null>(null);
  let busy = $state(false);

  onMount(async () => (info = await api<Info>('/api/backups')));

  async function now() {
    busy = true;
    try {
      info = await api<Info>('/api/backups', { method: 'POST' });
      toast('Backup made');
    } catch (e) {
      toast((e as Error).message, 'error');
    } finally {
      busy = false;
    }
  }
  const kb = (n: number) => `${Math.max(1, Math.round(n / 1024))} KB`;
</script>

{#if info}
  {#if !info.available}
    <p class="small muted">{info.error}</p>
  {:else}
    <p class="small muted">One backup each night at 03:30. Backups older than {info.keep_days} days are deleted; the newest 3 always stay.
      The secret key is not in a backup: keep <code>secret.key</code> or set <code>CALMANAGE_SECRET_KEY</code>.</p>
    {#if info.error}<div class="small err">Last backup failed: {info.error}</div>{/if}
    <div class="between"><span class="small">{info.files.length ? `Last: ${ago(info.files[0].created)}` : 'No backup yet'}</span>
      <button class="btn small" disabled={busy} onclick={now}>{busy ? 'Working…' : 'Back up now'}</button></div>
    {#each info.files.slice(0, 5) as f (f.name)}
      <div class="between file"><span class="tiny">{f.name} · {kb(f.size)}</span>
        <a class="btn ghost small" href="/api/backups/{f.name}" download>Download</a></div>
    {/each}
    <p class="tiny">Folder: {info.folder}</p>
  {/if}
{/if}

<style>
  p { margin: 0; }
  code { font-size: 12px; background: var(--subtle); padding: 1px 4px; border-radius: 4px; }
  .file { border-top: 1px solid var(--line); padding-top: 4px; }
</style>
