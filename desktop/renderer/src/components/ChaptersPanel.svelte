<script lang="ts">
  /**
   * 检查器「章节」页签 —— 分章生产驾驶舱（子区块拆在 `components/chapters/*`）。
   */
  import Icon from './Icon.svelte';
  import { EmptyState, InlineNotice, MacButton } from './ui';
  import ChapterHeader from './chapters/ChapterHeader.svelte';
  import ChapterDraftCard from './chapters/ChapterDraftCard.svelte';
  import ChapterRangeList, { type EditingMark } from './chapters/ChapterRangeList.svelte';
  import ChapterPointList from './chapters/ChapterPointList.svelte';
  import type { ChapterGap, ChapterMark } from '../lib/api';
  import {
    addChapterByTimes,
    addPointAtPlayhead,
    addRangeChapter,
    chapters,
    startFreeChapterDraft,
    updateMark,
    useChapterAsTranscribe,
  } from '../lib/chapters.svelte';
  import { clipCaption, formatClock, isFullClip } from '../lib/clipRange';
  import { scopeForChapterSelection } from '../lib/exportSegments';
  import { exporter, play, setExportClip, toast } from '../lib/store.svelte';
  import { parseTimeInput, tcShort } from '../lib/time';

  let title = $state('');
  let pointTitle = $state('');
  let composeOpen = $state(false);
  let moreOpen = $state(false);
  let manualOpen = $state(false);
  let manualStart = $state('');
  let manualEnd = $state('');
  let manualError = $state('');
  let editing = $state<EditingMark | null>(null);

  const orderedMarks = $derived([...chapters.marks].sort((a, b) => a.start - b.start));
  const rangeMarks = $derived(orderedMarks.filter((m) => m.end !== null && m.end > m.start));
  const pointMarks = $derived(orderedMarks.filter((m) => m.end === null));
  const hasSelection = $derived(
    Boolean(chapters.selection && chapters.selection.end - chapters.selection.start >= 0.2),
  );

  const splittableAtPlayhead = $derived.by(() => {
    const t = play.time;
    return (
      rangeMarks.find((m) => m.end !== null && t - m.start >= 0.2 && m.end - t >= 0.2) ?? null
    );
  });

  const suggestedGap = $derived.by<ChapterGap | null>(() => {
    if (!rangeMarks.length || !chapters.uncoveredGaps.length) return null;
    const t = play.time;
    return (
      chapters.uncoveredGaps.find((g) => t >= g.start && t <= g.end) ?? chapters.uncoveredGaps[0]
    );
  });

  const showEmptyState = $derived(!orderedMarks.length && !chapters.draft && !composeOpen);
  const rangeOrdinalMap = $derived.by(() => {
    const map = new Map<string, number>();
    let n = 0;
    for (const m of orderedMarks) {
      if (m.end !== null) {
        n += 1;
        map.set(m.id, n);
      }
    }
    return map;
  });

  function isActiveScope(mark: ChapterMark): boolean {
    if (mark.end === null) return false;
    if (chapters.activeScope?.chapter_id && chapters.activeScope.chapter_id === mark.id) {
      return true;
    }
    const clip = exporter.clip;
    if (isFullClip(clip)) return false;
    if (clip.chapterId && clip.chapterId === mark.id) return true;
    return Math.abs(mark.start - clip.start) < 0.05 && Math.abs(mark.end - clip.end) < 0.05;
  }

  function compactDur(seconds: number): string {
    const total = Math.max(0, Math.round(seconds));
    const h = Math.floor(total / 3600);
    const m = Math.floor((total % 3600) / 60);
    const s = total % 60;
    if (h > 0) return `${h}h${String(m).padStart(2, '0')}m`;
    if (m > 0) return `${m}m${String(s).padStart(2, '0')}s`;
    return `${s}s`;
  }

  function startIoDraft() {
    const text = title.trim();
    title = '';
    composeOpen = false;
    startFreeChapterDraft(text);
  }

  function addPoint() {
    const text = title.trim();
    title = '';
    composeOpen = false;
    void addPointAtPlayhead(text);
  }

  function addRange() {
    const text = title.trim();
    title = '';
    composeOpen = false;
    void addRangeChapter(chapters.selection, text);
  }

  function toggleManual() {
    manualOpen = !manualOpen;
    manualError = '';
    if (manualOpen) composeOpen = true;
    if (manualOpen && !manualStart && !manualEnd) {
      manualStart = formatClock(play.time);
      const endDefault = play.duration > play.time + 30 ? play.time + 60 : play.duration || play.time + 60;
      manualEnd = formatClock(Math.min(endDefault, play.duration || endDefault));
    }
  }

  function openManual() {
    moreOpen = false;
    if (!manualOpen) toggleManual();
    else composeOpen = true;
  }

  async function submitManual() {
    manualError = '';
    const s = parseTimeInput(manualStart);
    const e = parseTimeInput(manualEnd);
    if (s === null) {
      manualError = '起点时间格式不合法（支持 MM:SS / HH:MM:SS / 秒数）';
      return;
    }
    if (e === null) {
      manualError = '终点时间格式不合法（支持 MM:SS / HH:MM:SS / 秒数）';
      return;
    }
    if (Math.abs(e - s) < 0.2) {
      manualError = '章节时长至少需要 0.2 秒';
      return;
    }
    const text = title.trim();
    const ok = await addChapterByTimes(s, e, text);
    if (ok) {
      title = '';
      manualStart = '';
      manualEnd = '';
      manualOpen = false;
      composeOpen = false;
    }
  }

  function beginEdit(mark: ChapterMark) {
    editing = {
      id: mark.id,
      title: mark.title,
      start: tcShort(mark.start),
      end: mark.end === null ? '' : tcShort(mark.end),
      isRange: mark.end !== null,
    };
  }

  function commitEdit() {
    const draftEdit = editing;
    if (!draftEdit) return;
    editing = null;
    const start = parseTimeInput(draftEdit.start);
    if (start === null) return;
    if (draftEdit.isRange) {
      const end = parseTimeInput(draftEdit.end);
      if (end === null || end - start < 0.2) return;
      void updateMark(draftEdit.id, {
        start,
        end,
        title: draftEdit.title.trim() || `章节 ${tcShort(start)}`,
      });
      return;
    }
    void updateMark(draftEdit.id, {
      start,
      end: null,
      title: draftEdit.title.trim() || `时刻点 ${tcShort(start)}`,
    });
  }

  function cancelEdit() {
    editing = null;
  }

  function useAsClip(mark: ChapterMark) {
    if (mark.end === null) return;
    const scope = scopeForChapterSelection([mark], [mark.id]);
    setExportClip(scope);
    toast(`处理范围已设为 ${clipCaption(scope)}（润色 / 翻译 / 导出通用）`);
  }

  function useAsTranscribe(mark: ChapterMark) {
    if (mark.end === null) return;
    useChapterAsTranscribe(mark);
  }
