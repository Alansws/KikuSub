<script lang="ts">
  /**
   * 纯图标按钮（2026-12 前端设计规范 · §2.1 Icon 档 / R8）。
   *
   * ## 为什么要有这一层
   *
   * 全站有 52 处 `MacButton[icon]` 与一批裸图标 `<button>`。2026-12 复核发现：
   * 1 处缺 `title`（`LexiconLookupPopover.svelte:83`）、5 处缺 `aria-label`
   * （`ReviewTable` ×2、`ReviewWaveTrack`、`StyleMemoryView` ×2）。
   *
   * 这类缺口靠人眼审不出来——图标本身「看得见」，缺的只有屏幕阅读器和
   * 悬停提示。所以把 `label` 设成 **TypeScript 必填**：漏了就编译不过，
   * 不依赖任何人记得。
   *
   * ## 契约
   *
   * - `label` 必填，自动同时输出 `aria-label` 与 `title`；
   * - `hint` 可选，拼进 `title`（例如快捷键 `⌘Z`、长说明）；
   * - `active` 映射到 `aria-pressed` + 标准按压态（`--accent-soft`）；
   * - 正方形：`sm 24px` / `md 28px` / `lg 32px`，命中区 ≥ 28×28
   *   （`DESIGN.md` 无障碍基线）。
   */
  import type { Snippet } from 'svelte';
  import MacButton from './MacButton.svelte';

  let {
    label,
    hint = '',
    variant = 'ghost',
    size = 'sm',
    active = false,
    disabled = false,
    ariaHaspopup = undefined,
    ariaPressed = undefined,
    class: extraClass = '',
    onclick = undefined,
    children,
    ...rest
  }: {
    /** 无障碍名，同时作为 `title`。**必填**。 */
    label: string;
    /** 补充说明，拼进 `title`（快捷键 / 长解释）。 */
    hint?: string;
    variant?: 'ghost' | 'secondary' | 'toolbar';
    size?: 'sm' | 'md' | 'lg';
    active?: boolean;
    disabled?: boolean;
    ariaHaspopup?: 'menu' | 'listbox' | 'tree' | 'grid' | 'dialog' | boolean;
    ariaPressed?: boolean;
    class?: string;
    onclick?: (e: MouseEvent) => void;
    children?: Snippet;
  } & Record<string, unknown> = $props();

  const title = $derived(hint ? `${label}（${hint}）` : label);
  const resolvedAriaPressed = $derived(
    ariaPressed !== undefined
      ? ariaPressed
      : ariaHaspopup === 'menu'
        ? undefined
        : active
          ? true
          : undefined,
  );
</script>

<MacButton
  {variant}
  {size}
  {active}
  {disabled}
  icon
  {title}
  ariaLabel={label}
  {ariaHaspopup}
  ariaPressed={resolvedAriaPressed}
  class={extraClass}
  {onclick}
  {...rest}
>
  {@render children?.()}
</MacButton>

<style>
  /* 命中区说明：**不**用 ::after 外扩热区。
     密集工具行（检查器 348px 一行 6 枚 24px 按钮、间隔 4px）里外扩 2px
     会让相邻按钮的热区互相压住——点「聚焦」落到「导出」，比命中区小 4px
     严重得多。真正的 28px 基线靠 `size="md"`（28px）达成，由调用方按
     密度选择，这里不做隐式放大。 */
  :global(.ui-btn-icon) {
    flex: 0 0 auto;
  }
</style>
