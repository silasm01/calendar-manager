<script lang="ts">
  import Modules from '$lib/Modules.svelte';
  import SubHead from '$lib/SubHead.svelte';
  import { loadInfo } from '$lib/settingsInfo.svelte';
</script>

<SubHead title="Modules" />
<p class="small muted lead">Extra features. Turn on only the ones you use. A module that is off adds nothing to the menu.</p>
<section class="card"><Modules onchange={loadInfo} /></section>

<style>.lead { margin: 0 4px 10px; }</style>
