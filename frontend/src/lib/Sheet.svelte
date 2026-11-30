<script lang="ts">
  import { onMount, type Snippet } from 'svelte';
  import Icon from './Icon.svelte';

  let { title, onclose, children, footer }: { title: string; onclose: () => void; children: Snippet; footer?: Snippet } = $props();
  let dialog: HTMLDialogElement;
  const id = `sheet-${Math.random().toString(36).slice(2, 8)}`;

  onMount(() => dialog.showModal());
  export function close() { dialog.close(); }
</script>

<dialog bind:this={dialog} {onclose} onclick={(e) => e.target === dialog && dialog.close()} aria-labelledby={id}>
  <section class="sheet">
    <div class="between head"><h2 {id}>{title}</h2>
      <button class="btn ghost icon" aria-label="Close" onclick={() => dialog.close()}><Icon name="close" /></button></div>
    {@render children()}
    {#if footer}<div class="foot">{@render footer()}</div>{/if}
  </section>
</dialog>

<style>
  dialog { border: none; padding: 0; margin: auto 0 0; width: 100%; max-width: 100%; max-height: 94dvh; background: transparent; }
  dialog::backdrop { background: rgba(22, 24, 29, 0.55); }
  .sheet { background: var(--surface); border-radius: 24px 24px 0 0; padding: 16px 20px calc(20px + env(safe-area-inset-bottom)); display: flex; flex-direction: column; gap: 14px; max-height: 94dvh; overflow: auto; }
  .head h2 { font-size: 20px; }
  .icon { width: 44px; padding: 0; margin: -8px -12px -8px 0; }
  .foot { display: flex; gap: 8px; flex-wrap: wrap; justify-content: flex-end; border-top: 1px solid var(--line); padding-top: 12px; }
  @media (min-width: 700px) {
    dialog { margin: auto; max-width: 560px; }
    .sheet { border-radius: 20px; }
  }
</style>