</script>

<section class="chapters-panel" aria-label="章节标记">
  <ChapterHeader
    rangeCount={rangeMarks.length}
    pointCount={pointMarks.length}
    {hasSelection}
    {splittableAtPlayhead}
    {suggestedGap}
    hasDraft={Boolean(chapters.draft)}
    emptyState={showEmptyState}
    bind:composeOpen
    bind:moreOpen
    onToggleCompose={() => {
      composeOpen = !composeOpen;
      if (!composeOpen) manualOpen = false;
    }}
    onAddRange={addRange}
    onStartIoDraft={startIoDraft}
    onOpenManual={openManual}
    onAddPoint={addPoint}
    {compactDur}
  />

  <ChapterDraftCard
    bind:title
    bind:pointTitle
    bind:composeOpen
    bind:manualOpen
    bind:manualStart
    bind:manualEnd
    bind:manualError
    {hasSelection}
    {splittableAtPlayhead}
    onStartIoDraft={startIoDraft}
    onAddRange={addRange}
    onAddPoint={addPoint}
    onToggleManual={toggleManual}
    onSubmitManual={submitManual}
  />

  {#if chapters.error}
    <p class="err">{chapters.error}</p>
  {/if}

  {#if showEmptyState}
    <div class="chapter-empty chapter-empty-center">
      <EmptyState
        size="panel"
        icon="flag"
        title="还没有章节"
        text="按 I / O 标起止后按 Enter 快速建章，或直接新建章节。"
      >
        {#snippet actions()}
          <MacButton variant="primary" size="sm" onclick={() => (composeOpen = true)}>
            <Icon name="plus" size={11} /> 新建章节
          </MacButton>
        {/snippet}
      </EmptyState>
    </div>
  {:else if rangeMarks.length || pointMarks.length}
    {#if rangeMarks.length}
      <ChapterRangeList
        {rangeMarks}
        {rangeOrdinalMap}
        bind:editing
        {isActiveScope}
        {compactDur}
        onBeginEdit={beginEdit}
        onCommitEdit={commitEdit}
        onCancelEdit={cancelEdit}
        onUseAsClip={useAsClip}
        onUseAsTranscribe={useAsTranscribe}
      />
    {:else}
      <InlineNotice tone="info" icon="info" class="chapter-empty">
        还没有区间章节：按 I / O 标起止新建，或从「＋ 新建章节」旁的下拉选择选区新建。下面的时刻点是独立书签，不会自动变成章节。
      </InlineNotice>
    {/if}

    {#if pointMarks.length}
      <ChapterPointList
        {pointMarks}
        bind:editing
        onBeginEdit={beginEdit}
        onCommitEdit={commitEdit}
        onCancelEdit={cancelEdit}
      />
    {/if}
  {/if}
</section>

<style>
  .chapters-panel {
    flex: 1;
    padding: 10px var(--sp-3) 14px;
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    min-width: 0;
    min-height: 0;
    overflow-y: auto;
    overflow-x: hidden;
  }
  .chapter-empty-center {
    flex: 1;
    display: flex;
    align-items: center;
    justify-content: center;
    min-height: 0;
  }
  .err {
    margin: 0;
    font-size: var(--fs-label);
    color: var(--danger);
  }
</style>
