<script lang="ts">
  import Icon from '../Icon.svelte';
  import ToggleSwitch from '../ui/ToggleSwitch.svelte';
  import { chapters, loadChapters } from '../../lib/chapters.svelte';
  import { app, exporter, setExportClip, setExportSplitByChapter } from '../../lib/store.svelte';
  import { formatClock, isFullClip } from '../../lib/clipRange';
  import {
    chaptersWithCues,
    scopeForChapterSelection,
    toggleChapterSelection,
  } from '../../lib/exportSegments';

  let open = $state(false);
  const selectedIds = $derived(exporter.clip.segments?.map((item) => item.chapterId || '').filter(Boolean) ?? []);
  const available = $derived(chaptersWithCues(chapters.marks));
  const count = $derived(exporter.clip.segments?.length ?? (isFullClip(exporter.clip) ? 0 : 1));

  $effect(() => {
    void app.media?.id;
    void loadChapters();
  });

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
  <button class="scope-trigger" type="button" aria-expanded={open} onclick={() => (open = !open)}>
    <Icon name="scissors" size={13} />
    <span>{count ? `已选 ${count} 章` : '全片'}</span>
    <Icon name="chevron-down" size={11} />
  </button>
  {#if open}
    <div class="scope-panel" role="dialog" aria-label="选择导出章节">
      <header>
        <b>选择导出章节</b>
        <button type="button" class="quiet" onclick={selectAllWithCues}>全选有字幕</button>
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
              <span class="coverage">{mark.coverage?.cue_count ?? 0} 条</span>
            </button>
          {/each}
        </div>
      {:else}
        <p class="empty">还没有带字幕的章节。可在核对台添加章节标记。</p>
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
  .scope-trigger { display:flex; align-items:center; gap:6px; min-width:0; max-width:190px; padding:6px 9px; border:1px solid var(--line-2); border-radius:8px; background:var(--surface-2); color:var(--ink-1); font:inherit; font-size:12px; cursor:pointer; }
  .scope-trigger span { overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
  .scope-panel { position:absolute; z-index:40; top:calc(100% + 8px); left:0; width:min(370px,calc(100vw - 40px)); padding:12px; border:1px solid var(--line-2); border-radius:12px; background:var(--surface-1); box-shadow:var(--shadow-popover); color:var(--ink-1); }
  header,.scope-footer { display:flex; align-items:center; justify-content:space-between; gap:8px; }
  header { padding:2px 2px 10px; font-size:13px; }
  .quiet { padding:4px 6px; border:0; background:transparent; color:var(--accent); font:inherit; font-size:11px; cursor:pointer; }
  .chapter-list { max-height:250px; overflow:auto; display:grid; gap:3px; }
  .chapter-row { display:grid; grid-template-columns:18px minmax(0,1fr) auto auto; align-items:center; gap:7px; padding:7px 6px; border:0; border-radius:7px; background:transparent; color:var(--ink-2); text-align:left; font:inherit; font-size:11px; cursor:pointer; }
  .chapter-row:hover { background:var(--surface-2); }
  .chapter-row.selected { background:color-mix(in srgb,var(--accent) 12%,var(--surface-1)); color:var(--ink-1); }
  .check { width:15px; height:15px; display:grid; place-items:center; border:1px solid var(--line-2); border-radius:4px; color:var(--accent); font-weight:700; }
  .selected .check { border-color:var(--accent); }
  .chapter-name { overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
  .chapter-time,.coverage { color:var(--ink-3); font-variant-numeric:tabular-nums; white-space:nowrap; }
  .scope-footer { margin-top:10px; padding-top:9px; border-top:1px solid var(--line-1); font-size:11px; }
  .scope-footer label { display:flex; gap:6px; align-items:center; }
  .empty { margin:8px 2px; color:var(--ink-3); font-size:12px; }
</style>
