<script lang="ts">
  import Icon from '../Icon.svelte';
  import type { SegmentOption } from './types';

  let {
    options,
    value = $bindable(''),
    size = 'md',
    block = false,
    ariaLabel = undefined,
    class: extraClass = '',
    itemClass = '',
    onchange = undefined,
  }: {
    options: SegmentOption[];
    value?: string;
    size?: 'sm' | 'md';
    block?: boolean;
    ariaLabel?: string;
    class?: string;
    itemClass?: string;
    onchange?: (value: string) => void;
  } = $props();

  let trackEl = $state<HTMLDivElement | null>(null);

  function select(opt: SegmentOption) {
    if (opt.disabled || opt.value === value) return;
    value = opt.value;
    onchange?.(opt.value);
  }

  function onKeydown(e: KeyboardEvent, idx: number) {
    if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight' && e.key !== 'Home' && e.key !== 'End') {
      return;
    }
    const enabled = options
      .map((opt, i) => ({ opt, i }))
      .filter((entry) => !entry.opt.disabled);
    if (!enabled.length) return;
    e.preventDefault();
    const pos = enabled.findIndex((entry) => entry.i === idx);
    let nextEntry = enabled[0];
    if (e.key === 'ArrowRight') {
      nextEntry = enabled[(pos + 1) % enabled.length];
    } else if (e.key === 'ArrowLeft') {
      nextEntry = enabled[(pos - 1 + enabled.length) % enabled.length];
    } else if (e.key === 'End') {
      nextEntry = enabled[enabled.length - 1];
    }
    select(nextEntry.opt);
    const buttons = trackEl?.querySelectorAll<HTMLButtonElement>('[role="tab"]');
    buttons?.[nextEntry.i]?.focus();
  }
</script>

<div
  bind:this={trackEl}
  class="ui-seg ui-seg-{size} {extraClass}"
  class:ui-seg-block={block}
  role="tablist"
  aria-label={ariaLabel}
>
  {#each options as opt, i (opt.value)}
    {@const active = opt.value === value}
    <button
      id={opt.id}
      type="button"
      role="tab"
      class="ui-seg-item {itemClass}"
      class:active
      class:on={active}
      aria-selected={active}
      aria-controls={opt.ariaControls}
      tabindex={active ? 0 : -1}
      disabled={opt.disabled}
      title={opt.title}
      onclick={() => select(opt)}
      onkeydown={(e) => onKeydown(e, i)}
    >
      {#if opt.icon}
        <Icon name={opt.icon} size={size === 'sm' ? 12 : 13} />
      {/if}
      <span class="ui-seg-label">{opt.label}</span>
      {#if opt.badge !== undefined && opt.badge !== ''}
        <span
          class="ui-seg-badge {opt.badgeClass ?? ''}"
          class:ui-seg-badge-danger={opt.badgeTone === 'danger'}
          class:ui-seg-badge-warn={opt.badgeTone === 'warn'}
          class:ui-seg-badge-accent={opt.badgeTone === 'accent'}
        >
          {opt.badge}
        </span>
      {/if}
    </button>
  {/each}
</div>

<style>
  .ui-seg {
    display: inline-flex;
    align-items: center;
    min-width: 0;
    max-width: 100%;
    padding: 2px;
    gap: 2px;
    border-radius: var(--rad-seg);
    background: var(--well);
    box-shadow: inset 0 0 0 0.5px var(--line-2);
    user-select: none;
  }
  .ui-seg-block {
    display: flex;
    width: 100%;
  }
  .ui-seg-block .ui-seg-item {
    flex: 1 1 0;
    min-width: 0;
  }

  .ui-seg-item {
    appearance: none;
    border: 0;
    background: transparent;
    color: var(--ink-2);
    font-family: var(--font-sans);
    font-size: 12.5px;
    font-weight: 450;
    line-height: 1;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 5px;
    padding: 0 10px;
    border-radius: 5px;
    cursor: default;
    white-space: nowrap;
    transition:
      background var(--dur-fast) var(--ease),
      color var(--dur-fast) var(--ease),
      box-shadow var(--dur-fast) var(--ease);
  }
  .ui-seg-sm .ui-seg-item {
    height: 24px;
    padding: 0 var(--sp-2);
    font-size: 12px;
  }
  .ui-seg-md .ui-seg-item {
    height: 26px;
  }

  .ui-seg-item:hover:not(:disabled):not(.active) {
    color: var(--ink);
  }
  .ui-seg-item.active {
    background: var(--raise);
    color: var(--ink);
    font-weight: 550;
    box-shadow: var(--shadow-seg);
  }
  .ui-seg-item:disabled {
    opacity: 0.42;
  }
  .ui-seg-item:focus-visible {
    outline: 2px solid var(--accent-ring);
    outline-offset: 1px;
  }

  /**
   * 分段控件里的计数徽标。
   *
   * 2026-12 前端优化 · P5-1：四个徽标（全部 / 差异 / 仅 A / 仅 B）**统一成
   * 同一种皮肤** —— 描边 + 同色系淡底 + 圆角胶囊。这样颜色不是唯一的信息
   * 载体（`PRODUCT.md` 无障碍要求），而且不再只有「仅 A」一个有框。
   *
   * 配色：全部 = 中性灰 / 差异 = warn 琥珀 / 仅 A = danger 红 / 仅 B = accent 蓝。
   */
  .ui-seg-badge {
    font-family: var(--font-mono);
    font-size: 10.5px;
    font-variant-numeric: tabular-nums;
    color: var(--ink-3);
  }
  .ui-seg-item.active .ui-seg-badge {
    color: var(--ink-2);
  }

  /** 中性（全部）：灰底 + 灰边。 */
  .ui-seg-badge,
  .ui-seg-item.active .ui-seg-badge {
    display: inline-grid;
    place-items: center;
    min-width: 16px;
    height: 15px;
    padding: 0 5px;
    border-radius: var(--rad-pill);
    background: var(--fill);
    box-shadow: inset 0 0 0 1px var(--well-line);
    color: var(--ink-3);
    font-weight: 600;
    line-height: 1;
  }
  .ui-seg-badge.ui-seg-badge-danger,
  .ui-seg-item.active .ui-seg-badge.ui-seg-badge-danger {
    background: var(--danger-soft);
    box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--danger) 24%, transparent);
    color: var(--danger);
  }
  .ui-seg-badge.ui-seg-badge-warn,
  .ui-seg-item.active .ui-seg-badge.ui-seg-badge-warn {
    background: var(--warn-soft);
    box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--warn) 24%, transparent);
    color: var(--warn);
  }
  .ui-seg-badge.ui-seg-badge-accent,
  .ui-seg-item.active .ui-seg-badge.ui-seg-badge-accent {
    background: var(--accent-soft);
    box-shadow: inset 0 0 0 1px var(--accent-line);
    color: var(--accent-text);
  }
</style>
