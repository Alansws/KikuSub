<script lang="ts">
  /**
   * 空态原语（G7 收敛后只有两档）：
   *
   * - `page`：页面级空态，直接居中于 `--canvas`，不套整页白卡；40px 图标座 +
   *   15px 标题 + 一句说明 + ≤2 个动作。整页没有可操作内容时用它占住视觉中心，
   *   并由它承接本屏唯一的 primary 动作（顶栏同名动作相应降为 secondary）。
   * - `panel`：面板级空态，紧凑、无边框、≤1 个动作；用于弹窗 / 抽屉 / 检查器里
   *   的局部空数据，不再各自手写一套空态样式。
   *
   * 两档共用同一份语义结构（图标 → 标题 → 说明 → 提示 → 动作），页面只传内容。
   */
  import type { Snippet } from 'svelte';
  import Icon from '../Icon.svelte';

  let {
    icon = 'info',
    title,
    text = '',
    hint = '',
    size = 'page',
    actions = undefined,
  }: {
    icon?: string;
    title: string;
    text?: string;
    hint?: string;
    size?: 'page' | 'panel' | 'hero';
    actions?: Snippet;
  } = $props();
</script>

<div
  class="ui-empty"
  class:ui-empty-panel={size === 'panel'}
  class:ui-empty-hero={size === 'hero'}
  role="status"
>
  <span class="ui-empty-icon" aria-hidden="true">
    <Icon name={icon} size={size === 'hero' ? 28 : size === 'panel' ? 16 : 20} />
  </span>
  <div class="ui-empty-title">{title}</div>
  {#if text}
    <p class="ui-empty-text">{text}</p>
  {/if}
  {#if hint}
    <p class="ui-empty-hint">{hint}</p>
  {/if}
  {#if actions}
    <div class="ui-empty-actions">{@render actions()}</div>
  {/if}
</div>

<style>
  .ui-empty {
    flex: 1;
    min-height: 0;
    width: min(440px, 100%);
    margin: auto;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    text-align: center;
    gap: var(--sp-2);
    padding: var(--sp-8) var(--sp-6);
    color: var(--ink-2);
  }
  .ui-empty-panel {
    flex: 0 0 auto;
    width: 100%;
    margin: 0;
    gap: var(--sp-1);
    padding: var(--sp-3) var(--sp-2);
  }
  .ui-empty-icon {
    width: 40px;
    height: 40px;
    border-radius: var(--rad-card);
    display: grid;
    place-items: center;
    background: var(--accent-soft);
    color: var(--accent-text);
    margin-bottom: var(--sp-1);
    flex: 0 0 auto;
  }
  .ui-empty-panel .ui-empty-icon {
    width: 32px;
    height: 32px;
  }
  .ui-empty-title {
    font-size: 15px;
    line-height: 22px;
    font-weight: 600;
    color: var(--ink);
  }
  .ui-empty-panel .ui-empty-title {
    font-size: var(--fs-body);
    line-height: var(--lh-body);
  }
  .ui-empty-text {
    margin: 0;
    max-width: 420px;
    font-size: var(--fs-body);
    line-height: var(--lh-body);
    color: var(--ink-2);
  }
  .ui-empty-panel .ui-empty-text {
    font-size: var(--fs-sm);
    line-height: var(--lh-sm);
    color: var(--ink-3);
  }
  .ui-empty-hint {
    margin: 0;
    max-width: 420px;
    font-size: var(--fs-label);
    line-height: var(--lh-label);
    color: var(--ink-3);
  }
  .ui-empty-actions {
    display: flex;
    align-items: center;
    justify-content: center;
    flex-wrap: wrap;
    gap: var(--sp-2);
    margin-top: var(--sp-2);
  }
  .ui-empty-panel .ui-empty-actions {
    margin-top: var(--sp-1);
  }
  .ui-empty-hero {
    flex: 0 0 auto;
    margin: 0;
    width: min(520px, 100%);
    gap: var(--sp-3);
    padding: var(--sp-4) var(--sp-6) var(--sp-2);
  }
  .ui-empty-hero .ui-empty-icon {
    width: 60px;
    height: 60px;
    border-radius: var(--rad-sheet, 16px);
    margin-bottom: var(--sp-2);
  }
  .ui-empty-hero .ui-empty-title {
    font-size: var(--fs-display);
    line-height: 28px;
    font-weight: 600;
    letter-spacing: -0.015em;
  }
  .ui-empty-hero .ui-empty-text {
    font-size: 14px;
    line-height: 22px;
    max-width: 460px;
  }
  .ui-empty-hero .ui-empty-actions {
    margin-top: var(--sp-3);
  }
</style>
