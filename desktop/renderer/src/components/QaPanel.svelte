<script lang="ts">
  /**
   * 质检待核队列（停靠检查器 / 浮动窗双态，子区块拆在 `components/qa/*`）。
   */
  import { untrack } from 'svelte';
  import TimelineQaList from './review/TimelineQaList.svelte';
  import HandoffList from './review/HandoffList.svelte';
  import QaFloatingHeader from './qa/QaFloatingHeader.svelte';
  import QaFilterBar from './qa/QaFilterBar.svelte';
  import QaEmptyStates from './qa/QaEmptyStates.svelte';
  import QaListenItem from './qa/QaListenItem.svelte';
  import {
    buildChapterFilterPills,
    clampFloatBox,
    computeFloatDragBox,
    computeFloatResizeBox,
    defaultFloatBox,
    loadFloatBox,
    persistFloatBox,
    TIMELINE_FILTERS,
    type FloatBox,
  } from './qa/qaFloat';
  import {
    app,
    focusRange,
    qa,
    qaAction,
    refreshQa,
    setView,
    toggleQaPanel,
    toast,
    transcribeRange,
  } from '../lib/store.svelte';
  import { garble } from '../lib/garble.svelte';
  import { glossary, loadGlossary } from '../lib/glossary.svelte';
  import { timelineQaCounts, timelineQaIssues } from '../lib/timelineQa';
  import { dismissedSetFor, mediaDismissKey } from '../lib/timelineQaDismiss.svelte';
  import { chapters } from '../lib/chapters.svelte';
  import {
    filterListenItems,
    listenGroupOf,
    listenStatusOf,
    resolveEffectiveListenGroup,
    sortListenItems,
    summarizeListenItems,
  } from '../lib/qaListenFilter';
  import {
    buildQaChapterRanges,
    qaView,
    setQaChapter,
    setQaSource,
    spanInChapter,
    syncQaViewMedia,
    type ListenGroup,
    type QaSource,
  } from '../lib/qaView.svelte';
  import { consumeHandoffOpenTrigger, handoff, refreshHandoff } from '../lib/handoff.svelte';

  function popIn(_node: Element, { duration = 160 } = {}) {
    return {
      duration,
      css: (t: number) => `opacity:${t};transform:scale(${0.97 + 0.03 * t})`,
    };
  }

  let { mode = 'docked' }: { mode?: 'docked' | 'floating' } = $props();

  let floatBox = $state<FloatBox>(loadFloatBox());
  let dragState = $state<{ sx: number; sy: number; x: number; y: number } | null>(null);
  let resizeState = $state<{ sx: number; sy: number; w: number; h: number } | null>(null);
  const dragging = $derived(Boolean(dragState));
  const resizing = $derived(Boolean(resizeState));
  const panelStyle = $derived(
    mode === 'floating'
      ? `left:${floatBox.x}px;top:${floatBox.y}px;width:${floatBox.w}px;height:${floatBox.h}px;`
      : '',
  );

  function resetFloatPosition() {
    floatBox = defaultFloatBox();
    persistFloatBox(floatBox);
  }

  function onHeadPointerDown(e: PointerEvent) {
    if (mode !== 'floating') return;
    if ((e.target as HTMLElement | null)?.closest('button')) return;
    e.preventDefault();
    dragState = { sx: e.clientX, sy: e.clientY, x: floatBox.x, y: floatBox.y };
  }

  function onHeaderDblClick(e: MouseEvent) {
    if (mode !== 'floating') return;
    if ((e.target as HTMLElement | null)?.closest('button')) return;
    resetFloatPosition();
  }

  function onResizePointerDown(e: PointerEvent) {
    if (mode !== 'floating') return;
    e.preventDefault();
    e.stopPropagation();
    resizeState = { sx: e.clientX, sy: e.clientY, w: floatBox.w, h: floatBox.h };
  }

  $effect(() => {
    if (!dragState && !resizeState) return;
    const move = (e: PointerEvent) => {
      const box = untrack(() => floatBox);
      if (dragState) floatBox = computeFloatDragBox(dragState, e.clientX, e.clientY, box);
      else if (resizeState) floatBox = computeFloatResizeBox(resizeState, e.clientX, e.clientY, box);
    };
    const up = () => {
      dragState = null;
      resizeState = null;
      persistFloatBox(floatBox);
    };
    window.addEventListener('pointermove', move);
    window.addEventListener('pointerup', up);
    window.addEventListener('pointercancel', up);
    return () => {
      window.removeEventListener('pointermove', move);
      window.removeEventListener('pointerup', up);
      window.removeEventListener('pointercancel', up);
    };
  });

  $effect(() => {
    if (mode !== 'floating') return;
    const onResize = () => {
      floatBox = clampFloatBox(floatBox);
      persistFloatBox(floatBox);
    };
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  });

  const detached = $derived(
    qa.payload?.detached === true ||
      (qa.payload === null && app.reviewSource?.kind === 'import'),
  );
  const detachedReason = $derived.by(() => {
    const fromServer = String(qa.payload?.detached_reason ?? '').trim();
    if (fromServer) return fromServer;
    const name = app.reviewSource?.name || '外部字幕';
    if (app.reviewSource?.kind === 'draft') {
      return `当前核对表来自暂存草稿「${name}」，尚未找到对应的转写质检记录。`;
    }
    return `当前核对表来自导入的「${name}」，这次转写的质检队列只对应转写结果。`;
  });
  const detachedSource = $derived(app.reviewSource?.name || '外部字幕');

  const items = $derived<any[]>(detached ? [] : (qa.payload?.items ?? []));
  const statuses = $derived<Record<string, any>>(qa.payload?.statuses ?? {});
  const counts = $derived<any>(qa.payload?.counts ?? {});
  const scanned = $derived<any>(qa.payload?.scanned ?? {});
  const phase = $derived<string>(detached ? 'idle' : (qa.payload?.phase ?? 'idle'));
  const motion =
    typeof window === 'undefined' ||
    !window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  const mediaKey = $derived(mediaDismissKey(app.media));

  $effect(() => {
    syncQaViewMedia(mediaKey);
  });

  function switchSource(next: QaSource) {
    setQaSource(next);
    if (next === 'handoff') void refreshHandoff();
    if (next === 'listen') void refreshQa();
  }

  $effect(() => {
    void app.connected;
    void app.media?.id;
    void qa.payload?.revision;
    if (app.connected && app.media) {
      void refreshHandoff();
    }
  });

  $effect(() => {
    void handoff.openTrigger;
    const consumed = consumeHandoffOpenTrigger();
    if (consumed.triggered) {
      setQaSource('handoff');
      if (consumed.chapterId) setQaChapter(consumed.chapterId);
    }
  });

  $effect(() => {
    void app.media?.id;
    if (app.connected) untrack(() => void loadGlossary());
  });

  const activeTrack = $derived(app.translations[app.trackLang]);
  const translationTexts = $derived(
    activeTrack && activeTrack.texts.length === app.cues.length ? activeTrack.texts : undefined,
  );
  const dismissedTimeline = $derived(dismissedSetFor(mediaKey));
  const timelineAllIssues = $derived(
    timelineQaIssues(app.cues, {
      fps: app.media?.video_fps,
      translations: translationTexts,
      targetLang: app.trackLang,
      preset: qaView.timelinePreset,
      glossaryEntities: glossary.entries,
    }),
  );
  const timelineActiveAll = $derived(timelineAllIssues.filter((it) => !dismissedTimeline.has(it.id)));
  const timelineDismissedAll = $derived(timelineAllIssues.filter((it) => dismissedTimeline.has(it.id)));
  const timelineCount = $derived(timelineActiveAll.length);
  const listenPendingTotal = $derived(detached ? 0 : Number(counts.pending ?? 0));

  const byGroup = $derived<Record<string, number>>(counts.by_group ?? {});

  const chapterRanges = $derived(
    buildQaChapterRanges(chapters.marks ?? [], Number(app.media?.duration ?? 0)),
  );

  $effect(() => {
    if (qaView.chapterId !== 'all' && !chapterRanges.some((c) => c.id === qaView.chapterId)) {
      setQaChapter('all');
    }
  });

  const activeChapter = $derived(
    qaView.chapterId === 'all'
      ? null
      : (chapterRanges.find((c) => c.id === qaView.chapterId) ?? null),
  );

  const timelineActiveScoped = $derived(
    activeChapter ? timelineActiveAll.filter((it) => spanInChapter(it.start, it.end, activeChapter)) : timelineActiveAll,
  );
  const timelineDismissedScoped = $derived(
    activeChapter ? timelineDismissedAll.filter((it) => spanInChapter(it.start, it.end, activeChapter)) : timelineDismissedAll,
  );
  const timelineCounts = $derived(timelineQaCounts(timelineActiveScoped));
  const timelineFilterChips = $derived(
    TIMELINE_FILTERS.map((item) => ({
      key: item.key,
      label: item.label,
      count: item.kinds.reduce((sum, kind) => sum + Number(timelineCounts[kind] ?? 0), 0),
    })),
  );

  const handoffScoped = $derived.by(() => {
    if (qaView.chapterId === 'all') return handoff.items;
    const ch = chapterRanges.find((c) => c.id === qaView.chapterId);
    if (!ch) return handoff.items;
    return handoff.items.filter((it) =>
      it.chapter_id ? it.chapter_id === ch.id : spanInChapter(Number(it.start), Number(it.end), ch),
    );
  });
  const handoffPendingScoped = $derived(handoffScoped.filter((it) => it.status === 'pending').length);
  const handoffResolvedScoped = $derived(handoffScoped.filter((it) => it.status === 'resolved').length);

  const chapterFilterPills = $derived(
    buildChapterFilterPills(qaView.source, chapterRanges, timelineActiveAll, handoff.items, items, spanInChapter),
  );
  const chapterTotal = $derived.by(() => {
    if (qaView.source === 'timeline') return timelineActiveAll.length;
    if (qaView.source === 'handoff') return handoff.total;
    return items.length;
  });

  const scopedListenItems = $derived(
    activeChapter ? items.filter((it) => spanInChapter(Number(it.start), Number(it.end), activeChapter)) : items,
  );
  const listenPendingScoped = $derived(
    activeChapter
      ? scopedListenItems.filter((it) => listenStatusOf(statuses, it.id) === 'pending').length
      : listenPendingTotal,
  );
  const garbleErrorsScoped = $derived(
    activeChapter
      ? garble.errors.filter((it) =>
          spanInChapter(Number(it.start ?? 0), Number(it.end ?? it.start ?? 0), activeChapter),
        ).length
      : garble.errors.length,
  );
  const sourceOptions = $derived<{ value: QaSource; label: string; count: number; title: string }[]>([
    {
      value: 'handoff',
      label: '人耳交接',
      count: activeChapter ? handoffPendingScoped : handoff.pending,
      title: '人耳交接：Agent 多轮重识仍未收敛，留给人耳兜底确认的时间段',
    },
    {
      value: 'timeline',
      label: '时间轴',
      count: activeChapter
        ? timelineActiveScoped.length + garbleErrorsScoped
        : timelineCount + garble.errors.length,
      title: '时间轴体检：阅读速度（含译文）、单条超时、闪轴、碰撞、句内硬换行与客观乱码（实时计算）',
    },
    {
      value: 'listen',
      label: '听写补漏',
      count: activeChapter ? listenPendingScoped : listenPendingTotal,
      title: '听写补漏：未覆盖空白与双引擎补漏队列（服务端落盘）',
    },
  ]);
  const rawMissCount = $derived(
    activeChapter
      ? scopedListenItems.filter((item) => listenGroupOf(item) === 'miss').length
      : Number(byGroup.miss ?? items.filter((item) => listenGroupOf(item) === 'miss').length),
  );
  const rawLowCount = $derived(
    activeChapter
      ? scopedListenItems.filter((item) => listenGroupOf(item) === 'low').length
      : Number(byGroup.low ?? items.filter((item) => listenGroupOf(item) === 'low').length),
  );
  const hasLowGroup = $derived(rawLowCount > 0);
  const effectiveGroup = $derived<ListenGroup>(
    resolveEffectiveListenGroup(qaView.listenGroup, rawMissCount, rawLowCount),
  );

  const busy = $derived(
    app.job?.status === 'queued' || app.job?.status === 'running' || app.job?.status === 'cancelling',
  );

  function statusOf(id: string): string {
    return listenStatusOf(statuses, id);
  }
  function resolutionOf(id: string): string {
    return statuses[id]?.resolution ?? '';
  }

  const ordered = $derived(sortListenItems(scopedListenItems, statuses));
  const shown = $derived(
    filterListenItems(ordered, statuses, effectiveGroup, qaView.listenFilter),
  );
  const listenSummary = $derived(
    summarizeListenItems(scopedListenItems, statuses, effectiveGroup),
  );

  const total = $derived(Number(counts.total ?? 0));
  const missCount = $derived(activeChapter ? listenSummary.missCount : rawMissCount);
  const lowCount = $derived(activeChapter ? listenSummary.lowCount : rawLowCount);
  const listenTotal = $derived(listenSummary.listenTotal);
  const viewTotal = $derived(listenSummary.viewTotal);
  const viewDone = $derived(listenSummary.viewDone);
  const viewPending = $derived(listenSummary.viewPending);

  function locate(item: any) {
    setView('review');
    focusRange(Number(item.start), Number(item.end));
  }

  async function toggle(item: any) {
    if (statusOf(item.id) === 'pending') {
      await qaAction({ id: item.id, action: 'mark', status: 'done', resolution: 'checked' });
      advance(item.id);
    } else {
      await qaAction({ id: item.id, action: 'mark', status: 'pending' });
    }
  }

  function inGroup(item: any): boolean {
    return effectiveGroup === 'all' || listenGroupOf(item) === effectiveGroup;
  }

  function advance(justHandled: string) {
    const next = ordered.find(
      (it) => it.id !== justHandled && inGroup(it) && statusOf(it.id) === 'pending',
    );
    if (next) {
      setView('review');
      focusRange(Number(next.start), Number(next.end));
    }
  }

  async function act(item: any, cmd: { action: string; status?: string; resolution?: string }) {
    await qaAction({ id: item.id, ...cmd });
    advance(item.id);
  }

  async function fill(item: any) {
    if (busy) {
      toast('已有任务在跑，请稍后再补录', 'warn');
      return;
    }
    locate(item);
    app.qaFillId = item.id;
    const gapStart = item.gap_start != null ? Number(item.gap_start) : NaN;
    const gapEnd = item.gap_end != null ? Number(item.gap_end) : NaN;
    await transcribeRange({
      start: Number(item.start),
      end: Number(item.end),
      engine: app.engine,
      label: '质检补录',
      padStart: 0.2,
      padEnd: 0.3,
      clampStart: Number.isFinite(gapStart) ? gapStart : undefined,
      clampEnd: Number.isFinite(gapEnd) ? gapEnd : undefined,
    });
  }

  function jumpNext() {
    const next = ordered.find((it) => inGroup(it) && statusOf(it.id) === 'pending');
    if (next) locate(next);
    else toast('这一组没有待核项了');
  }

  function goTranscribe() {
    void toggleQaPanel(false);
    setView('transcribe');
  }
