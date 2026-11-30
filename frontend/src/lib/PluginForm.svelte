<script lang="ts">
  import type { FieldSpec } from './api';

  /** A form made from a plugin's field list. Secret values that are stored come as {set: true}. */
  let { fields, values = $bindable() }: { fields: FieldSpec[]; values: Record<string, unknown> } = $props();

  const isSet = (v: unknown) => typeof v === 'object' && v !== null && (v as { set?: boolean }).set === true;
  let changing = $state<Record<string, boolean>>({});

  $effect(() => {
    for (const f of fields) {
      if (values[f.name] === undefined && f.default !== null && f.default !== undefined) values[f.name] = f.default;
    }
  });
</script>

{#each fields as f (f.name)}
  {#if f.kind === 'bool'}
    <label class="check"><input type="checkbox" checked={!!values[f.name]}
      onchange={(e) => (values[f.name] = (e.currentTarget as HTMLInputElement).checked)} /> {f.label}</label>
    {#if f.help}<div class="tiny">{f.help}</div>{/if}
  {:else if f.secret && isSet(values[f.name]) && !changing[f.name]}
    <div class="field"><span>{f.label}{f.required || (f.default !== null && f.default !== undefined) ? '' : ' (optional)'}</span>
      <div class="row"><span class="pill ok">stored</span>
        <button type="button" class="btn small" onclick={() => { changing[f.name] = true; values[f.name] = ''; }}>Change</button></div>
      {#if f.help}<span class="help">{f.help}</span>{/if}</div>
  {:else}
    <label class="field"><span>{f.label}{f.required || (f.default !== null && f.default !== undefined) ? '' : ' (optional)'}</span>
      {#if f.kind === 'select'}
        <select value={values[f.name] ?? ''} onchange={(e) => (values[f.name] = (e.currentTarget as HTMLSelectElement).value)}>
          {#each f.options as o}<option value={o.value}>{o.label}</option>{/each}
        </select>
      {:else}
        <input
          type={f.secret ? 'password' : f.kind === 'number' ? 'number' : f.kind === 'time' ? 'time' : f.kind === 'color' ? 'color' : 'text'}
          inputmode={f.kind === 'url' ? 'url' : undefined}
          autocomplete="off" spellcheck="false" placeholder={f.placeholder}
          value={(values[f.name] as string | number | undefined) ?? ''}
          oninput={(e) => (values[f.name] = (e.currentTarget as HTMLInputElement).value)} />
      {/if}
      {#if f.help}<span class="help">{f.help}</span>{/if}
    </label>
  {/if}
{/each}
