<script lang="ts">
  import Icon from './Icon.svelte';
  import { MacButton } from './ui';
  import { glossary, toggleGlossary, type GlossaryTab } from '../lib/glossary.svelte';

  interface Props {
    tab?: GlossaryTab;
    icon?: string;
    label?: string;
    title?: string;
    showBadge?: boolean;
    activeWhenPopulated?: boolean;
  }

  let {
    tab = 'entities',
    icon = 'layers',
    label = '本片专名',
    title = undefined,
    showBadge = true,
    activeWhenPopulated: _activeWhenPopulated = true,
  }: Props = $props();

  const resolvedTitle = $derived(
    title ?? (glossary.open ? '收起当前工程专名速览' : '当前工程专名速览'),
  );
</script>

<MacButton
  variant="secondary"
  size="sm"
  active={glossary.open}
  ariaExpanded={glossary.open}
  ariaPressed={glossary.open}
  onclick={() => toggleGlossary(tab)}
  title={resolvedTitle}
>
  <Icon name={icon} size={11} />
  <span>{label}</span>
  {#if showBadge && glossary.entries.length > 0}
    <span class="aiw-glossary-badge">{glossary.entries.length}</span>
  {/if}
</MacButton>
