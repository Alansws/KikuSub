<script lang="ts">
  import { untrack } from 'svelte';
  /**
   * 导出范围胶囊（2026-12-10 重做）。
   *
   * 旧版把「选了几个章节 / 合并还是分章 / 命中几条」三件事塞进一个 190px 的胶囊，
   * 结果被截断成 `2 个章节（分章）· 982…`——被吃掉的正好是唯一的量化信息，
   * 而且「分章」是导出**行为**，混在范围标签里，改它还得点开弹层找开关。
   *
   * 现在拆成两层，各回答一个问题：
   * - 左半：**导哪些**（`全片` / `章节二` / `章节二 + 章节三` / `自定义 …`），
   *   单击展开章节多选；
   * - 右半：**怎么出**（`合并 | 分章` 二段控件），只在选中 ≥2 章时出现。
   *
   * 条数与时长移进弹层头部摘要和胶囊的 `title`，不再挤在胶囊里。
   * 胶囊长在深色舞台卡片头上，所以整套取 `--hud-*` 令牌，不用浅色主题的 well/raise。
   */
  import Icon from '../Icon.svelte';
  import { SegmentedControl, ToggleSwitch, type SegmentOption } from '../ui';
  import { anchorPopover } from '../../lib/popoverAnchor';
  import { chapters, loadChapters } from '../../lib/chapters.svelte';
  import { app, exporter, setExportClip, setExportSplitByChapter } from '../../lib/store.svelte';
  import { formatClock, isFullClip } from '../../lib/clipRange';
  import {
    chaptersWithCues,
    scopeChipLabel,
    scopeForChapterSelection,
    scopeSummary,
    toggleChapterSelection,
  } from '../../lib/exportSegments';

  let open = $state(false);
  let triggerEl = $state<HTMLButtonElement | null>(null);
  const selectedIds = $derived(
    exporter.clip.segments?.map((item) => item.chapterId || '').filter(Boolean) ?? [],
  );
  const available = $derived(chaptersWithCues(chapters.marks));
  const chipLabel = $derived(scopeChipLabel(exporter.clip, { formatClock }));
  const chipTitle = $derived(
    scopeSummary(exporter.clip, {
      marks: chapters.marks,
      cueCount: app.cues.length,
      duration: app.media?.duration ?? 0,
      formatClock,
    }),
  );
  const segCount = $derived(exporter.clip.segments?.length ?? 0);
  const isCustom = $derived(!isFullClip(exporter.clip) && segCount === 0);
  const hasScope = $derived(!isFullClip(exporter.clip) || segCount > 0);
  const splitOptions: SegmentOption[] = [
    { value: 'merge', label: '合并', title: '多个章节合成一个文件，按顺序拼接' },
    { value: 'split', label: '分章', title: '每个章节各出一个文件' },
  ];

  $effect(() => {
    void app.media?.id;
    // untrack：loadChapters 会读写 chapters 状态，直接调用会被 $effect 追踪成刷新循环。
    untrack(() => void loadChapters());
  });

  // 只有「有字幕的章节」能被勾选：先跳过没做字幕的章节再优化，是清单里的明确要求。
  function coverageText(mark: (typeof chapters.marks)[number]): string {
    const total = mark.coverage?.cue_count ?? 0;
    if (!total) return '无字幕';
    const translated = mark.coverage?.translated_count ?? 0;
    return translated >= total ? `${total} 条 · 已译` : `${total} 条`;
  }

  function toggle(id: string) {
    const nextIds = toggleChapterSelection(selectedIds, id);
    setExportClip(scopeForChapterSelection(chapters.marks, nextIds));
  }

  function selectAllWithCues() {
    const ids = available.map((mark) => mark.id);
    setExportClip(scopeForChapterSelection(chapters.marks, ids));
  }
</script>

