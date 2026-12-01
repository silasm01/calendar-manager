<script lang="ts">
  import SubHead from '$lib/SubHead.svelte';
  import { setTheme, store, type Theme } from '$lib/state.svelte';
  const THEMES: { v: Theme; label: string }[] = [{ v: 'system', label: 'System' }, { v: 'light', label: 'Light' }, { v: 'dark', label: 'Dark' }];
</script>

<SubHead title="Appearance" />
<section class="card">
  <h3>Theme</h3>
  <div class="segmented" role="radiogroup" aria-label="Theme">
    {#each THEMES as t}<button role="radio" aria-checked={store.theme === t.v} onclick={() => setTheme(t.v)}>{t.label}</button>{/each}
  </div>
  <p class="tiny">"System" follows the setting of your phone or computer. This is kept on this device only.</p>
</section>
<section class="card">
  <h3>Menu</h3>
  <p class="small muted">Choose which pages are tabs at the bottom of the phone screen.</p>
  <div><a class="btn small" href="/more/menu">Change the menu</a></div>
</section>

<style>
  h3 { font-size: 16px; }
  p { margin: 0; }
  .tiny { font-size: 12px; color: var(--ink-3); }
  .card + .card { margin-top: 12px; }
</style>
