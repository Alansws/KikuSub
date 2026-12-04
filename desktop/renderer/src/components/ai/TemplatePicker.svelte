<script lang="ts">
  import Icon from '../Icon.svelte';

  let {
    items,
    value,
    title = '提示词模板',
    onchange,
  }: {
    items: { id: string; name: string }[];
    value: string;
    title?: string;
    onchange: (id: string) => void;
  } = $props();
</script>

{#if items.length}
  <div class="tpl-wrap">
    <select
      class="aiw-select tpl-select"
      {title}
      aria-label={title}
      {value}
      onchange={(event) => onchange(event.currentTarget.value)}
    >
      {#each items as item (item.id)}
        <option value={item.id}>{item.name}</option>
      {/each}
    </select>
    <Icon name="chevrons-up-down" size={11} />
  </div>
{/if}

<style>
  .tpl-wrap {
    position: relative;
    display: inline-flex;
    align-items: center;
    min-width: 0;
    max-width: 240px;
  }

  .tpl-wrap > :global(svg) {
    position: absolute;
    right: var(--sp-2);
    pointer-events: none;
    color: var(--ink-3);
  }

  .tpl-select {
    appearance: none;
    -webkit-appearance: none;
    height: 26px;
    max-width: 240px;
    padding: 0 var(--sp-6) 0 10px;
    border-radius: var(--rad-control);
    border: 1px solid var(--btn-line);
    background: color-mix(in srgb, var(--well) 45%, var(--raise));
    box-shadow: var(--shadow-btn);
    color: var(--ink);
    font: inherit;
    font-size: 12px;
    font-weight: 500;
    cursor: default;
    transition: border-color var(--dur-fast) var(--ease), background var(--dur-fast) var(--ease);
  }

  .tpl-select:hover {
    background: var(--raise-hover);
    border-color: var(--btn-line-hover);
  }
  .tpl-select:focus-visible {
    outline: 2px solid var(--accent-ring);
    outline-offset: 1px;
  }
</style>
