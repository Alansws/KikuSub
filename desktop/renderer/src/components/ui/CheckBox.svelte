<script lang="ts">
  /**
   * 方框勾选（2026-12 前端优化 · N3）。
   *
   * ## 与 `ToggleSwitch` 的分工
   *
   * 两者语义严格分开，**不要混用**：
   *
   * - `ToggleSwitch` = **开关语义**：「写入章节标记」「强 BGM 分离」——
   *   打开就是开，关掉就是关，没有中间态。
   * - `CheckBox` = **多选语义**：「只看改动」「只看差异」「按差异大小排」
   *   「严格条数一致」——可以勾也可以不勾，和别的选项并列。
   *
   * ## 实现
   *
   * 照搬 `components/QaPanel.svelte` 里已有的 `.check`（那段是全站唯一一处
   * 正确的方框勾选实现，但写在页面里、别的页面用不上）。
   *
   * 规格：16px / 圆角 5px / `--raise` 底 / `--line` 边 / 勾用 `--control-on`。
   */
  import Icon from '../Icon.svelte';

  let {
    checked = $bindable(false),
    /**
     * 半选态（2026-12-14 / T4）：表头「全选」在「选中一部分」时要显示减号。
     * 语义按 ARIA：`aria-checked="mixed"`，点一下仍然按 `checked` 的取反处理。
     */
    indeterminate = false,
    disabled = false,
    size = 'md',
    ariaLabel = undefined,
    title = undefined,
    onclick = undefined,
    ...rest
  }: {
    checked?: boolean;
    indeterminate?: boolean;
    disabled?: boolean;
    /** `md` = 16px（默认）；`sm` = 13px（表头 / 紧凑行）。 */
    size?: 'md' | 'sm';
    ariaLabel?: string;
    title?: string;
    onclick?: (e: MouseEvent) => void;
  } & Record<string, unknown> = $props();

  /**
   * 2026-12：**没给 `onclick` 时自己翻状态**。
   *
   * 之前只有传了 `onclick` 才会变——`<CheckBox bind:checked={x} />` 这种最自然的
   * 写法点下去毫无反应（`AiConfirmSheet` 的「本会话不再提示」就这么哑了一整版）。
   * 现在默认自翻，需要额外副作用（例如清空例句）时才传 `onclick` 自己接管。
   */
  function handleClick(e: MouseEvent) {
    if (disabled) return;
    if (onclick) onclick(e);
    else checked = !checked;
  }
</script>

<button
  type="button"
  class="ui-check ui-check-{size}"
  class:on={checked || indeterminate}
  class:mixed={indeterminate}
  role="checkbox"
  aria-checked={indeterminate ? 'mixed' : checked}
  aria-label={ariaLabel}
  {disabled}
  {title}
  onclick={handleClick}
  {...rest}
>
  {#if indeterminate}
    <Icon name="minus" size={size === 'sm' ? 9 : 10} />
  {:else if checked}
    <Icon name="check" size={size === 'sm' ? 9 : 10} />
  {/if}
</button>

<style>
  .ui-check {
    appearance: none;
    display: grid;
    place-items: center;
    flex: 0 0 auto;
    padding: 0;
    border-radius: 5px;
    border: 1px solid var(--line);
    background: var(--raise);
    color: var(--on-accent);
    cursor: default;
    transition:
      background var(--dur-fast) var(--ease),
      border-color var(--dur-fast) var(--ease),
      transform var(--dur-fast) var(--ease);
  }
  .ui-check-md {
    width: 16px;
    height: 16px;
  }
  .ui-check-sm {
    width: 13px;
    height: 13px;
    border-radius: 4px;
  }
  .ui-check:hover:not(:disabled) {
    border-color: var(--accent);
  }
  .ui-check:active:not(:disabled) {
    transform: scale(0.92);
  }
  .ui-check.on {
    background: var(--control-on);
    border-color: var(--control-on);
  }
  /* 半选：同底色、只是把勾换成减号（用户一眼能看出「选了一部分」）。 */
  .ui-check.mixed {
    background: var(--control-on);
    border-color: var(--control-on);
  }
  .ui-check:disabled {
    opacity: 0.45;
    cursor: default;
  }
  .ui-check:focus-visible {
    outline: 2px solid var(--accent-ring);
    outline-offset: 1px;
  }
</style>
