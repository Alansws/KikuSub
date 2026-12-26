<script lang="ts">
  /**
   * 溢出菜单原语（DESIGN.md v3.0 · 容器决定材质）。
   *
   * - `surface="canvas"`（默认）：开放页头、独立卡片或实体按钮群尾部，
   *   自动渲染 `IconButton variant="secondary"` 实框锚定，杜绝悬空裸黑点。
   * - `surface="bar"`：有物理边界的密集工具条、卡头或 Hover 浮现行尾，
   *   渲染 `IconButton variant="ghost"`。
   */
  import type { Snippet } from 'svelte';
  import type { PopoverAlign } from '../../lib/floatingPosition';
  import Icon from '../Icon.svelte';
  import IconButton from './IconButton.svelte';
  import PopoverControl from './PopoverControl.svelte';

  let {
    open = $bindable(false),
    surface = 'canvas',
    size = 'sm',
    label = '更多操作',
    hint = '',
    align = 'right',
    width = 200,
    panelClass = '',
    triggerClass = '',
    active = false,
    triggerAttrs = {},
    onclose = undefined,
    children,
  }: {
    open?: boolean;
    surface?: 'canvas' | 'bar';
    size?: 'sm' | 'md' | 'lg';
    label?: string;
    hint?: string;
    align?: PopoverAlign;
    width?: number | string;
    panelClass?: string;
    triggerClass?: string;
    active?: boolean;
    triggerAttrs?: Record<string, unknown>;
    onclose?: () => void;
    children: Snippet<[{ close: () => void }]>;
  } = $props();

  const triggerVariant = $derived(surface === 'canvas' ? 'secondary' : 'ghost');
  const iconSize = $derived(size === 'md' ? 14 : 13);
</script>

<PopoverControl
  bind:open
  {align}
  {width}
  ariaLabel={label}
  {panelClass}
  variant="menu"
  {onclose}
>
  {#snippet trigger({ open: isOpen, toggle })}
    <IconButton
      variant={triggerVariant}
      {size}
      {label}
      {hint}
      active={isOpen || active}
      ariaHaspopup="menu"
      ariaExpanded={isOpen}
      class={triggerClass}
      onclick={toggle}
      {...triggerAttrs}
    >
      <Icon name="more" size={iconSize} />
    </IconButton>
  {/snippet}
  {#snippet children({ close })}
    {@render children({ close })}
  {/snippet}
</PopoverControl>
