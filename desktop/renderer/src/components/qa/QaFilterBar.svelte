<script lang="ts">
  import Icon from '../Icon.svelte';
  import { IconButton, MacButton, PopoverControl, SelectControl } from '../ui';
  import { app, refreshQa, setQaFloating } from '../../lib/store.svelte';
  import { refreshHandoff } from '../../lib/handoff.svelte';
  import {
    qaView,
    setQaChapter,
    type HandoffFilter,
    type ListenFilter,
    type ListenGroup,
    type QaSource,
    type TimelineFilter,
  } from '../../lib/qaView.svelte';

  let {
    mode,
    sourceOptions,
    timelineFilterChips,
    timelineDismissedCount,
    handoffPendingScoped,
    handoffResolvedScoped,
    handoffScopedLength,
    viewPending,
    viewDone,
    viewTotal,
    listenTotal,
    hasLowGroup,
    missCount,
    lowCount,
    effectiveGroup,
    chapterRanges,
    chapterFilterPills,
    chapterTotal,
    onSwitchSource,
  }: {
    mode: 'docked' | 'floating';
    sourceOptions: { value: QaSource; label: string; count: number; title: string }[];
    timelineFilterChips: { key: TimelineFilter; label: string; count: number }[];
    timelineDismissedCount: number;
    handoffPendingScoped: number;
    handoffResolvedScoped: number;
    handoffScopedLength: number;
    viewPending: number;
    viewDone: number;
    viewTotal: number;
    listenTotal: number;
    hasLowGroup: boolean;
    missCount: number;
    lowCount: number;
    effectiveGroup: ListenGroup;
    chapterRanges: { id: string; title: string }[];
    chapterFilterPills: { id: string; title: string; count: number }[];
    chapterTotal: number;
    onSwitchSource: (next: QaSource) => void;
  } = $props();

  let chapterPopOpen = $state(false);
  const currentChapterTitle = $derived(
    chapterRanges.find((c) => c.id === qaView.chapterId)?.title || '已选章节',
  );
</script>

