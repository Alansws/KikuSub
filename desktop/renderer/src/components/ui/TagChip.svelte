<script lang="ts">
  import type { HTMLAttributes } from 'svelte/elements';
  import Icon from '../Icon.svelte';
  import { tagToneIndex } from '../../lib/tagTone';

  type Variant = 'surface' | 'tag';
  type Size = 'xs' | 'sm';

  let {
    label,
    variant = 'tag',
    size = 'sm',
    active = false,
    armed = false,
    count = undefined,
    icon = '',
    tone = undefined,
    removable = false,
    removeLabel = '',
    title = undefined,
    role = undefined,
    ariaSelected = undefined,
    class: className = '',
    onclick = undefined,
    onmousedown = undefined,
    onremove = undefined,
    ...rest
  }: {
    label: string;
    variant?: Variant;
    size?: Size;
    active?: boolean;
    armed?: boolean;
    count?: number | string;
    icon?: string;
    tone?: number;
    removable?: boolean;
    removeLabel?: string;
    title?: string;
    role?: HTMLAttributes<HTMLElement>['role'];
    ariaSelected?: boolean;
    class?: string;
    onclick?: (e: MouseEvent) => void;
    onmousedown?: (e: MouseEvent) => void;
    onremove?: (e: MouseEvent) => void;
  } & Omit<
    HTMLAttributes<HTMLElement>,
    'class' | 'title' | 'role' | 'onclick' | 'onmousedown'
  > = $props();

  let resolvedTone = $derived(tone ?? tagToneIndex(label));
  let tagToneAttr = $derived(variant === 'tag' ? String(resolvedTone) : undefined);
</script>

