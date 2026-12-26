<script lang="ts">
  import type { Snippet } from 'svelte';
  import InfoTooltip from './InfoTooltip.svelte';

  let {
    title = '',
    titleInfo = '',
    description = '',
    compact = false,
    /**
     * 标题右侧补一条细横线（2026-12-10）。
     *
     * 导出的检查器里分组是密集堆叠的：标题只有 11.5px 灰字，上下各 12/6px 间距，
     * 看起来像「浮在两块卡片缝里」而不是「一段的开头」。加一条贯穿到右边缘的
     * hairline 之后，标题有了光学锚点，分组边界一眼可辨——macOS 系统设置的
     * 分组标签就是这个做法。默认关闭，避免影响全站 73 处既有版式。
     */
    rule = false,
    headerAction = undefined,
    children,
  }: {
    title?: string;
    titleInfo?: string;
    description?: string;
    compact?: boolean;
    rule?: boolean;
    headerAction?: Snippet;
    children?: Snippet;
  } = $props();
</script>

<section class="ui-group" class:ui-group-compact={compact}>
  {#if title || headerAction}
    <div class="ui-group-head" class:ui-group-head-rule={rule}>
      {#if title}
        <h3 class="ui-group-title">{title}</h3>
      {/if}
      {#if titleInfo}
        <InfoTooltip text={titleInfo} />
      {/if}
      {#if rule}
        <span class="ui-group-rule" aria-hidden="true"></span>
      {/if}
      {#if headerAction}
        <div class="ui-group-action">
          {@render headerAction()}
        </div>
      {/if}
    </div>
  {/if}

  <div class="ui-group-card">
    {@render children?.()}
  </div>

  {#if description}
    <p class="ui-group-desc">{description}</p>
  {/if}
</section>

<style>
  .ui-group {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }

  .ui-group-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
    padding: 0 var(--sp-4);
    min-height: 18px;
  }
  /* 带 rule 时：标题贴左，横线吃掉剩余宽度，右端回到 16px 边距。 */
  .ui-group-head-rule {
    justify-content: flex-start;
    gap: var(--sp-2);
  }
  .ui-group-rule {
    flex: 1 1 auto;
    height: 0.5px;
    min-width: 12px;
    background: var(--line-2);
  }
  .ui-group-title {
    margin: 0;
    padding-bottom: 1px;
    font-size: 11.5px;
    font-weight: 600;
    line-height: 16px;
    letter-spacing: 0.01em;
    color: var(--ink-3);
    flex: 0 0 auto;
  }
  .ui-group-action {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
  }

  .ui-group-card {
    background: var(--surface);
    border-radius: var(--rad-card);
    box-shadow: var(--shadow-card);
    overflow: visible;
  }
  .ui-group-card > :global(:first-child) {
    border-top-left-radius: var(--rad-card);
    border-top-right-radius: var(--rad-card);
  }
  .ui-group-card > :global(:last-child) {
    border-bottom-left-radius: var(--rad-card);
    border-bottom-right-radius: var(--rad-card);
  }
  .ui-group-card > :global(.ui-row + .ui-row)::before {
    content: '';
    position: absolute;
    top: 0;
    left: var(--sp-4);
    right: 0;
    height: 0.5px;
    background: var(--line-2);
    pointer-events: none;
  }

  .ui-group-desc {
    margin: 0;
    padding: 0 var(--sp-4);
    font-size: 11px;
    line-height: 16px;
    color: var(--ink-3);
  }
</style>
