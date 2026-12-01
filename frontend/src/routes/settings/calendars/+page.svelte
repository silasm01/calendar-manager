<script lang="ts">
  import { api } from '$lib/api';
  import Calendars from '$lib/Calendars.svelte';
  import SubHead from '$lib/SubHead.svelte';
  import { loadSources, toast } from '$lib/state.svelte';
  import { loadInfo } from '$lib/settingsInfo.svelte';

  let syncing = $state(false);
  let version = $state(0);

  async function syncNow() {
    syncing = true;
    try {
      await api('/api/sync', { method: 'POST' });
      await loadSources();
      version++;
      toast('Synced');
    } catch (e) {
      toast((e as Error).message, 'error');
    } finally {
      syncing = false;
    }
  }
</script>

<SubHead title="Calendars">
  <button class="btn small" onclick={syncNow} disabled={syncing}>{syncing ? 'Syncing…' : 'Sync now'}</button>
</SubHead>
<p class="small muted lead">The app reads events from the calendars at the top. It writes copies to the calendars at the bottom.
  Tap a calendar to change its address, test it, or change where it sends copies.</p>
<section class="card">{#key version}<Calendars onchange={loadInfo} />{/key}</section>

<style>.lead { margin: 0 4px 10px; }</style>
