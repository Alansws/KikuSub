<script lang="ts">
  /**
   * 统一外壳包裹的**原生 `<select>`**（2026-12 前端优化 · N2）。
   *
   * ## 为什么不是自造下拉框
   *
   * 原方案想仿 `PopoverControl` 用 HTML `portal` 重写 18 处下拉框。但自造下拉框要
   * 自己处理上下键、首字母检索、滚动关闭、焦点回退、视口翻转 —— 极易出暗病，
   * 还可能弄坏现有直接操作 `<select>` 的自动化测试。
   *
   * 改成「外壳包原生 select」之后：
   *
   * - 点开时弹出的是 **100% 真正的 macOS 原生菜单**（比 HTML div 更原生）；
   * - 键盘操作、VoiceOver、快捷键全部原生可用，**零 z-index / 焦点 / 键盘 bug**；
   * - 现有单测仍能取值：`<select>` 留在 DOM 里，且**保留原 class 名**
   *   （`.insp-select` / `.duo-select` / …）作兼容钩子。
   *
   * ## 规格
   *
   * `appearance: none` + 统一 `--raise` 底 / `--btn-line` 边 / `--shadow-btn` /
   * `--fs-ui` 字号 / `--rad-control` 圆角 + 自绘 chevron（`pointer-events: none`）。
   */
  import type { Snippet } from 'svelte';
  import Icon from '../Icon.svelte';

  let {
    value = $bindable(''),
    options = [],
    disabled = false,
    size = 'md',
    class: extraClass = '',
    selectClass = '',
    ariaLabel = undefined,
    title = undefined,
    onchange = undefined,
    children,
    ...rest
  }: {
    /** 选中值（绑定到 `<select>` 的 value）。 */
    value?: string;
    /** 选项列表；也可用默认插槽自己塞 `<option>`。 */
    options?: { value: string; label: string; disabled?: boolean }[];
    disabled?: boolean;
    /** `md` = 24px 高（默认）；`sm` = 20px 高。 */
    size?: 'md' | 'sm';
    /** 外壳的额外类名。 */
    class?: string;
    /**
     * **兼容钩子**：落在 `<select>` 元素自己身上的原类名。
     *
     * 现有 9 套皮肤各有各的类名（`.insp-select` / `.duo-select` / `.lang-sel` /
     * `.tts-select` / `.so-select` / `.select-row select` / `.preset-bar select` /
     * `.tpl-select` / `.clip-select`），自动化脚本可能按类名取值 ——
     * **不许删**（A2）。
     */
    selectClass?: string;
    ariaLabel?: string;
    title?: string;
    /**
     * 选中变化回调。事件类型收窄到「`currentTarget` 一定是 `<select>`」——
     * 否则每个调用点都得写 `(e.currentTarget as HTMLSelectElement).value`，
     * 12 处迁移下来就是 12 个多余的类型断言（2026-12 实测 svelte-check 报了 8 条）。
     */
    onchange?: (e: Event & { currentTarget: HTMLSelectElement }) => void;
    children?: Snippet;
  } & Record<string, unknown> = $props();
</script>

<span class="ui-select ui-select-{size} {extraClass}">
  <select
    class="ui-select-native {selectClass}"
    {disabled}
    {title}
    aria-label={ariaLabel}
    bind:value
    onchange={(e) => onchange?.(e as Event & { currentTarget: HTMLSelectElement })}
    {...rest}
  >
    {#if children}
      {@render children()}
    {:else}
      {#each options as option (option.value)}
        <option value={option.value} disabled={option.disabled}>{option.label}</option>
      {/each}
    {/if}
  </select>
  <span class="ui-select-chevron" aria-hidden="true">
    <Icon name="chevron-down" size={11} />
  </span>
</span>

<style>
  .ui-select {
    position: relative;
    display: inline-flex;
    align-items: center;
    min-width: 0;
    border-radius: var(--rad-control);
  }

  .ui-select-native {
    appearance: none;
    -webkit-appearance: none;
    width: 100%;
    min-width: 0;
    margin: 0;
    padding: 0 var(--sp-5) 0 var(--sp-2);
    border: 1px solid var(--btn-line);
    border-radius: var(--rad-control);
    background: var(--raise);
    box-shadow: var(--shadow-btn);
    color: var(--ink);
    font-family: var(--font-sans);
    font-size: var(--fs-ui);
    line-height: 1;
    text-overflow: ellipsis;
    cursor: default;
    transition:
      background var(--dur-fast) var(--ease),
      border-color var(--dur-fast) var(--ease);
  }
  .ui-select-md .ui-select-native {
    height: 24px;
  }
  .ui-select-sm .ui-select-native {
    height: 20px;
    font-size: var(--fs-sm);
  }
  .ui-select-native:hover:not(:disabled) {
    background: var(--raise-hover);
    border-color: var(--btn-line-hover);
  }
  .ui-select-native:focus-visible {
    outline: 2px solid var(--accent-ring);
    outline-offset: 1px;
  }
  .ui-select-native:disabled {
    opacity: 0.45;
    cursor: default;
  }
  /* 去掉 Chrome/Safari 的原生文字阴影，否则深色主题下有灰边 */
  .ui-select-native option {
    color: var(--ink);
    background: var(--raise);
  }

  .ui-select-chevron {
    position: absolute;
    right: 5px;
    top: 50%;
    transform: translateY(-50%);
    display: inline-flex;
    color: var(--ink-3);
    pointer-events: none;
  }
</style>
