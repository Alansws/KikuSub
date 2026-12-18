<script lang="ts">
  import type { Snippet } from 'svelte';
  import InfoTooltip from './InfoTooltip.svelte';

  let {
    label,
    sublabel = '',
    info = '',
    labelClass = '',
    compact = false,
    align = 'center',
    clickable = false,
    nowrap = false,
    settingId = '',
    onclick = undefined,
    leading = undefined,
    below = undefined,
    children,
  }: {
    label: string;
    sublabel?: string;
    info?: string;
    labelClass?: string;
    compact?: boolean;
    align?: 'center' | 'start';
    clickable?: boolean;
    /**
     * 强制单行（2026-12 前端优化 · A4）。
     *
     * **默认 false**：全局保持 `flex-wrap: wrap` 兜底 —— 宁可折行也不裁切。
     * `InsetRow` 全站有 73 处使用，设置窗最窄 600px，一刀切成 nowrap 会让
     * 某些行**向右裁切溢出**。
     *
     * 只给「文案已经收窄、确认能单行」的行开 —— 目前只有导出页那几行。
     */
    nowrap?: boolean;
    settingId?: string;
    onclick?: (e: MouseEvent) => void;
    leading?: Snippet;
    below?: Snippet;
    children?: Snippet;
  } = $props();
</script>

{#if clickable}
  <button
    type="button"
    class="ui-row ui-row-btn ui-row-{align}"
    class:ui-row-compact={compact}
    class:ui-row-nowrap={nowrap}
    data-setting-id={settingId || undefined}
    {onclick}
  >
    <div class="ui-row-left">
      {#if leading}
        <div class="ui-row-leading">{@render leading()}</div>
      {/if}
      <div class="ui-row-labels">
        <span class="ui-row-label {labelClass}">{label}</span>
        {#if sublabel}
          <span class="ui-row-sub">{sublabel}</span>
        {/if}
      </div>
    </div>
    <div class="ui-row-right">
      {@render children?.()}
    </div>
  </button>
{:else}
  <div
    class="ui-row ui-row-{align}"
    class:ui-row-compact={compact}
    class:ui-row-nowrap={nowrap}
    data-setting-id={settingId || undefined}
  >
    <div class="ui-row-left">
      {#if leading}
        <div class="ui-row-leading">{@render leading()}</div>
      {/if}
      <div class="ui-row-labels">
        <span class="ui-row-title-line">
          <span class="ui-row-label {labelClass}">{label}</span>
          {#if info}
            <InfoTooltip text={info} />
          {/if}
        </span>
        {#if sublabel}
          <span class="ui-row-sub">{sublabel}</span>
        {/if}
      </div>
    </div>
    <div class="ui-row-right">
      {@render children?.()}
    </div>
    {#if below}
      <div class="ui-row-below">{@render below()}</div>
    {/if}
  </div>
{/if}

<style>
  .ui-row {
    position: relative;
    display: flex;
    justify-content: space-between;
    flex-wrap: wrap;
    gap: var(--sp-3);
    row-gap: 6px;
    min-height: 40px;
    padding: var(--sp-2) var(--sp-4);
    box-sizing: border-box;
    width: 100%;
  }
  .ui-row-compact {
    min-height: 36px;
    padding: 6px var(--sp-4);
  }
  .ui-row-center {
    align-items: center;
  }
  .ui-row-start {
    align-items: flex-start;
  }

  .ui-row-btn {
    appearance: none;
    border: 0;
    background: transparent;
    text-align: left;
    font: inherit;
    color: inherit;
    cursor: default;
    transition: background var(--dur-fast) var(--ease);
  }
  .ui-row-btn:hover {
    background: var(--row-hover);
  }
  .ui-row-btn:focus-visible {
    outline: 2px solid var(--accent-ring);
    outline-offset: -2px;
  }

  .ui-row-left {
    display: flex;
    align-items: center;
    gap: 10px;
    min-width: 0;
    flex: 1 1 160px;
  }
  .ui-row-leading {
    display: inline-flex;
    align-items: center;
    flex: 0 0 auto;
    color: var(--ink-2);
  }
  .ui-row-labels {
    display: flex;
    flex-direction: column;
    gap: 2px;
    min-width: 0;
  }
  .ui-row-title-line {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    min-width: 0;
  }
  .ui-row-label {
    font-size: var(--fs-ui);
    font-weight: 450;
    line-height: 18px;
    color: var(--ink);
  }
  .ui-row-sub {
    font-size: 11px;
    line-height: 15px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }

  .ui-row-right {
    display: inline-flex;
    align-items: center;
    justify-content: flex-end;
    flex-wrap: wrap;
    gap: var(--sp-2);
    flex: 1 1 auto;
    min-width: 0;
    max-width: 100%;
  }
  .ui-row-below {
    flex: 1 0 100%;
    width: 100%;
    min-width: 0;
  }

  /**
   * 单行模式（A4）：只给「文案已收窄、确认能单行」的行开。
   *
   * 全局默认仍是 `flex-wrap: wrap` 兜底 —— 宁可折行也不向右裁切。
   */
  .ui-row-nowrap .ui-row-left,
  .ui-row-nowrap .ui-row-right {
    flex-wrap: nowrap;
  }
  .ui-row-nowrap .ui-row-left {
    flex: 0 1 auto;
  }
  .ui-row-nowrap .ui-row-right {
    flex: 0 0 auto;
  }
  .ui-row-nowrap .ui-row-label {
    white-space: nowrap;
  }
</style>