{#if removable}
  <span
    class="ui-tag-chip ui-tag-{variant} ui-tag-{size} {className}"
    class:on={active}
    class:armed
    class:removable
    data-tag-tone={tagToneAttr}
    {title}
    {role}
    aria-selected={ariaSelected}
    {...rest}
  >
    {#if icon}
      <span class="ui-tag-ico" aria-hidden="true">
        <Icon name={icon} size={size === 'xs' ? 9 : 11} />
      </span>
    {:else if variant === 'tag'}
      <span class="ui-tag-dot" aria-hidden="true"></span>
    {/if}
    <span class="ui-tag-label">{label}</span>
    {#if count !== undefined}
      <span class="ui-tag-count">{count}</span>
    {/if}
    <button
      type="button"
      class="ui-tag-x"
      aria-label={removeLabel || `移除标签「${label}」`}
      title="移除"
      onclick={onremove}
    >
      <Icon name="close" size={9} />
    </button>
  </span>
{:else}
  <button
    type="button"
    class="ui-tag-chip ui-tag-{variant} ui-tag-{size} {className}"
    class:on={active}
    class:armed
    data-tag-tone={tagToneAttr}
    aria-pressed={role ? undefined : active}
    aria-selected={ariaSelected}
    {role}
    {title}
    {onclick}
    {onmousedown}
    {...rest}
  >
    {#if icon}
      <span class="ui-tag-ico" aria-hidden="true">
        <Icon name={icon} size={size === 'xs' ? 9 : 11} />
      </span>
    {:else if variant === 'tag'}
      <span class="ui-tag-dot" aria-hidden="true"></span>
    {/if}
    <span class="ui-tag-label">{label}</span>
    {#if count !== undefined}
      <span class="ui-tag-count">{count}</span>
    {/if}
  </button>
{/if}

<style>
  .ui-tag-chip {
    appearance: none;
    display: inline-flex;
    align-items: center;
    flex-shrink: 0;
    border-radius: var(--rad-pill);
    font-family: var(--font-sans);
    font-weight: 500;
    line-height: 1;
    white-space: nowrap;
    user-select: none;
    transition:
      background 120ms var(--ease),
      color 120ms var(--ease),
      border-color 120ms var(--ease),
      box-shadow 120ms var(--ease);
  }

  button.ui-tag-chip {
    cursor: pointer;
  }

  button.ui-tag-chip:focus {
    outline: none;
  }

  button.ui-tag-chip:focus-visible,
  .ui-tag-x:focus-visible {
    outline: 2px solid var(--accent-ring);
    outline-offset: -1px;
  }

  .ui-tag-x:focus {
    outline: none;
  }

  /* ---------- 尺寸 ---------- */
  .ui-tag-sm {
    height: 24px;
    padding: 0 10px;
    gap: 5px;
    font-size: var(--fs-sm);
  }

  .ui-tag-xs {
    height: 18px;
    padding: 0 6px;
    gap: var(--sp-1);
    font-size: var(--fs-label);
  }

  .ui-tag-surface.ui-tag-sm {
    height: 26px;
    padding: 0 10px;
    gap: 6px;
  }

  .ui-tag-surface.ui-tag-xs {
    height: 20px;
    padding: 0 7px;
    gap: var(--sp-1);
  }

  .ui-tag-chip.removable {
    padding-right: var(--sp-1);
  }

  /* ---------- 洁净微抬升表面（影片作用域 / 互斥筛选） ---------- */
  .ui-tag-surface {
    background: var(--surface);
    border: 0;
    box-shadow: var(--shadow-card);
    color: var(--ink-2);
  }

  button.ui-tag-surface:hover {
    background: var(--raise-hover);
    color: var(--ink);
  }

  .ui-tag-surface.on {
    background: var(--accent-soft);
    color: var(--accent-text);
    box-shadow: inset 0 0 0 1px var(--accent-line);
    font-weight: 600;
  }

  /* ---------- Linear 色点微染标签 ---------- */
  .ui-tag-tag {
    --tag-c: var(--tag-0);
    background: color-mix(in srgb, var(--tag-c) 7%, var(--surface));
    border: 0.5px solid color-mix(in srgb, var(--tag-c) 18%, var(--line-2));
    color: var(--ink-2);
  }

  .ui-tag-tag[data-tag-tone='0'] {
    --tag-c: var(--tag-0);
  }
  .ui-tag-tag[data-tag-tone='1'] {
    --tag-c: var(--tag-1);
  }
  .ui-tag-tag[data-tag-tone='2'] {
    --tag-c: var(--tag-2);
  }
  .ui-tag-tag[data-tag-tone='3'] {
    --tag-c: var(--tag-3);
  }
  .ui-tag-tag[data-tag-tone='4'] {
    --tag-c: var(--tag-4);
  }
  .ui-tag-tag[data-tag-tone='5'] {
    --tag-c: var(--tag-5);
  }

  button.ui-tag-tag:hover {
    background: color-mix(in srgb, var(--tag-c) 13%, var(--surface));
    border-color: color-mix(in srgb, var(--tag-c) 32%, transparent);
    color: var(--ink);
  }

  .ui-tag-tag.on {
    background: color-mix(in srgb, var(--tag-c) 18%, var(--surface));
    border-color: color-mix(in srgb, var(--tag-c) 48%, transparent);
    color: var(--tag-c);
    font-weight: 600;
  }

  .ui-tag-tag.armed {
    background: var(--danger-soft);
    color: var(--danger);
    border-color: var(--danger);
  }

  /* ---------- 内部槽位 ---------- */
  .ui-tag-dot {
    width: 6px;
    height: 6px;
    border-radius: var(--rad-pill);
    background: var(--tag-c);
    flex-shrink: 0;
  }

  .ui-tag-xs .ui-tag-dot {
    width: 5px;
    height: 5px;
  }

  .ui-tag-ico {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
    opacity: 0.78;
  }

  .ui-tag-label {
    max-width: 180px;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  .ui-tag-count {
    font-size: var(--fs-label);
    font-variant-numeric: tabular-nums;
    opacity: 0.65;
  }

  .ui-tag-chip.on .ui-tag-count {
    opacity: 0.9;
  }

  .ui-tag-x {
    appearance: none;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 14px;
    height: 14px;
    padding: 0;
    border: 0;
    border-radius: var(--rad-pill);
    background: transparent;
    color: currentColor;
    opacity: 0.65;
    cursor: pointer;
    flex-shrink: 0;
    transition:
      background 120ms var(--ease),
      opacity 120ms var(--ease);
  }

  .ui-tag-x:hover {
    opacity: 1;
    background: color-mix(in srgb, currentColor 14%, transparent);
  }
</style>
