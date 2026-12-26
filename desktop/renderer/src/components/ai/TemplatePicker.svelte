<script lang="ts">
  import { SelectControl } from '../ui';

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
  <!-- 2026-12：裸 `<select>` → `SelectControl`（`selectClass` 保住 `.tpl-select` 钩子）。 -->
  <SelectControl
    class="tpl-wrap"
    selectClass="aiw-select tpl-select"
    size="sm"
    {title}
    ariaLabel={title}
    {value}
    onchange={(event) => onchange(event.currentTarget.value)}
  >
    {#each items as item (item.id)}
      <option value={item.id}>{item.name}</option>
    {/each}
  </SelectControl>
{/if}

<style>
  .tpl-wrap {
    min-width: 0;
    max-width: 240px;
  }
</style>