</script>

{#if mode === 'docked' || qa.open}
  <section
    class="qa-panel"
    class:docked={mode === 'docked'}
    class:floating={mode === 'floating'}
    class:detached
    class:dragging={dragging}
    class:resizing={resizing}
    style={panelStyle}
    aria-label="质检待核队列"
    in:popIn={mode === 'floating' && motion ? { duration: 220 } : { duration: 0 }}
  >
    {#if mode === 'floating'}
      <QaFloatingHeader
        {detached}
        hasItems={items.length > 0}
        {timelineCount}
        {total}
        {viewDone}
        {viewTotal}
        {viewPending}
        {onHeadPointerDown}
        {onHeaderDblClick}
        onJumpNext={jumpNext}
        onResetFloat={resetFloatPosition}
      />
    {/if}

    <QaFilterBar
      {mode}
      {sourceOptions}
      {timelineFilterChips}
      timelineDismissedCount={timelineDismissedScoped.length}
      {handoffPendingScoped}
      {handoffResolvedScoped}
      handoffScopedLength={handoffScoped.length}
      {viewPending}
      {viewDone}
      {viewTotal}
      {listenTotal}
      {hasLowGroup}
      {missCount}
      {lowCount}
      {effectiveGroup}
      {chapterRanges}
      {chapterFilterPills}
      {chapterTotal}
      onSwitchSource={switchSource}
    />

    {#if qaView.source === 'timeline'}
      <div class="tqa-host"><TimelineQaList /></div>
    {:else if qaView.source === 'handoff'}
      <div class="tqa-host"><HandoffList /></div>
    {:else if qaView.source === 'listen'}
      {#if !detached && items.length}
        <div class="progress" aria-hidden="true">
          <i style="width:{viewTotal ? (viewDone / viewTotal) * 100 : 0}%"></i>
        </div>
      {/if}
      <div class="qa-body">
        {#if detached || !items.length || !shown.length}
          <QaEmptyStates
            {detached}
            {detachedReason}
            {detachedSource}
            hasItems={items.length > 0}
            {phase}
            {scanned}
            {missCount}
            {lowCount}
            {hasLowGroup}
            {effectiveGroup}
            onGoTranscribe={goTranscribe}
            onSwitchGroup={(g: ListenGroup) => (qaView.listenGroup = g)}
          />
        {:else}
          {#each shown as item (item.id)}
            <QaListenItem
              {item}
              status={statusOf(item.id)}
              resolution={resolutionOf(item.id)}
              {busy}
              onToggle={toggle}
              onLocate={locate}
              onFill={fill}
              onAct={act}
            />
          {/each}
        {/if}
      </div>
    {/if}
    {#if mode === 'floating'}
      <div
        class="qa-resize"
        role="separator"
        aria-label="拖动调整质检浮窗大小"
        title="拖动调整大小"
        onpointerdown={onResizePointerDown}
      ></div>
    {/if}
  </section>
{/if}

<style>
  .qa-panel {
    background: var(--surface);
    display: flex;
    flex-direction: column;
    min-width: 0;
    max-width: 100%;
    overflow: hidden;
    overflow-x: hidden;
  }
  .qa-panel.docked {
    position: relative;
    flex: 1;
    min-width: 0;
    min-height: 0;
    width: 100%;
    max-width: 100%;
    overflow-x: hidden;
    border: 0;
    border-radius: 0;
    box-shadow: none;
    background: var(--bg-inspector);
    z-index: auto;
  }
  .qa-panel.floating {
    position: fixed;
    z-index: 70;
    border: 1px solid var(--line);
    border-radius: var(--rad-sheet);
    box-shadow: var(--shadow-pop);
    transform-origin: 100% 100%;
  }
  .qa-panel.dragging,
  .qa-panel.resizing {
    user-select: none;
  }
  .tqa-host {
    flex: 1;
    min-width: 0;
    min-height: 0;
    width: 100%;
    max-width: 100%;
    display: flex;
    overflow: hidden;
  }
  .progress {
    height: 3px;
    flex: 0 0 3px;
    margin: 0 var(--sp-3);
    border-radius: var(--rad-pill);
    background: var(--fill);
    overflow: hidden;
  }
  .progress i {
    display: block;
    height: 100%;
    border-radius: var(--rad-pill);
    background: linear-gradient(
      90deg,
      color-mix(in srgb, var(--accent) 68%, var(--on-accent)),
      var(--accent)
    );
    transition: width 260ms var(--ease);
  }
  .qa-body {
    flex: 1;
    min-width: 0;
    min-height: 0;
    overflow-y: auto;
    overflow-x: hidden;
    padding: 2px 0 var(--sp-1);
  }
  .qa-resize {
    position: absolute;
    right: 0;
    bottom: 0;
    width: 18px;
    height: 18px;
    cursor: nwse-resize;
    touch-action: none;
    background:
      linear-gradient(135deg, transparent 0 46%, var(--line) 46% 54%, transparent 54% 100%),
      linear-gradient(135deg, transparent 0 66%, var(--line-2) 66% 74%, transparent 74% 100%);
  }
  @media (max-width: 900px) {
    .qa-panel {
      left: 8px;
      right: 8px;
      bottom: 8px;
      width: auto;
      max-height: min(58vh, 520px);
      z-index: 18;
    }
  }
</style>
