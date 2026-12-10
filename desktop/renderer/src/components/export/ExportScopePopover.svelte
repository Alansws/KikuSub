<script lang="ts">
  import Icon from '../Icon.svelte';
  import ToggleSwitch from '../ui/ToggleSwitch.svelte';
  import { anchorPopover } from '../../lib/popoverAnchor';
  import { chapters, loadChapters } from '../../lib/chapters.svelte';
  import { app, exporter, setExportClip, setExportSplitByChapter } from '../../lib/store.svelte';
  import { formatClock, isFullClip } from '../../lib/clipRange';
  import {
    chaptersWithCues,
    scopeChipLabel,
    scopeForChapterSelection,
    toggleChapterSelection,
  } from '../../lib/exportSegments';

  let open = $state(false);
  let triggerEl = $state<HTMLButtonElement | null>(null);
  const selectedIds = $derived(exporter.clip.segments?.map((item) => item.chapterId || '').filter(Boolean) ?? []);
  const available = $derived(chaptersWithCues(chapters.marks));
  // 胶囊文案只从 `lib/exportSegments.ts` 拼：选中几个、合并还是分章、命中几条，
  // 全都读同一份状态（清单 §4.2 第 2 条的口径）。
  const chipLabel = $derived(
    scopeChipLabel(exporter.clip, {
      marks: chapters.marks,
      splitByChapter: exporter.splitByChapter,
      cueCount: app.cues.length,
      formatClock,
    }),
  );

  $effect(() => {
    void app.media?.id;
    void loadChapters();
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
  <button
    class="scope-trigger"
    type="button"
    aria-expanded={open}
    bind:this={triggerEl}
    onclick={() => (open = !open)}
  >
    <Icon name="scissors" size={13} />
    <span class="scope-text">{chipLabel}</span>
    <Icon name="chevron-down" size={11} />
  </button>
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
        width: 370,
        onOutside: () => (open = false),
        onEscape: () => (open = false),
      }}
    >
      <header>
        <b>选择导出章节</b>
        <button type="button" class="quiet" onclick={selectAllWithCues}>全选有字幕章节</button>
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
        <label><ToggleSwitch size="sm" checked={exporter.splitByChapter} ariaLabel="按章拆成多个文件" onclick={() => setExportSplitByChapter(!exporter.splitByChapter)} />按章拆成多个文件</label>
        <button type="button" class="quiet" onclick={() => setExportClip({ start: 0, end: 0, label: '' })}>重置全片</button>
      </div>
    </div>
  {/if}
</div>

<style>
  .scope-popover { position: relative; min-width: 0; }
  .scope-trigger { display:flex; align-items:center; gap: var(--sp-1); min-width:0; max-width:190px; padding: var(--sp-1) 9px; border:1px solid var(--line-2); border-radius:8px; background:var(--well); color:var(--ink); font:inherit; font-size:12px; cursor:pointer; }
  .scope-trigger span { overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
  /* 宽度与定位由 `anchorPopover` 负责（portal 到 body）：这里只描述外观。 */
  /*
    portal 到 body 之后不再继承卡片头的 `[data-theme]` 上下文，所以表面/文字/分隔线
    全部显式取令牌，避免出现「深底深字」看不见（2026-12 实测过一次）。
  */
  .scope-panel {
    width: min(370px, calc(100vw - 40px));
    padding: var(--sp-3);
    border: 1px solid var(--line-2);
    border-radius: 12px;
    background: var(--raise);
    box-shadow: var(--shadow-pop);
    color: var(--ink);
  }
  .scope-panel b { color: var(--ink); font-size: 12.5px; }
  header,.scope-footer { display:flex; align-items:center; justify-content:space-between; gap: var(--sp-2); }
  header { padding: 2px 2px 10px; font-size:13px; }
  .quiet { padding: var(--sp-1) var(--sp-1); border:0; background:transparent; color:var(--accent); font:inherit; font-size:11px; cursor:pointer; }
  .chapter-list { max-height:250px; overflow:auto; display:grid; gap: 3px; }
  .chapter-row { display:grid; grid-template-columns:18px minmax(0,1fr) auto auto; align-items:center; gap: 7px; padding: 7px var(--sp-1); border:0; border-radius:7px; background:transparent; color:var(--ink-2); text-align:left; font:inherit; font-size:11px; cursor:pointer; }
  .chapter-row:hover { background:var(--well); }
  .chapter-row.selected { background:color-mix(in srgb,var(--accent) 12%,var(--raise)); color:var(--ink); }
  .check { width:15px; height:15px; display:grid; place-items:center; border:1px solid var(--line-2); border-radius:4px; color:var(--accent); font-weight:700; }
  .selected .check { border-color:var(--accent); }
  .chapter-name { overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
  .chapter-time,.coverage { color:var(--ink-3); font-variant-numeric:tabular-nums; white-space:nowrap; }
  .scope-footer { margin-top: 10px; padding-top: 9px; border-top:1px solid var(--line); font-size:11px; }
  .scope-footer label { display:flex; gap: var(--sp-1); align-items:center; }
  .scope-empty { margin: var(--sp-2) 2px; color:var(--ink-3); font-size:12px; }
</style>
