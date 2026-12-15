<script lang="ts">
  /**
   * 导出形式选择（Stage 4C · 紧凑 Radio 行）。
   *
   * 2026-12-16：从三张纵向大卡压成三行紧凑 Radio（每行 30px，左侧 Check 圆标）。
   * 每行常驻「档名 + 一行代价短语」——选之前就能横向比较，切换时行高不变；
   * 348px 右栏里不再被三张卡吃掉 ~180px 高度。
   *
   * 注意：`SegmentOption` 的 `hint` 是短代价短语，`title` 是完整说明（悬浮 + 无障碍）。
   */
  import Icon from '../Icon.svelte';
  import type { SegmentOption } from '../ui';

  /** `hint` 是行内短说明，`title` 是完整说明（悬浮 + 无障碍）。 */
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
      disabled={disabled || Boolean(opt.disabled)}
      title={opt.title}
      onclick={() => {
        if (active) return;
        onchange?.(opt.value);
      }}
    >
      <span class="mode-check" aria-hidden="true">
        {#if active}<Icon name="check" size={9} />{/if}
      </span>
      <span class="mode-title">{opt.label}</span>
      {#if opt.hint || opt.title}
        <span class="mode-hint">{opt.hint || opt.title}</span>
      {/if}
    </button>
  {/each}
</div>

<style>
  .mode-cards {
    display: flex;
    flex-direction: column;
  }
  .mode-card {
    appearance: none;
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    width: 100%;
    height: 30px;
    padding: 0 var(--sp-4);
    border: 0;
    background: transparent;
    color: var(--ink);
    font: inherit;
    text-align: left;
    cursor: default;
    transition: background var(--dur-fast) var(--ease);
  }
  .mode-card + .mode-card {
    border-top: 0.5px solid var(--line-2);
  }
  .mode-card:hover:not(:disabled):not(.active) {
    background: var(--row-hover);
  }
  .mode-card.active {
    background: var(--accent-soft);
  }
  .mode-card:disabled {
    opacity: 0.5;
  }
  .mode-card:focus-visible {
    outline: 2px solid var(--accent-ring);
    outline-offset: -2px;
  }
  .mode-check {
    flex: 0 0 auto;
    width: 14px;
    height: 14px;
    border-radius: 50%;
    border: 1.5px solid var(--line-strong);
    display: grid;
    place-items: center;
    color: var(--on-accent);
  }
  .mode-card.active .mode-check {
    border-color: var(--accent);
    background: var(--accent);
  }
  .mode-title {
    flex: 0 0 auto;
    font-size: 12.5px;
    line-height: 17px;
    white-space: nowrap;
  }
  .mode-card.active .mode-title {
    font-weight: 600;
    color: var(--accent-text);
  }
  .mode-hint {
    flex: 1 1 auto;
    min-width: 0;
    font-size: 11px;
    line-height: 15px;
    color: var(--ink-3);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .mode-card.active .mode-hint {
    color: var(--accent-text);
    opacity: 0.82;
  }
</style>
