<script lang="ts">
  /**
   * 为什么不是分段控件：348px 的检查器里，「烧录硬字幕 / 软字幕 / 仅封装」三个
   * 标签字数 5/3/3，分段控件按内容自适应宽度 → 三段不等宽、切换时选中块宽度乱跳；
   * 而且 `InsetRow` 的左列 `flex: 1 1 160px` 会让右侧放不下，控件被挤到第二行
   * 右对齐（用户 2026-12-10 截图里那个「右边放不下就往下移」）。
   *
   * 改成分段选项卡后：标签在上、控件占满整行，**结构上不可能换行**。
   * 三张卡都常驻一行「代价」短语——**不是**只给选中项看：
   * ① 选之前就能横向比较（要不要重编码、多久出片）；
   * ② 切换时卡片高度不变，下面的「字幕轨 / 分辨率」不会跟着跳。
   */
  import type { SegmentOption } from '../ui';

  /** `hint` 是卡片里那一行短语，`title` 是完整说明（悬浮 + 无障碍）。 */
  type ModeCardOption = SegmentOption & { hint?: string };

  let {
    options = [],
    value = '',
    disabled = false,
    onchange,
  }: {
    options?: ModeCardOption[];
    value?: string;
    disabled?: boolean;
    onchange?: (value: string) => void;
  } = $props();
</script>

<div class="mode-cards" role="radiogroup" aria-label="导出形式">
  {#each options as opt (opt.value)}
    {@const active = opt.value === value}
    <button
      type="button"
      role="radio"
      aria-checked={active}
      class="mode-card"
      class:active
      {disabled}
      title={opt.title}
      onclick={() => {
        if (active) return;
        onchange?.(opt.value);
      }}
    >
      <span class="mode-text">
        <span class="mode-title">{opt.label}</span>
        {#if opt.hint || opt.title}
          <span class="mode-hint">{opt.hint || opt.title}</span>
        {/if}
      </span>
      <span class="mode-dot" aria-hidden="true"></span>
    </button>
  {/each}
</div>

<style>
  .mode-cards {
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .mode-card {
    appearance: none;
    display: flex;
    align-items: center;
    gap: 10px;
    width: 100%;
    padding: var(--sp-2) 10px var(--sp-2) var(--sp-3);
    border: 1px solid var(--btn-line);
    border-radius: var(--rad-control);
    background: var(--raise);
    color: var(--ink);
    font: inherit;
    text-align: left;
    cursor: default;
    transition:
      border-color var(--dur-fast) var(--ease),
      background var(--dur-fast) var(--ease);
  }
  .mode-card:hover:not(:disabled):not(.active) {
    border-color: var(--btn-line-hover);
    background: var(--raise-hover);
  }
  .mode-card.active {
    border-color: var(--accent);
    background: var(--accent-soft);
  }
  .mode-card:disabled {
    opacity: 0.5;
  }
  .mode-card:focus-visible {
    outline: 2px solid var(--accent-ring);
    outline-offset: 1px;
  }
  .mode-text {
    display: flex;
    flex-direction: column;
    gap: 2px;
    min-width: 0;
    flex: 1 1 auto;
  }
  .mode-title {
    font-size: 12.5px;
    line-height: 17px;
  }
  .mode-card.active .mode-title {
    font-weight: 550;
  }
  /* 后果说明最多两行：后端 hint 是一整句，超过就截断并交给 title 兜底。
     `text-wrap: pretty` 避免末行只剩「码。」这种孤字。 */
  .mode-hint {
    font-size: 11px;
    line-height: 15px;
    color: var(--ink-2);
    text-wrap: pretty;
    display: -webkit-box;
    -webkit-line-clamp: 2;
    -webkit-box-orient: vertical;
    overflow: hidden;
  }
  .mode-dot {
    flex: 0 0 auto;
    width: 14px;
    height: 14px;
    border-radius: 50%;
    border: 1.5px solid var(--line-strong);
    display: grid;
    place-items: center;
  }
  .mode-card.active .mode-dot {
    border-color: var(--accent);
  }
  .mode-card.active .mode-dot::after {
    content: '';
    width: 6px;
    height: 6px;
    border-radius: 50%;
    background: var(--accent);
  }
</style>