<div class="qa-bar" class:floating-bar={mode === 'floating'}>
  <SelectControl
    class="qa-source"
    selectClass="qa-source-sel"
    size="sm"
    value={qaView.source}
    ariaLabel="质检来源"
    title="切换质检来源"
    onchange={(e) => onSwitchSource(e.currentTarget.value as QaSource)}
  >
    {#each sourceOptions as opt (opt.value)}
      <option value={opt.value} title={opt.title}>
        {opt.label}{opt.count ? ` (${opt.count})` : ''}
      </option>
    {/each}
  </SelectControl>

  <div class="qa-chips" role="group" aria-label="筛选">
    {#if qaView.source === 'timeline'}
      {#each timelineFilterChips as chip (chip.key)}
        <button
          type="button"
          class="qa-chip"
          class:active={qaView.timelineFilter === chip.key}
          aria-pressed={qaView.timelineFilter === chip.key}
          onclick={() => {
            qaView.timelineFilter = chip.key;
          }}
          title={`只看${chip.label}`}
        >
          {chip.label}{#if chip.count}<span class="qc">{chip.count}</span>{/if}
        </button>
      {/each}
      {#if timelineDismissedCount > 0}
        <button
          type="button"
          class="qa-chip dismissed-pill"
          class:active={qaView.timelineFilter === 'dismissed'}
          aria-pressed={qaView.timelineFilter === 'dismissed'}
          onclick={() => {
            qaView.timelineFilter =
              qaView.timelineFilter === 'dismissed' ? 'all' : 'dismissed';
          }}
          title="查看或恢复已忽略的时间轴提示"
        >
          已忽略 <span class="qc">{timelineDismissedCount}</span>
        </button>
      {/if}
    {:else if qaView.source === 'handoff'}
      {#each [
        { key: 'pending', label: '待核', count: handoffPendingScoped, title: '等待人耳听音确认的片段' },
        { key: 'resolved', label: '已解决', count: handoffResolvedScoped, title: '已处理完成的片段' },
        { key: 'all', label: '全部', count: handoffScopedLength, title: '查看全部交接记录' },
      ] as chip (chip.key)}
        <button
          type="button"
          class="qa-chip"
          class:active={qaView.handoffFilter === chip.key}
          aria-pressed={qaView.handoffFilter === chip.key}
          onclick={() => {
            qaView.handoffFilter = chip.key as HandoffFilter;
          }}
          title={chip.title}
        >
          {chip.label}{#if chip.count}<span class="qc">{chip.count}</span>{/if}
        </button>
      {/each}
    {:else}
      {#each [
        { key: 'pending', label: '待核', count: viewPending },
        { key: 'done', label: '已核', count: viewDone },
        { key: 'all', label: '全部', count: viewTotal },
      ] as chip (chip.key)}
        <button
          type="button"
          class="qa-chip"
          class:active={qaView.listenFilter === chip.key}
          aria-pressed={qaView.listenFilter === chip.key}
          onclick={() => {
            qaView.listenFilter = chip.key as ListenFilter;
          }}
          title={`核对状态：${chip.label}`}
        >
          {chip.label}{#if chip.count}<span class="qc">{chip.count}</span>{/if}
        </button>
      {/each}
    {/if}
  </div>

  {#if chapterRanges.length > 0 && app.cues.length}
    <PopoverControl
      bind:open={chapterPopOpen}
      align="right"
      width={228}
      panelClass="qa-chapter-pop"
      ariaLabel="按章节筛选"
    >
      {#snippet trigger({ open: isOpen, toggle })}
        {#if qaView.chapterId === 'all'}
          <IconButton
            class="qa-chapter-btn"
            label="按章节筛选"
            hint="全部章节"
            active={isOpen}
            onclick={toggle}
          >
            <Icon name="filter" size={13} />
          </IconButton>
        {:else}
          <MacButton
            variant="ghost"
            size="sm"
            class="qa-chapter-btn"
            active
            ariaLabel={`当前按章节筛选：${currentChapterTitle}，点击切换`}
            title={`当前按章节筛选：${currentChapterTitle}，点击切换`}
            onclick={toggle}
          >
            <Icon name="filter" size={13} />
            <span class="qa-chapter-name">{currentChapterTitle}</span>
          </MacButton>
        {/if}
      {/snippet}
      {#snippet children({ close })}
        <div class="chapter-pills" role="group" aria-label="按章节筛选">
          <button
            type="button"
            class="ch-pill"
            class:active={qaView.chapterId === 'all'}
            onclick={() => {
              setQaChapter('all');
              close();
            }}
          >
            全部 ({chapterTotal})
          </button>
          {#each chapterFilterPills as ch (ch.id)}
            <button
              type="button"
              class="ch-pill"
              class:active={qaView.chapterId === ch.id}
              onclick={() => {
                setQaChapter(ch.id);
                close();
              }}
              title={`${ch.title} (${ch.count})`}
            >
              {ch.title} ({ch.count})
            </button>
          {/each}
        </div>
      {/snippet}
    </PopoverControl>
  {/if}

  {#if mode === 'docked'}
    <div class="qa-tools">
      {#if qaView.source === 'handoff'}
        <IconButton
          class="qa-tool"
          label="刷新人耳交接队列"
          onclick={() => void refreshHandoff()}
        >
          <Icon name="refresh" size={11} />
        </IconButton>
      {:else if qaView.source === 'listen'}
        <IconButton class="qa-tool" label="刷新听写补漏队列" onclick={() => refreshQa()}>
          <Icon name="refresh" size={11} />
        </IconButton>
      {/if}
      <IconButton
        class="qa-tool"
        label="弹出为浮窗"
        hint="可拖到任意位置"
        onclick={() => setQaFloating(true)}
      >
        <Icon name="export" size={11} />
      </IconButton>
    </div>
  {/if}
</div>

{#if qaView.source === 'listen' && hasLowGroup}
  <div class="qa-subbar" role="group" aria-label="问题类型筛选">
    {#each [
      { key: 'all', label: '全部', count: listenTotal },
      { key: 'miss', label: '漏检', count: missCount },
      { key: 'low', label: '低置信', count: lowCount },
    ] as chip (chip.key)}
      <button
        type="button"
        class="qa-chip"
        class:active={effectiveGroup === chip.key}
        aria-pressed={effectiveGroup === chip.key}
        onclick={() => {
          qaView.listenGroup = chip.key as ListenGroup;
        }}
        title={`问题类型：${chip.label}`}
      >
        {chip.label}{#if chip.count}<span class="qc">{chip.count}</span>{/if}
      </button>
    {/each}
  </div>
{/if}

<style>
  .qa-bar {
    display: flex;
    align-items: center;
    gap: 6px;
    padding: var(--sp-2) var(--sp-2) 6px var(--sp-3);
    flex: 0 0 auto;
    min-width: 0;
    max-width: 100%;
    overflow: hidden;
    box-shadow: inset 0 -1px 0 var(--separator-soft);
  }
  .qa-bar.floating-bar {
    padding: var(--sp-1) var(--sp-2) 6px;
  }
  .qa-bar :global(.qa-source) {
    flex: 0 0 auto;
    max-width: 118px;
  }
  .qa-chips {
    flex: 1 1 auto;
    min-width: 0;
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    flex-wrap: nowrap;
    overflow-x: auto;
    overflow-y: hidden;
    scrollbar-width: none;
    -webkit-overflow-scrolling: touch;
    padding: 1px 0;
  }
  .qa-chips::-webkit-scrollbar {
    display: none;
  }
  .qa-chip {
    appearance: none;
    flex: 0 0 auto;
    display: inline-flex;
    align-items: center;
    gap: 3px;
    height: 24px;
    padding: 0 var(--sp-2);
    border: 1px solid transparent;
    border-radius: var(--rad-pill);
    background: var(--fill);
    color: var(--ink-2);
    font: inherit;
    font-size: var(--fs-label);
    line-height: 16px;
    font-weight: 500;
    white-space: nowrap;
    cursor: pointer;
    transition: background var(--dur-fast) var(--ease), color var(--dur-fast) var(--ease),
      border-color var(--dur-fast) var(--ease);
  }
  .qa-chip:hover {
    background: var(--fill-strong);
    color: var(--ink);
  }
  .qa-chip.active {
    background: var(--accent-soft);
    border-color: var(--accent-line);
    color: var(--accent-text);
    font-weight: 600;
  }
  .qa-chip .qc {
    font-family: var(--font-mono);
    font-size: var(--fs-label);
    font-variant-numeric: tabular-nums;
    opacity: 0.72;
  }
  .qa-subbar {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    padding: var(--sp-1) var(--sp-2) var(--sp-1) var(--sp-3);
    flex: 0 0 auto;
    min-width: 0;
    max-width: 100%;
    overflow: hidden;
    box-shadow: inset 0 -1px 0 var(--separator-soft);
  }
  .qa-bar :global(.qa-chapter-btn),
  .qa-bar :global(.qa-tool) {
    flex: 0 0 auto;
  }
  .qa-chapter-name {
    display: inline-block;
    max-width: 56px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    font-size: var(--fs-label);
  }
  .qa-tools {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    flex: 0 0 auto;
  }
  .chapter-pills {
    display: flex;
    flex-direction: column;
    gap: 2px;
    padding: 0;
    min-width: 0;
  }
  .ch-pill {
    appearance: none;
    border: 0;
    background: transparent;
    color: var(--ink-2);
    border-radius: 4px;
    padding: 0 var(--sp-2);
    height: 26px;
    font: inherit;
    font-size: 12px;
    line-height: 26px;
    text-align: left;
    cursor: pointer;
    font-variant-numeric: tabular-nums;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    transition: background var(--dur-fast) var(--ease), color var(--dur-fast) var(--ease);
  }
  .ch-pill:hover {
    background: var(--fill);
    color: var(--ink);
  }
  .ch-pill.active {
    background: var(--accent-soft);
    color: var(--accent-text);
    font-weight: 600;
  }
</style>
