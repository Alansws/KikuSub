<script lang="ts">
  import Icon from './Icon.svelte';
  import { MacButton } from './ui';
  import { glossary, openGlossary, type GlossaryTab } from '../lib/glossary.svelte';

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
    icon = 'book',
    label = '专名词表',
    title = '维护本片人名与术语表',
    showBadge = true,
    activeWhenPopulated = true,
  }: Props = $props();
</script>

<MacButton
  variant="secondary"
  size="sm"
  active={activeWhenPopulated && glossary.entries.length > 0}
  onclick={() => openGlossary(tab)}
  {title}
>
  <Icon name={icon} size={11} />
  <span>{label}</span>
  {#if showBadge && glossary.entries.length > 0}
    <span class="aiw-glossary-badge">{glossary.entries.length}</span>
  {/if}
</MacButton>
