<script lang="ts">
  /**
   * 下划线面板页签（2026-12 前端设计规范 · §2.3 / R9）。
   *
   * ## 它解决的是「两道凹槽叠放」
   *
   * 检查器顶层原本用 `SegmentedControl`（当前条目 / 质检待核 / 章节），
   * 里面 `CuePane` 又用 `SegmentedControl`（原文 / 译文 / 双语）。两个
   * `--well` 凹槽轨道上下紧贴，用户分不清哪一层切面板、哪一层切当前句轨道。
   *
   * 修法不是把里面那个换掉（它是**互斥持久状态**，正该是分段控件），
   * 而是把**外面**那个换成下划线页签：形状不同 → 层级一眼可辨。
   *
   * ## 分工（§2.3 表）
   *
   * - 同一内容的不同视图 / 过滤模式（互斥持久）→ `SegmentedControl`
   * - 多面板容器内的页签切换（避免与子区分段叠放）→ **`TabBar`**
   * - 即时一次性动作（缩放、聚焦）→ `MacButton variant="ghost"`
   * - 布尔开关状态 → `ToggleSwitch` / `MacButton active`
   *
   * ## 兼容钩子
   *
   * `itemClass` 落在每个 `[role="tab"]` 按钮上。检查器必须传 `insp-tab` ——
   * `tools/shots/` 下 9 个静默脚本按 `.insp-tab` 取页签并点击，
   * 改名会让那批回归全部失明（`verify_phase4_inspector` / `verify_chapters*` /
   * `verify_phase3_qa` / `verify_clip_scope` / `capture_review_inspector`）。
   */
  import Icon from '../Icon.svelte';
  import type { SegmentOption } from './types';

  let {
    options,
    value = $bindable(''),
    ariaLabel = undefined,
    class: extraClass = '',
    itemClass = '',
    onchange = undefined,
  }: {
    options: SegmentOption[];
    value?: string;
    ariaLabel?: string;
    class?: string;
    /** 落在每个页签按钮上的类名（兼容钩子，如 `insp-tab`）。 */
    itemClass?: string;
    onchange?: (value: string) => void;
  } = $props();

  let listEl = $state<HTMLDivElement | null>(null);

  function select(opt: SegmentOption) {
    if (opt.disabled || opt.value === value) return;
    value = opt.value;
    onchange?.(opt.value);
  }

  function onKeydown(e: KeyboardEvent, idx: number) {
    const keys = ['ArrowLeft', 'ArrowRight', 'Home', 'End'];
    if (!keys.includes(e.key)) return;
    const enabled = options
      .map((opt, i) => ({ opt, i }))
      .filter((entry) => !entry.opt.disabled);
    if (!enabled.length) return;
    e.preventDefault();
    const pos = enabled.findIndex((entry) => entry.i === idx);
    let next = enabled[0];
    if (e.key === 'ArrowRight') next = enabled[(pos + 1) % enabled.length];
    else if (e.key === 'ArrowLeft') next = enabled[(pos - 1 + enabled.length) % enabled.length];
    else if (e.key === 'End') next = enabled[enabled.length - 1];
    select(next.opt);
    listEl?.querySelectorAll<HTMLButtonElement>('[role="tab"]')[next.i]?.focus();
  }
</script>

<div bind:this={listEl} class="ui-tabbar {extraClass}" role="tablist" aria-label={ariaLabel}>
  {#each options as opt, i (opt.value)}
    {@const active = opt.value === value}
    <button
      id={opt.id}
      type="button"
      role="tab"
      class="ui-tab {itemClass}"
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
        <Icon name={opt.icon} size={12} />
      {/if}
      <span class="ui-tab-label">{opt.label}</span>
      {#if opt.badge !== undefined && opt.badge !== ''}
        <span
          class="ui-tab-badge {opt.badgeClass ?? ''}"
          class:ui-tab-badge-danger={opt.badgeTone === 'danger'}
          class:ui-tab-badge-warn={opt.badgeTone === 'warn'}
          class:ui-tab-badge-accent={opt.badgeTone === 'accent'}
        >
          {opt.badge}
        </span>
      {/if}
    </button>
  {/each}
</div>

<style>
  /* 下划线页签：**没有轨道底、没有凹槽、没有凸起滑块**。
     选中只靠「深墨文字 + 2px 强调色底线」，形状与分段控件完全不同。 */
  .ui-tabbar {
    display: flex;
    align-items: stretch;
    gap: var(--sp-3);
    min-width: 0;
    max-width: 100%;
    height: 100%;
    user-select: none;
  }

  .ui-tab {
    appearance: none;
    position: relative;
    border: 0;
    background: transparent;
    color: var(--ink-3);
    font-family: var(--font-sans);
    font-size: var(--fs-sm);
    font-weight: 500;
    line-height: 1;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 5px;
    padding: 0 1px;
    height: 100%;
    white-space: nowrap;
    cursor: default;
    transition: color var(--dur-fast) var(--ease);
  }
  /* 底线用伪元素，避免影响 44px 页签条的高度与对齐。 */
  .ui-tab::after {
    content: '';
    position: absolute;
    left: 0;
    right: 0;
    bottom: 0;
    height: 2px;
    border-radius: 1px;
    background: transparent;
    transition: background var(--dur-fast) var(--ease);
  }
  .ui-tab:hover:not(:disabled):not(.active) {
    color: var(--ink);
  }
  .ui-tab.active {
    color: var(--ink);
    font-weight: 600;
  }
  .ui-tab.active::after {
    background: var(--accent);
  }
  .ui-tab:disabled {
    opacity: 0.42;
  }
  .ui-tab:focus-visible {
    outline: 2px solid var(--accent-ring);
    outline-offset: -2px;
    border-radius: 3px;
  }

  .ui-tab-badge {
    display: inline-grid;
    place-items: center;
    min-width: 16px;
    height: 15px;
    padding: 0 5px;
    border-radius: var(--rad-pill);
    background: var(--fill);
    box-shadow: inset 0 0 0 1px var(--well-line);
    color: var(--ink-3);
    font-family: var(--font-mono);
    font-size: var(--fs-label);
    font-weight: 600;
    font-variant-numeric: tabular-nums;
    line-height: 1;
  }
  .ui-tab.active .ui-tab-badge {
    color: var(--ink-2);
  }
  .ui-tab-badge.ui-tab-badge-danger {
    background: var(--danger-soft);
    box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--danger) 24%, transparent);
    color: var(--danger);
  }
  .ui-tab-badge.ui-tab-badge-warn {
    background: var(--warn-soft);
    box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--warn) 24%, transparent);
    color: var(--warn);
  }
  .ui-tab-badge.ui-tab-badge-accent {
    background: var(--accent-soft);
    box-shadow: inset 0 0 0 1px var(--accent-line);
    color: var(--accent-text);
  }
</style>
