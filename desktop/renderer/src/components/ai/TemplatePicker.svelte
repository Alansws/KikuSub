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
    <Icon name="chevron-down" size={10} />
  </div>
{/if}

<style>
  .tpl-wrap {
    position: relative;
    display: inline-flex;
    align-items: center;
    min-width: 0;
    max-width: 220px;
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
    max-width: 220px;
    padding: 0 var(--sp-6) 0 var(--sp-2);
    border-radius: var(--rad-control);
    border: 1px solid var(--btn-line);
    background: var(--raise);
    box-shadow: var(--shadow-btn);
    color: var(--ink);
    font: inherit;
    font-size: 12px;
    cursor: default;
  }

  .tpl-select:hover {
    background: var(--raise-hover);
    border-color: var(--btn-line-hover);
  }
</style>
