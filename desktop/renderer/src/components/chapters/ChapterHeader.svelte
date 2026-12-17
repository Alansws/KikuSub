<script lang="ts">
  import Icon from '../Icon.svelte';
  import { IconButton, MacButton, PopoverControl } from '../ui';
  import type { ChapterGap, ChapterMark } from '../../lib/api';
  import { formatClock } from '../../lib/clipRange';
  import {
    addChapterFromGap,
    chapters,
    renumberChapters,
    splitChapterAtPlayhead,
  } from '../../lib/chapters.svelte';
  import { play } from '../../lib/store.svelte';
  import { tcShort } from '../../lib/time';

  let {
    rangeCount,
    pointCount,
    hasSelection,
    splittableAtPlayhead,
    suggestedGap,
    hasDraft,
    composeOpen = $bindable(false),
    moreOpen = $bindable(false),
    onToggleCompose,
    onAddRange,
    onStartIoDraft,
    onOpenManual,
    onAddPoint,
    compactDur,
  }: {
    rangeCount: number;
    pointCount: number;
    hasSelection: boolean;
    splittableAtPlayhead: ChapterMark | null;
    suggestedGap: ChapterGap | null;
    hasDraft: boolean;
    composeOpen?: boolean;
    moreOpen?: boolean;
    onToggleCompose: () => void;
    onAddRange: () => void;
    onStartIoDraft: () => void;
    onOpenManual: () => void;
    onAddPoint: () => void;
    compactDur: (seconds: number) => string;
  } = $props();

  function fromMenu(action: () => void) {
    moreOpen = false;
    action();
  }
</script>