<div class="scope-popover">
  <!-- 一个视觉上的胶囊，内部两个独立可点区：范围（左）+ 合并/分章（右）。 -->
  <div class="scope-bar" class:scoped={hasScope} class:custom={isCustom}>
    <button
      class="scope-main"
      type="button"
      aria-expanded={open}
      aria-label="选择导出范围"
      bind:this={triggerEl}
      title={chipTitle}
      onclick={() => (open = !open)}
    >
      <Icon name="chapters" size={12} />
      <span class="scope-text">{chipLabel}</span>
      {#if segCount > 1}
        <span class="scope-count mono">{segCount}</span>
      {/if}
      <Icon name="chevron-down" size={10} />
    </button>

    {#if segCount > 1}
      <span class="scope-sep" aria-hidden="true"></span>
      <div class="scope-split">
        <SegmentedControl
          size="sm"
          tone="hud"
          value={exporter.splitByChapter ? 'split' : 'merge'}
          options={splitOptions}
          ariaLabel="多章合并或按章拆分"
          onchange={(v) => setExportSplitByChapter(v === 'split')}
        />
      </div>
    {/if}
  </div>

  {#if open}
    <!--
      浮层必须 portal 到 body：卡片头（`.monitor-top`）在 `overflow: hidden` 的舞台里，
      直接 `position: absolute` 会被裁掉下半截（2026-12-10 的同类事故）。
      位置与层级交给 `anchorPopover`，组件里**不许再写 position / z-index**。
    -->
    <div
      class="scope-panel"
      role="dialog"
      aria-label="选择导出章节"
      use:anchorPopover={{
        anchor: () => triggerEl,
        align: 'left',
        width: 380,
        onOutside: () => (open = false),
        onEscape: () => (open = false),
      }}
    >
      <header>
        <div class="scope-head-text">
          <b>导出范围</b>
          <span class="scope-head-sum mono">{chipTitle}</span>
        </div>
        <button type="button" class="quiet" onclick={selectAllWithCues}>
          全选（{available.length}）
        </button>
      </header>
      {#if available.length}
        <div class="chapter-list">
          {#each available as mark (mark.id)}
            <button
              type="button"
              class="chapter-row"
              class:selected={selectedIds.includes(mark.id)}
              aria-pressed={selectedIds.includes(mark.id)}
              onclick={() => toggle(mark.id)}
            >
              <span class="check">{selectedIds.includes(mark.id) ? '✓' : ''}</span>
              <span class="chapter-name">{mark.title}</span>
              <span class="chapter-time">{formatClock(mark.start)}–{formatClock(mark.end || 0)}</span>
              <span class="coverage" class:empty={!(mark.coverage?.cue_count ?? 0)}>{coverageText(mark)}</span>
            </button>
          {/each}
        </div>
      {:else}
        <p class="scope-empty">还没有带字幕的章节。可在核对台添加章节标记。</p>
      {/if}
      <div class="scope-footer">
        <label>
          <ToggleSwitch
            size="sm"
            checked={exporter.splitByChapter}
            ariaLabel="按章拆成多个文件"
            onclick={() => setExportSplitByChapter(!exporter.splitByChapter)}
          />按章拆成多个文件
        </label>
        <button
          type="button"
          class="quiet"
          title="清除自定义选区与章节勾选，回到整片（波形视野同时还原）"
          onclick={() => {
            setExportClip({ start: 0, end: 0, label: '' });
            // 点完就收起：旧实现弹层留在原地，用户以为没生效。
            open = false;
          }}
        >
          重置全片
        </button>
      </div>
    </div>
  {/if}
</div>

<style>
  .scope-popover {
    position: relative;
    min-width: 0;
  }
  /* 深色舞台上的胶囊：和 .guide-btn 同一套皮肤，不再是「白胶囊浮在黑底上」。 */
  .scope-bar {
    display: inline-flex;
    align-items: center;
    height: 28px;
    padding: 0 3px 0 0;
    border: 1px solid var(--hud-border);
    border-radius: 8px;
    background: rgba(255, 255, 255, 0.06);
    color: var(--hud-ink);
    min-width: 0;
    max-width: 100%;
  }
  .scope-bar.scoped {
    border-color: color-mix(in srgb, var(--accent) 52%, transparent);
    background: color-mix(in srgb, var(--accent) 16%, transparent);
  }
  .scope-bar.custom {
    border-style: dashed;
  }
  .scope-main {
    appearance: none;
    display: inline-flex;
    align-items: center;
    gap: 6px;
    height: 26px;
    min-width: 0;
    padding: 0 5px 0 var(--sp-2);
    border: 0;
    border-radius: 6px;
    background: transparent;
    color: inherit;
    font: inherit;
    font-size: 12px;
    cursor: pointer;
  }
  .scope-main:hover {
    background: rgba(255, 255, 255, 0.1);
  }
  .scope-text {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    max-width: 196px;
  }
  .scope-count {
    font-size: var(--fs-label);
    line-height: 1;
    padding: 2px 5px;
    border-radius: 99px;
    background: rgba(255, 255, 255, 0.18);
    color: var(--hud-ink);
  }
  .scope-sep {
    width: 1px;
    height: 14px;
    margin: 0 var(--sp-1) 0 1px;
    background: var(--hud-border);
    flex: 0 0 auto;
  }
  .scope-split {
    flex: 0 0 auto;
  }

  /* 宽度与定位由 `anchorPopover` 负责（portal 到 body）：这里只描述外观。 */
  /*
    portal 到 body 之后不再继承卡片头的 `[data-theme]` 上下文，所以表面/文字/分隔线
    全部显式取令牌，避免出现「深底深字」看不见（2026-12 实测过一次）。
  */
  .scope-panel {
    width: min(380px, calc(100vw - 40px));
    padding: var(--sp-3);
    border: 1px solid var(--line-2);
    border-radius: 12px;
    background: var(--raise);
    box-shadow: var(--shadow-pop);
    color: var(--ink);
  }
  .scope-panel b {
    color: var(--ink);
    font-size: 12.5px;
  }
  header,
  .scope-footer {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
  }
  header {
    padding: 2px 2px 10px;
    font-size: 13px;
  }
  .scope-head-text {
    display: flex;
    align-items: baseline;
    gap: var(--sp-2);
    min-width: 0;
  }
  .scope-head-sum {
    color: var(--ink-3);
    font-size: 11px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .quiet {
    flex: 0 0 auto;
    padding: var(--sp-1) var(--sp-1);
    border: 0;
    background: transparent;
    color: var(--accent);
    font: inherit;
    font-size: 11px;
    cursor: pointer;
  }
  .chapter-list {
    max-height: 250px;
    overflow: auto;
    display: grid;
    gap: 3px;
  }
  .chapter-row {
    display: grid;
    grid-template-columns: 18px minmax(0, 1fr) auto auto;
    align-items: center;
    gap: 7px;
    padding: 7px var(--sp-1);
    border: 0;
    border-radius: 7px;
    background: transparent;
    color: var(--ink-2);
    text-align: left;
    font: inherit;
    font-size: 11px;
    cursor: pointer;
  }
  .chapter-row:hover {
    background: var(--well);
  }
  .chapter-row.selected {
    background: color-mix(in srgb, var(--accent) 12%, var(--raise));
    color: var(--ink);
  }
  .check {
    width: 15px;
    height: 15px;
    display: grid;
    place-items: center;
    border: 1px solid var(--line-2);
    border-radius: 4px;
    color: var(--accent);
    font-weight: 700;
  }
  .selected .check {
    border-color: var(--accent);
  }
  .chapter-name {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .chapter-time,
  .coverage {
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }
  .scope-footer {
    margin-top: 10px;
    padding-top: 9px;
    border-top: 1px solid var(--line);
    font-size: 11px;
  }
  .scope-footer label {
    display: flex;
    gap: var(--sp-1);
    align-items: center;
  }
  .scope-empty {
    margin: var(--sp-2) 2px;
    color: var(--ink-3);
    font-size: 12px;
  }
  .mono {
    font-family: var(--font-mono);
    font-variant-numeric: tabular-nums;
  }
</style>
