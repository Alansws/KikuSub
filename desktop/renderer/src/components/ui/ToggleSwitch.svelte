<script lang="ts">
  /**
   * macOS 原生拨动开关（2026-12 前端优化 · N1）。
   *
   * ## 与旧 `.switch` 类的关系
   *
   * `app.css` 里早就有一个 `.switch`（30×18 / 圆角 4 / `--control-on` 底），
   * 但它**没有焦点环、没有完整的 `aria-checked` 语义**，而且被 7 处旧代码零散使用
   * （`ParamPanel` / `EngineCard` / `AiPanel` / `LocalModelPanel` / `ChapterNaming` /
   * `ReviewInteractionPrefs`）。
   *
   * 本组件按 macOS 尺寸重做（38×22 / 圆角 11），用**独立类名 `ui-toggle`**，
   * **旧 `.switch` 保留不动** —— 迁移是渐进式的，不在本轮范围内。
   *
   * ## 规格
   *
   * - 38 × 22px，圆角 11px；滑块 18px，开启位移 16px。
   * - 开启 `--control-on`（= `--accent`）底 + 白滑块；关闭 `--fill-strong` 底。
   * - 命中区 ≥ 28×28（`PRODUCT.md` 无障碍基线：桌面默认控件 ≥28×28）。
   * - `:focus-visible` 2px `--accent-ring`。
   */
  import type { Snippet } from 'svelte';

  let {
    checked = $bindable(false),
    disabled = false,
    size = 'md',
    label = '',
    title = undefined,
    ariaLabel = undefined,
    onclick = undefined,
    children,
  }: {
    checked?: boolean;
    disabled?: boolean;
    /** `md` = 38×22（默认）；`sm` = 32×18（Sheet / 浮层里用）。 */
    size?: 'md' | 'sm';
    /** 无障碍名；给了 `children` 时可以只留视觉标签。 */
    label?: string;
    title?: string;
    ariaLabel?: string;
    onclick?: (e: MouseEvent) => void;
    children?: Snippet;
  } = $props();
</script>

<button
  type="button"
  class="ui-toggle ui-toggle-{size}"
  class:on={checked}
  role="switch"
  aria-checked={checked}
  aria-label={ariaLabel ?? label}
  {disabled}
  {title}
  {onclick}
>
  <span class="knob"></span>
</button>

<style>
  .ui-toggle {
    appearance: none;
    position: relative;
    flex: 0 0 auto;
    padding: 0;
    border: 0;
    border-radius: 11px;
    background: var(--fill-strong);
    cursor: default;
    transition: background var(--dur-fast) var(--ease);
  }
  .ui-toggle-md {
    width: 38px;
    height: 22px;
  }
  .ui-toggle-sm {
    width: 32px;
    height: 18px;
    border-radius: 9px;
  }
  .ui-toggle.on {
    background: var(--control-on);
  }
  .ui-toggle:disabled {
    opacity: 0.45;
    cursor: default;
  }
  .ui-toggle:focus-visible {
    outline: 2px solid var(--accent-ring);
    outline-offset: 2px;
  }

  .knob {
    position: absolute;
    top: 2px;
    left: 2px;
    width: 18px;
    height: 18px;
    border-radius: 50%;
    background: var(--switch-knob);
    box-shadow: 0 1px 2px rgba(0, 0, 0, 0.18);
    transition: transform var(--dur-fast) var(--ease);
  }
  .ui-toggle-md .knob {
    width: 18px;
    height: 18px;
  }
  .ui-toggle-sm .knob {
    width: 14px;
    height: 14px;
  }
  .ui-toggle-md.on .knob {
    transform: translateX(16px);
  }
  .ui-toggle-sm.on .knob {
    transform: translateX(14px);
  }

  /**
   * 命中区扩到 28×28（无障碍基线）。
   *
   * 开关本体只有 38×22，视觉高度不够 28px，所以用 `::after` 撑开命中区，
   * 不影响布局（`position:absolute` + `pointer-events`）。
   */
  .ui-toggle::after {
    content: '';
    position: absolute;
    top: 50%;
    left: 50%;
    width: 28px;
    height: 28px;
    transform: translate(-50%, -50%);
  }
</style>