<header class="panel-head">
  <div class="head-left">
    <b>章节</b>
    <span class="count" title="区间章节会写入导出容器；时刻点是独立书签，不切分章节、不充数">
      {rangeCount} 章{#if pointCount} · {pointCount} 点{/if}
      {#if chapters.layoutCount && chapters.layoutCount !== rangeCount}
        · 导出 {chapters.layoutCount} 段
      {/if}
    </span>
  </div>
  <div class="head-acts">
    <MacButton
      variant={composeOpen ? 'secondary' : 'primary'}
      size="sm"
      class="new-chapter-btn"
      active={composeOpen}
      ariaExpanded={composeOpen}
      onclick={onToggleCompose}
      title="新建章节（回车保存，更多方式见 ⋯）"
    >
      <Icon name="plus" size={11} /> 新建章节
    </MacButton>
    <PopoverControl
      bind:open={moreOpen}
      align="right"
      width={228}
      variant="menu"
      panelClass="chapter-menu"
      ariaLabel="更多章节操作"
      onclose={() => (moreOpen = false)}
    >
      {#snippet trigger({ open: isOpen, toggle })}
        <IconButton
          class="chapter-more"
          label="更多章节操作"
          hint="选区新建 / 标起止 / 时刻点 / 重排"
          active={isOpen}
          ariaExpanded={isOpen}
          onclick={toggle}
        >
          <Icon name="more" size={13} />
        </IconButton>
      {/snippet}
      {#snippet children()}
        <div class="chapter-menu-inner" role="menu" aria-label="更多章节操作">
          <button
            type="button"
            class="cm-item"
            role="menuitem"
            disabled={chapters.saving || !hasSelection}
            onclick={() => fromMenu(onAddRange)}
            title={hasSelection
              ? '把当前波形选区直接建为区间章节'
              : '先在波形上框选一段（或先播放并拖选）'}
          >
            <Icon name="range" size={12} />
            <span class="cm-label">用选区新建</span>
            <span class="cm-sub">{hasSelection ? '当前选区' : '未框选'}</span>
          </button>
          <button
            type="button"
            class="cm-item"
            role="menuitem"
            disabled={chapters.saving}
            onclick={() => fromMenu(onStartIoDraft)}
            title="以当前播放头为入点启动标起止草稿（快捷键 I / O）"
          >
            <Icon name="flag" size={12} />
            <span class="cm-label">标起止新建</span>
            <span class="cm-sub">I / O</span>
          </button>
          <button
            type="button"
            class="cm-item"
            role="menuitem"
            disabled={chapters.saving}
            onclick={onOpenManual}
            title="直接输入起止时间新建章节"
          >
            <Icon name="pencil" size={12} />
            <span class="cm-label">手填起止</span>
          </button>
          <div class="cm-sep" role="separator"></div>
          <button
            type="button"
            class="cm-item"
            role="menuitem"
            disabled={chapters.saving}
            onclick={() => fromMenu(onAddPoint)}
            title="在当前播放头插入一个关键时刻点（快捷键 M）"
          >
            <Icon name="flag" size={12} />
            <span class="cm-label">插入时刻点</span>
            <span class="cm-sub">M</span>
          </button>
          {#if splittableAtPlayhead}
            <button
              type="button"
              class="cm-item"
              role="menuitem"
              disabled={chapters.saving}
              onclick={() => fromMenu(() => void splitChapterAtPlayhead(splittableAtPlayhead.id))}
              title={`在 ${tcShort(play.time)} 将「${splittableAtPlayhead.title}」一分为二`}
            >
              <Icon name="split" size={12} />
              <span class="cm-label">拆分「{splittableAtPlayhead.title}」</span>
            </button>
          {/if}
          {#if rangeCount >= 2}
            <button
              type="button"
              class="cm-item"
              role="menuitem"
              disabled={chapters.saving}
              onclick={() => fromMenu(() => void renumberChapters(true))}
              title="按时间升序重新编排自动模板编号（保留自定义章节名，⌘Z 可撤回）"
            >
              <Icon name="refresh" size={12} />
              <span class="cm-label">重排编号</span>
            </button>
          {/if}
          {#if suggestedGap && !hasDraft}
            <div class="cm-sep" role="separator"></div>
            <button
              type="button"
              class="cm-item"
              role="menuitem"
              disabled={chapters.saving}
              onclick={() => fromMenu(() => addChapterFromGap(suggestedGap))}
              title={`填入未划章空白段 ${formatClock(suggestedGap.start)}→${formatClock(suggestedGap.end)}`}
            >
              <Icon name="plus" size={12} />
              <span class="cm-label">补建空白段章节</span>
              <span class="cm-sub">{compactDur(suggestedGap.duration)}</span>
            </button>
          {/if}
        </div>
      {/snippet}
    </PopoverControl>
  </div>
</header>

{#if chapters.outOfOrderNumbers}
  <div class="order-banner" role="status">
    <span class="order-msg">
      <Icon name="warn" size={12} />
      编号与时间顺序倒挂
    </span>
    <MacButton
      variant="primary"
      size="sm"
      class="order-btn"
      disabled={chapters.saving}
      onclick={() => void renumberChapters(true)}
    >
      按时间重排编号
    </MacButton>
  </div>
{/if}

<style>
  .panel-head {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    justify-content: space-between;
  }
  .head-left {
    display: flex;
    align-items: baseline;
    gap: 6px;
    min-width: 0;
  }
  .panel-head b {
    font-size: 12px;
  }
  .count {
    font-size: 11px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }
  .head-acts {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    flex: 0 0 auto;
  }
  :global(.chapters-panel .new-chapter-btn) {
    height: 24px;
    padding: 0 var(--sp-2);
    gap: var(--sp-1);
    font-size: 11.5px;
  }
  :global(.chapters-panel .chapter-more) {
    width: 24px;
    height: 24px;
    font-size: 14px;
  }
  .chapter-menu-inner {
    display: flex;
    flex-direction: column;
    gap: 1px;
  }
  .cm-item {
    appearance: none;
    border: 0;
    background: transparent;
    color: var(--ink);
    font: inherit;
    font-size: 12px;
    width: 100%;
    height: 28px;
    padding: 0 var(--sp-2);
    border-radius: 4px;
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    text-align: left;
    cursor: default;
  }
  .cm-item:hover:not(:disabled) {
    background: var(--accent-soft);
    color: var(--accent-text);
  }
  .cm-item:disabled {
    opacity: 0.42;
  }
  .cm-label {
    flex: 1 1 auto;
    min-width: 0;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .cm-sub {
    flex: 0 0 auto;
    font-size: var(--fs-label);
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
  .cm-sep {
    height: 1px;
    margin: var(--sp-1) 6px;
    background: var(--line-2);
  }
  .order-banner {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 6px;
    padding: 6px var(--sp-2);
    border-radius: var(--rad-control);
    border: 1px solid color-mix(in srgb, var(--warn) 36%, transparent);
    background: var(--warn-soft);
  }
  .order-msg {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    font-size: 11px;
    font-weight: 500;
    color: var(--warn);
    white-space: nowrap;
  }
  :global(.chapters-panel .order-btn) {
    height: 22px;
    padding: 0 var(--sp-2);
    font-size: 11px;
    flex: none;
  }
</style>
