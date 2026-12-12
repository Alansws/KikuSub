<script lang="ts">
  /**
   * 只读状态徽标（2026-12 前端设计规范 · §2.2 非交互元素 / R4）。
   *
   * ## 它存在的唯一理由：**绝不能看起来能点**
   *
   * 全站原有 80+ 个散装只读标签类名（`.chip` / `.status-chip` / `.badge` /
   * `.so-badge` / `.arb-badge` / `.st-badge` / `.path-badge` / `.lang-pill` …），
   * 各自实现、各自配色。更糟的是同一页里**可点的**「待检测」也是 `.chip`，
   * 与 4 个只读 `.chip` 长得一模一样（`EngineOverviewBoard.svelte:78-109`）。
   *
   * 检验口径（规范 §0.1）：遮住文字只看外形，用户会不会想去点？
   * 会 —— 那它就必须真的能点；不能点 —— 就不许有按钮外形。
   *
   * ## 硬约束
   *
   * - **无 `cursor: pointer`**、**无 `:hover` 变化**、**无阴影**；
   * - 语义色淡底（`--success-soft` / `--warn-soft` / `--danger-soft` /
   *   `--accent-soft` / `--fill`）+ 同色相文字；
   * - `count` 模式走 `tabular-nums`，给侧栏数量 / 页签计数用，底色极淡。
   *
   * 这条被 `desktop/test/ui-primitives.test.mjs` 守着（禁 hover / 禁 pointer）。
   */
  import type { Snippet } from 'svelte';

  let {
    tone = 'neutral',
    count = false,
    title = undefined,
    class: extraClass = '',
    children,
  }: {
    tone?: 'ok' | 'warn' | 'bad' | 'info' | 'neutral';
    /** 计数模式：等宽数字、极淡底，用于数量而非状态。 */
    count?: boolean;
    title?: string;
    class?: string;
    children?: Snippet;
  } = $props();
</script>

<span class="ui-badge ui-badge-{tone} {extraClass}" class:ui-badge-count={count} {title}>
  {@render children?.()}
</span>

<style>
  .ui-badge {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    height: 18px;
    padding: 0 6px;
    border-radius: var(--rad-control);
    font-family: var(--font-sans);
    font-size: var(--fs-label);
    font-weight: 500;
    line-height: 1;
    white-space: nowrap;
    /* 只读：**永不**出现 pointer 与 hover 反馈。 */
    cursor: default;
    user-select: none;
  }

  .ui-badge-neutral {
    background: var(--fill);
    color: var(--ink-2);
  }
  .ui-badge-ok {
    background: var(--success-soft);
    color: var(--success);
  }
  .ui-badge-warn {
    background: var(--warn-soft);
    color: var(--warn);
  }
  .ui-badge-bad {
    background: var(--danger-soft);
    color: var(--danger);
  }
  .ui-badge-info {
    background: var(--accent-soft);
    color: var(--accent-text);
  }

  /* 计数模式：数字等宽对齐，底色退到最淡，读起来是「数量」不是「状态」。 */
  .ui-badge-count {
    background: transparent;
    color: var(--ink-3);
    padding: 0 2px;
    font-variant-numeric: tabular-nums;
    font-weight: 600;
  }
</style>
