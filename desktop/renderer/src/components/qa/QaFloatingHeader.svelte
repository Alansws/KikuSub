<script lang="ts">
  import Icon from '../Icon.svelte';
  import { MacButton } from '../ui';
  import { qaView, type QaSource } from '../../lib/qaView.svelte';
  import { handoff, refreshHandoff } from '../../lib/handoff.svelte';
  import { refreshQa, setQaFloating, toggleQaPanel } from '../../lib/store.svelte';

  let {
    detached,
    hasItems,
    timelineCount,
    total,
    viewDone,
    viewTotal,
    viewPending,
    onHeadPointerDown,
    onHeaderDblClick,
    onJumpNext,
    onResetFloat,
  }: {
    detached: boolean;
    hasItems: boolean;
    timelineCount: number;
    total: number;
    viewDone: number;
    viewTotal: number;
    viewPending: number;
    onHeadPointerDown: (e: PointerEvent) => void;
    onHeaderDblClick: (e: MouseEvent) => void;
    onJumpNext: () => void;
    onResetFloat: () => void;
  } = $props();

  const source: QaSource = $derived(qaView.source);
</script>

<header
  class="qa-head grabbable"
  class:bare={detached || !hasItems}
  role="group"
  aria-label="质检浮窗标题栏，可拖动"
  title="拖动标题栏移动浮窗；双击恢复默认位置和大小"
  onpointerdown={onHeadPointerDown}
  ondblclick={onHeaderDblClick}
>
  <span class="qa-mark" class:off={detached}>
    <Icon name={detached ? 'doc' : 'search'} size={12} />
  </span>
  <div class="qa-title">
    <span class="title">质检待核</span>
    <span class="meta">
      {#if source === 'timeline'}
        {timelineCount ? `${timelineCount} 处 · 随字幕实时更新` : '通过 · 没有物理时间轴问题'}
      {:else if source === 'handoff'}
        {handoff.total ? `${handoff.pending} 待核 · ${handoff.resolved} 已解决` : '没有待交接的人耳片段'}
      {:else if detached}
        已暂停 · 字幕不是转写结果
      {:else if total}
        {viewDone} / {viewTotal} 已核对 · {viewPending} 待核
      {:else}
        还没有可核对的结果
      {/if}
    </span>
  </div>
  {#if source === 'listen'}
    <MacButton
      variant="ghost"
      size="sm"
      icon
      onclick={onJumpNext}
      disabled={!viewPending || detached}
      title="定位到下一条待核"
      ariaLabel="定位到下一条待核"
    >
      <Icon name="play" size={10} />
    </MacButton>
    <MacButton variant="ghost" size="sm" icon onclick={() => refreshQa()} title="刷新队列" ariaLabel="刷新队列">
      <Icon name="refresh" size={11} />
    </MacButton>
  {:else if source === 'handoff'}
    <MacButton
      variant="ghost"
      size="sm"
      icon
      onclick={() => void refreshHandoff()}
      title="刷新人耳交接队列"
      ariaLabel="刷新人耳交接队列"
    >
      <Icon name="refresh" size={11} />
    </MacButton>
  {/if}
  <MacButton
    variant="ghost"
    size="sm"
    icon
    onclick={() => setQaFloating(false)}
    title="停靠到右侧检查器"
    ariaLabel="停靠到右侧检查器"
  >
    <Icon name="sidebar" size={11} />
  </MacButton>
  <MacButton
    variant="ghost"
    size="sm"
    icon
    onclick={onResetFloat}
    title="归位（恢复默认位置和大小）"
    ariaLabel="归位"
  >
    <Icon name="target" size={11} />
  </MacButton>
  <MacButton
    variant="ghost"
    size="sm"
    icon
    onclick={() => toggleQaPanel(false)}
    title="关闭浮窗（Esc）"
    ariaLabel="关闭质检浮窗"
  >
    <Icon name="close" size={11} />
  </MacButton>
</header>

<style>
  .qa-head {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding: 10px 10px 9px var(--sp-3);
    flex: 0 0 auto;
    cursor: default;
  }
  .qa-head.grabbable {
    cursor: grab;
    touch-action: none;
  }
  :global(.qa-panel.dragging) .qa-head {
    cursor: grabbing;
  }
  .qa-head.bare {
    box-shadow: inset 0 -1px 0 var(--separator-soft);
  }
  .qa-mark {
    width: 24px;
    height: 24px;
    flex: 0 0 24px;
    border-radius: 7px;
    background: var(--accent-soft);
    color: var(--accent);
    display: grid;
    place-items: center;
  }
  .qa-mark.off {
    background: var(--fill);
    color: var(--ink-3);
  }
  .qa-title {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: 1px;
  }
  .title {
    font-size: 13px;
    line-height: 17px;
    font-weight: 600;
  }
  .meta {
    font-size: 11.5px;
    line-height: 15px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
</style>
