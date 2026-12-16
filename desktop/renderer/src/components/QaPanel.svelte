<script lang="ts">
  /**
   * 质检待核队列。
   *
   * 用户的实际动作是「逐条试听、逐项确认」，所以这里是一个可勾选的清单，
   * 不是只读列表：
   *
   * - 每条都有复选框，勾上 = 已核对（与转写报告里的三类清单同源）；
   * - 定位真的会跳到核对台并把波形缩放到该区间；
   * - 「补录」会直接对该区间做局部转写，成功后才标记完成；
   * - 处理完自动推进到下一条待核，形成一条不被打断的流水线。
   */
  import Icon from './Icon.svelte';
  import TimelineQaList from './review/TimelineQaList.svelte';
  import HandoffList from './review/HandoffList.svelte';
  import { IconButton, MacButton, PopoverControl, SelectControl } from './ui';

  function popIn(_node: Element, { duration = 160 } = {}) {
    return {
      duration,
      css: (t: number) => `opacity:${t};transform:scale(${0.97 + 0.03 * t})`,
    };
  }
  import {
    app,
    focusRange,
    qa,
    qaAction,
    refreshQa,
    setQaFloating,
    setView,
    toggleQaPanel,
    toast,
    transcribeRange,
  } from '../lib/store.svelte';
  import {
    adoptAlternative,
    alternativeText,
    cueIndexForItem,
    dismissAlternative,
    resultEngineLabel,
    runSecondOpinion,
    secondOpinion,
    selectedReviewEngineLabel,
  } from '../lib/secondOpinion.svelte';
  import { jobBusy } from '../lib/jobState';
  import { tcShort } from '../lib/time';
  import { timelineQaCounts, timelineQaIssues, type TimelineQaKind } from '../lib/timelineQa';
  import { dismissedSetFor, mediaDismissKey } from '../lib/timelineQaDismiss.svelte';
  import { chapters } from '../lib/chapters.svelte';
  import {
    buildQaChapterRanges,
    qaView,
    setQaChapter,
    setQaSource,
    spanInChapter,
    syncQaViewMedia,
    type HandoffFilter,
    type ListenFilter,
    type ListenGroup,
    type QaSource,
    type TimelineFilter,
  } from '../lib/qaView.svelte';
  import { consumeHandoffOpenTrigger, handoff, refreshHandoff } from '../lib/handoff.svelte';
  import { untrack } from 'svelte';

  let { mode = 'docked' }: { mode?: 'docked' | 'floating' } = $props();

  const FLOAT_KEY = 'kikusub.qaPanel.v2';
  const MIN_W = 320;
  const MIN_H = 240;
  const MARGIN = 8;

  interface FloatBox {
    x: number;
    y: number;
    w: number;
    h: number;
  }

  function viewport(): { w: number; h: number } {
    if (typeof window === 'undefined') return { w: 1440, h: 900 };
    return { w: window.innerWidth, h: window.innerHeight };
  }

  /** 默认浮窗位置：右下角，留出状态栏；尺寸比旧浮窗小一号，不抢画面。 */
  function defaultFloatBox(): FloatBox {
    const { w: vw, h: vh } = viewport();
    const w = Math.min(420, Math.max(MIN_W, vw - 32));
    const h = Math.min(500, Math.max(MIN_H, vh - 120));
    return {
      // 默认落在内容区左下（避开 236px 侧栏，也不压右侧检查器按钮）；
      // 用户拖到别处后位置会记住，「归位」再回到这里。
      x: Math.max(MARGIN, Math.min(252, vw - w - MARGIN)),
      y: Math.max(MARGIN, vh - h - 46),
      w,
      h,
    };
  }

  function clampBox(box: FloatBox): FloatBox {
    const { w: vw, h: vh } = viewport();
    const w = Math.min(Math.max(box.w, MIN_W), Math.max(MIN_W, vw - MARGIN * 2));
    const h = Math.min(Math.max(box.h, MIN_H), Math.max(MIN_H, vh - MARGIN * 2));
    return {
      w,
      h,
      x: Math.min(Math.max(box.x, MARGIN), Math.max(MARGIN, vw - w - MARGIN)),
      y: Math.min(Math.max(box.y, MARGIN), Math.max(MARGIN, vh - h - MARGIN)),
    };
  }

  function loadFloatBox(): FloatBox {
    try {
      const raw = JSON.parse(localStorage.getItem(FLOAT_KEY) || 'null');
      if (
        raw &&
        Number.isFinite(raw.x) &&
        Number.isFinite(raw.y) &&
        Number.isFinite(raw.w) &&
        Number.isFinite(raw.h)
      ) {
        return clampBox({ x: raw.x, y: raw.y, w: raw.w, h: raw.h });
      }
    } catch {
      /* 手改坏：回默认位置 */
    }
    return defaultFloatBox();
  }

  let floatBox = $state<FloatBox>(loadFloatBox());
  /** 拖动 / 缩放都只记录起点，真正的计算放在 window 级监听里。 */
  let dragState = $state<{ sx: number; sy: number; x: number; y: number } | null>(null);
  let resizeState = $state<{ sx: number; sy: number; w: number; h: number } | null>(null);
  const dragging = $derived(Boolean(dragState));
  const resizing = $derived(Boolean(resizeState));
  const panelStyle = $derived(
    mode === 'floating'
      ? `left:${floatBox.x}px;top:${floatBox.y}px;width:${floatBox.w}px;height:${floatBox.h}px;`
      : '',
  );

  function persistFloat() {
    try {
      localStorage.setItem(FLOAT_KEY, JSON.stringify(floatBox));
    } catch {
      /* 忽略 */
    }
  }

  /** 一键归位：恢复默认右下角位置与默认大小。 */
  function resetFloatPosition() {
    floatBox = defaultFloatBox();
    persistFloat();
  }

  function onHeadPointerDown(e: PointerEvent) {
    if (mode !== 'floating') return;
    const target = e.target as HTMLElement | null;
    if (target?.closest('button')) return;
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

  // 关键修复：拖动 / 缩放不依赖标题栏自己的 pointer capture。
  // 旧实现只要面板移出指针下方，后续 pointermove / pointerup 就收不到，
  // 表现为「拖 100px 只动 10px、位置也不落盘」。window 级监听没有这个问题。
  $effect(() => {
    if (!dragState && !resizeState) return;
    const move = (e: PointerEvent) => {
      // untrack：拖动过程中 floatBox 每帧都在变，但不应该让 effect 重装监听。
      const box = untrack(() => floatBox);
      if (dragState) {
        const x = Math.min(
          Math.max(MARGIN, dragState.x + e.clientX - dragState.sx),
          Math.max(MARGIN, window.innerWidth - box.w - MARGIN),
        );
        const y = Math.min(
          Math.max(MARGIN, dragState.y + e.clientY - dragState.sy),
          Math.max(MARGIN, window.innerHeight - box.h - MARGIN),
        );
        floatBox = { ...box, x, y };
      } else if (resizeState) {
        const w = Math.min(
          Math.max(MIN_W, resizeState.w + e.clientX - resizeState.sx),
          Math.max(MIN_W, window.innerWidth - box.x - MARGIN),
        );
        const h = Math.min(
          Math.max(MIN_H, resizeState.h + e.clientY - resizeState.sy),
          Math.max(MIN_H, window.innerHeight - box.y - MARGIN),
        );
        floatBox = { ...box, w, h };
      }
    };
    const up = () => {
      dragState = null;
      resizeState = null;
      persistFloat();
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

  // 窗口缩小 / 分辨率变化：把浮窗拉回可视范围。
  $effect(() => {
    if (mode !== 'floating') return;
    const onResize = () => {
      floatBox = clampBox(floatBox);
      persistFloat();
    };
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  });

  /**
   * 听写质检脱离判定（Bug 4 修复）：
   * 服务端 `is_qa_detached` 会在暂存草稿存在同媒体有效 `.qa.json` 时返回 `detached: false`，
   * 前端不再硬编码把 `draft` 强行判成脱离；仅在服务端明确返回 `detached: true` 或
   * 首次响应尚未到达且来源为外部导入时暂停队列。
   */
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
  /** 动效：系统开启减少动态效果时，面板与列表直接出现。 */
  const motion =
    typeof window === 'undefined' ||
    !window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  // 报告有数字、队列却是空的时候必须说出来，而不是让用户看到「0 条」
  const reportFindings = $derived(
    Number(app.report?.quality?.coverage ?? 0) +
      Number(app.report?.quality?.low_confidence ?? 0),
  );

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

  // 消费式一次性触发器：避免顶层页签切换重建时被旧版本号反复强制拉回人耳交接（Bug 1 修复）
  $effect(() => {
    void handoff.openTrigger;
    const consumed = consumeHandoffOpenTrigger();
    if (consumed.triggered) {
      setQaSource('handoff');
      if (consumed.chapterId) setQaChapter(consumed.chapterId);
    }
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
    }),
  );
  const timelineActiveAll = $derived(timelineAllIssues.filter((it) => !dismissedTimeline.has(it.id)));
  const timelineDismissedAll = $derived(timelineAllIssues.filter((it) => dismissedTimeline.has(it.id)));
  const timelineCount = $derived(timelineActiveAll.length);

  const listenPendingTotal = $derived(detached ? 0 : Number(counts.pending ?? 0));

  /**
   * Q1=A：来源顺序「人耳交接 | 时间轴 | 听写补漏」，优先高频验收并严格记忆用户选择。
   * Stage 5：三层 Tab 压成「单行筛选条 + 列表」——来源收进紧凑下拉，筛选项是同一行
   * 横向可滚的 Chips，下面直接接列表，不再堆第二/第三行凹槽分段。
   */
  const sourceOptions = $derived<{ value: QaSource; label: string; count: number; title: string }[]>([
    {
      value: 'handoff',
      label: '人耳交接',
      count: handoff.pending,
      title: '人耳交接：Agent 多轮重识仍未收敛，留给人耳兜底确认的时间段',
    },
    {
      value: 'timeline',
      label: '时间轴',
      count: timelineCount,
      title: '时间轴体检：阅读速度（含译文）、单条超时、闪轴、碰撞与句内硬换行（实时计算）',
    },
    {
      value: 'listen',
      label: '听写补漏',
      count: listenPendingTotal,
      title: '听写补漏：未覆盖空白与双引擎补漏队列（服务端落盘）',
    },
  ]);

  const TIMELINE_FILTERS: {
    key: Exclude<TimelineFilter, 'dismissed'>;
    label: string;
    kinds: TimelineQaKind[];
  }[] = [
    {
      key: 'all',
      label: '全部',
      kinds: ['cps', 'flash', 'ghost', 'overlap', 'gap', 'newline', 'charset', 'omit'],
    },
    { key: 'read', label: '速度', kinds: ['cps'] },
    { key: 'time', label: '长短', kinds: ['flash', 'ghost'] },
    { key: 'collide', label: '碰撞', kinds: ['overlap', 'gap'] },
    { key: 'newline', label: '换行', kinds: ['newline'] },
    { key: 'text', label: '规范', kinds: ['charset', 'omit'] },
  ];

  const byGroup = $derived<Record<string, number>>(counts.by_group ?? {});
  const groupOf = (item: any): string =>
    item.group ?? (item.kind === 'coverage' || item.kind === 'ensemble' ? 'miss' : 'low');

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
    activeChapter
      ? timelineActiveAll.filter((it) => spanInChapter(it.start, it.end, activeChapter))
      : timelineActiveAll,
  );
  const timelineDismissedScoped = $derived(
    activeChapter
      ? timelineDismissedAll.filter((it) => spanInChapter(it.start, it.end, activeChapter))
      : timelineDismissedAll,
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
  const handoffPendingScoped = $derived(
    handoffScoped.filter((it) => it.status === 'pending').length,
  );
  const handoffResolvedScoped = $derived(
    handoffScoped.filter((it) => it.status === 'resolved').length,
  );

  /** 章节筛选弹层里的选项：按当前来源各自计数（全部 = 当前来源未按章节过滤的总数）。 */
  const chapterFilterPills = $derived.by(() => {
    if (!chapterRanges.length) return [];
    return chapterRanges.map((ch) => {
      let count = 0;
      if (qaView.source === 'timeline') {
        count = timelineActiveAll.filter((it) => spanInChapter(it.start, it.end, ch)).length;
      } else if (qaView.source === 'handoff') {
        count = handoff.items.filter((it) =>
          it.chapter_id
            ? it.chapter_id === ch.id
            : spanInChapter(Number(it.start), Number(it.end), ch),
        ).length;
      } else {
        count = items.filter((it) => spanInChapter(Number(it.start), Number(it.end), ch)).length;
      }
      return { ...ch, count };
    });
  });
  const chapterTotal = $derived.by(() => {
    if (qaView.source === 'timeline') return timelineActiveAll.length;
    if (qaView.source === 'handoff') return handoff.total;
    return items.length;
  });
  let chapterPopOpen = $state(false);

  const scopedListenItems = $derived(
    activeChapter
      ? items.filter((it) => spanInChapter(Number(it.start), Number(it.end), activeChapter))
      : items,
  );

  const missCount = $derived(
    activeChapter
      ? scopedListenItems.filter((item) => groupOf(item) === 'miss').length
      : Number(byGroup.miss ?? items.filter((item) => groupOf(item) === 'miss').length),
  );
  const lowCount = $derived(
    activeChapter
      ? scopedListenItems.filter((item) => groupOf(item) === 'low').length
      : Number(byGroup.low ?? items.filter((item) => groupOf(item) === 'low').length),
  );
  const hasLowGroup = $derived(lowCount > 0);
  const effectiveGroup = $derived<ListenGroup>(hasLowGroup ? qaView.listenGroup : 'miss');

  const busy = $derived(
    app.job?.status === 'queued' ||
      app.job?.status === 'running' ||
      app.job?.status === 'cancelling',
  );

  function statusOf(id: string): string {
    return statuses[id]?.status ?? 'pending';
  }

  function resolutionOf(id: string): string {
    return statuses[id]?.resolution ?? '';
  }

  const RESOLUTION_LABEL: Record<string, string> = {
    filled: '已补录',
    restored: '已恢复',
    deleted: '已删除',
    kept: '已保留',
    confirmed: '已确认删除',
    'not-speech': '不是台词',
    skipped: '已跳过',
    handoff: '已转人耳',
  };

  const KIND_LABEL: Record<string, string> = {
    coverage: '未覆盖空白',
    missed: '切片内为空',
    dropped: '误删待核',
    suspect: '短句待确认',
    nonverbal: '纯发声待核',
    ensemble: '双引擎补漏',
  };

  /** 待核的排前面；同组按时间。 */
  const ordered = $derived(
    [...scopedListenItems].sort((a, b) => {
      const sa = statusOf(a.id) === 'pending' ? 0 : 1;
      const sb = statusOf(b.id) === 'pending' ? 0 : 1;
      if (sa !== sb) return sa - sb;
      const ga = groupOf(a) === 'miss' ? 0 : 1;
      const gb = groupOf(b) === 'miss' ? 0 : 1;
      if (ga !== gb) return ga - gb;
      return Number(a.start) - Number(b.start);
    }),
  );

  const shown = $derived(
    ordered.filter((item) => {
      if (effectiveGroup !== 'all' && groupOf(item) !== effectiveGroup) return false;
      const st = statusOf(item.id);
      if (qaView.listenFilter === 'pending') return st === 'pending';
      if (qaView.listenFilter === 'done') return st !== 'pending';
      return true;
    }),
  );

  const total = $derived(Number(counts.total ?? 0));
  const groupItems = $derived(
    ordered.filter((item) => effectiveGroup === 'all' || groupOf(item) === effectiveGroup),
  );
  const viewTotal = $derived(groupItems.length);
  const viewDone = $derived(
    groupItems.filter((item) => statusOf(item.id) !== 'pending').length,
  );
  const viewPending = $derived(
    groupItems.filter((item) => statusOf(item.id) === 'pending').length,
  );

  function locate(item: any) {
    setView('review');
    focusRange(Number(item.start), Number(item.end));
  }

  async function toggle(item: any) {
    const st = statusOf(item.id);
    if (st === 'pending') {
      await qaAction({ id: item.id, action: 'mark', status: 'done', resolution: 'checked' });
      advance(item.id);
    } else {
      await qaAction({ id: item.id, action: 'mark', status: 'pending' });
    }
  }

  /** 处理完一条后，自动定位到下一条待核——「逐项核对」的手感全靠这一下。 */
  function inGroup(item: any): boolean {
    return effectiveGroup === 'all' || groupOf(item) === effectiveGroup;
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
      // 覆盖项带 gap_start/gap_end：补录区间不能越过空白边界，否则 0.3s
      // 的尾部 padding 会切进下一句，Whisper 把下一句的开头也一起转出来。
      clampStart: Number.isFinite(gapStart) ? gapStart : undefined,
      clampEnd: Number.isFinite(gapEnd) ? gapEnd : undefined,
    });
  }

  function jumpNext() {
    const next = ordered.find((it) => inGroup(it) && statusOf(it.id) === 'pending');
    if (next) locate(next);
    else toast('这一组没有待核项了');
  }

  /** 导入 / 草稿状态下，唯一能让质检重新对应字幕的动作是重新整片转写。 */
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
      <header
        class="qa-head grabbable"
        class:bare={detached || !items.length}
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
            {#if qaView.source === 'timeline'}
              {timelineCount ? `${timelineCount} 处 · 随字幕实时更新` : '通过 · 没有物理时间轴问题'}
            {:else if qaView.source === 'handoff'}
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
        {#if qaView.source === 'listen'}
          <MacButton
            variant="ghost"
            size="sm"
            icon
            onclick={jumpNext}
            disabled={!viewPending || detached}
            title="定位到下一条待核"
            ariaLabel="定位到下一条待核"
          >
            <Icon name="play" size={10} />
          </MacButton>
          <MacButton variant="ghost" size="sm" icon onclick={() => refreshQa()} title="刷新队列" ariaLabel="刷新队列">
            <Icon name="refresh" size={11} />
          </MacButton>
        {:else if qaView.source === 'handoff'}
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
          onclick={resetFloatPosition}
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
    {/if}

    <!--
      Stage 5：单行筛选条（来源下拉 + 横向 Chips + 章节筛选 + 工具），下面直接接列表。
      原来「来源分段 / 章节胶囊 / 类型分段」三层导航占掉约 100px 垂直空间。
    -->
    <div class="qa-bar" class:floating-bar={mode === 'floating'}>
      <SelectControl
        class="qa-source"
        selectClass="qa-source-sel"
        size="sm"
        value={qaView.source}
        ariaLabel="质检来源"
        title="切换质检来源"
        onchange={(e) => switchSource(e.currentTarget.value as QaSource)}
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
          {#if timelineDismissedScoped.length > 0}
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
              已忽略 <span class="qc">{timelineDismissedScoped.length}</span>
            </button>
          {/if}
        {:else if qaView.source === 'handoff'}
          {#each [
            { key: 'pending', label: '待核', count: handoffPendingScoped, title: '等待人耳听音确认的片段' },
            { key: 'resolved', label: '已解决', count: handoffResolvedScoped, title: '已处理完成的片段' },
            { key: 'all', label: '全部', count: handoffScoped.length, title: '查看全部交接记录' },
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
          {#if hasLowGroup}
            <span class="qa-div" aria-hidden="true"></span>
            {#each [
              { key: 'miss', label: '漏检', count: missCount },
              { key: 'low', label: '低置信', count: lowCount },
              { key: 'all', label: '全部', count: viewTotal },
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
          {/if}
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
            <IconButton
              class="qa-chapter-btn"
              label="按章节筛选"
              hint={qaView.chapterId === 'all'
                ? '全部章节'
                : (chapterRanges.find((c) => c.id === qaView.chapterId)?.title || '已选章节')}
              active={isOpen || qaView.chapterId !== 'all'}
              onclick={toggle}
            >
              <Icon name="filter" size={13} />
            </IconButton>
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
      {#if detached}
        <div class="empty">
          <div class="empty-icon"><Icon name="doc" size={18} /></div>
          <div class="empty-title">当前字幕不是这次转写的结果</div>
          <div class="empty-sub">{detachedReason}</div>
          <div class="source-chip" title={app.reviewSource?.path ?? ''}>
            <span>{app.reviewSource?.kind === 'draft' ? '暂存草稿' : '导入字幕'}</span>
            <b>{detachedSource}</b>
          </div>
          <div class="empty-tip">
            质检查的是转写结果；换一版字幕后队列暂停，避免删错句或补错区间。
          </div>
          {#if app.media}
            <MacButton variant="primary" size="md" class="empty-cta" onclick={goTranscribe}>去转写并生成质检</MacButton>
          {/if}
        </div>
      {:else if !items.length}
        <div class="empty">
          <div class="empty-icon"><Icon name={phase === 'idle' ? 'wave' : 'check'} size={18} /></div>
          {#if phase === 'idle' && reportFindings > 0}
            <div class="empty-title">队列为空，但报告里有 {reportFindings} 处待核</div>
            <div class="empty-sub">
              这通常是旧版本局部转写没有把队列落盘。请重新转写一次；若仍为空，到「设置 →
              日志与诊断」复制日志反馈。
            </div>
          {:else if phase === 'idle'}
            <div class="empty-title">还没有可核对的转写</div>
            <div class="empty-sub">转写完成后，这里会列出需要人工试听确认的片段；入口会一直保留。</div>
          {:else}
            <div class="empty-title">本次检查完成 · 0 处待核</div>
            <div class="empty-sub">
              检查了 {scanned.segments ?? 0} 个切片 / {scanned.cues ?? 0} 条字幕；
              另审计出 {scanned.coverage ?? 0} 段未覆盖空白。
            </div>
          {/if}
          <div class="coverage">
            <span class="cov" class:off={missCount === 0}>漏检 <b>{missCount}</b></span>
            <span class="cov" class:off={lowCount === 0}>低置信 <b>{lowCount}</b></span>
            <span class="cov off">
              空 {scanned.missed ?? 0} / 删 {scanned.dropped ?? 0} / 短 {scanned.suspect ?? 0}
            </span>
          </div>
        </div>
      {:else if !shown.length}
        <div class="empty">
          <div class="empty-icon"><Icon name={effectiveGroup === 'miss' ? 'search' : 'check'} size={18} /></div>
          <div class="empty-title">
            {#if effectiveGroup === 'miss' && missCount === 0}
              没有未覆盖空白
            {:else if effectiveGroup === 'low' && lowCount === 0}
              没有低置信条目
            {:else}
              {qaView.listenFilter === 'pending' ? '所有条目都已核对' : '这一栏没有条目'}
            {/if}
          </div>
          <div class="empty-sub">
            {#if effectiveGroup === 'miss' && missCount === 0}
              {hasLowGroup
                ? '主 VAD 切片里没有发现新的空白语音；可切到「低置信」查看切片内异常。'
                : '当前范围没有未覆盖空白或双引擎补漏项。'}
            {:else if effectiveGroup === 'low' && lowCount === 0}
              切片内没有空结果 / 短句 / 误删。
            {:else}
              可以切到「全部」回看已处理的记录。
            {/if}
          </div>
        </div>
      {:else}
        {#each shown as item (item.id)}
          {@const st = statusOf(item.id)}
          {@const res = resolutionOf(item.id)}
          {@const cueIndex = cueIndexForItem(Number(item.start), Number(item.end))}
          <article class="item" class:done={st !== 'pending'}>
            <button
              class="check"
              class:on={st !== 'pending'}
              onclick={() => toggle(item)}
              role="checkbox"
              aria-checked={st !== 'pending'}
              aria-label={st === 'pending' ? '标记为已核对' : '重新放回待核'}
              title={st === 'pending' ? '标记为已核对' : '重新放回待核'}
            >
              {#if st !== 'pending'}<Icon name="check" size={10} />{/if}
            </button>

            <div class="body">
              <div class="line1">
                <span class="kind k-{item.kind}">{KIND_LABEL[item.kind] ?? item.kind}</span>
                <span class="time">{tcShort(Number(item.start))} → {tcShort(Number(item.end))}</span>
                <span class="dur">{Number(item.dur ?? 0).toFixed(2)}s</span>
                {#if st !== 'pending'}
                  <span class="stamp">
                    <Icon name="check" size={8} />
                    {RESOLUTION_LABEL[res] ?? (st === 'skipped' ? '已跳过' : '已核对')}
                  </span>
                {/if}
              </div>

              {#if item.text}
                <div class="text">{item.text}</div>
              {/if}

              <div class="acts">
                <MacButton variant="ghost" size="sm" class="act" onclick={() => locate(item)} title="在核对台定位这一段">
                  <Icon name="target" size={10} />定位
                </MacButton>

                {#if item.kind === 'coverage' || item.kind === 'missed'}
                  <MacButton variant="primary" size="sm" class="act" onclick={() => fill(item)} disabled={busy}>
                    {#if app.qaFillId === item.id}<span class="spin"></span>{/if}
                    补录
                  </MacButton>
                  <MacButton
                    variant="ghost"
                    size="sm"
                    class="act"
                    onclick={() => act(item, { action: 'mark', status: 'done', resolution: 'not-speech' })}
                  >不是台词</MacButton>
                {:else if item.kind === 'dropped'}
                  <MacButton variant="secondary" size="sm" class="act" onclick={() => act(item, { action: 'restore' })}>
                    恢复原句
                  </MacButton>
                  <MacButton
                    variant="secondary"
                    size="sm"
                    class="act"
                    onclick={() => act(item, { action: 'mark', status: 'done', resolution: 'confirmed' })}
                  >确认删除</MacButton>
                {:else if item.kind === 'nonverbal'}
                  <MacButton
                    variant="secondary"
                    size="sm"
                    class="act"
                    onclick={() => act(item, { action: 'mark', status: 'done', resolution: 'kept' })}
                  >保留</MacButton>
                  <MacButton
                    variant="secondary"
                    size="sm"
                    class="act"
                    onclick={() => act(item, { action: 'mark', status: 'done', resolution: 'confirmed' })}
                  >确认删除</MacButton>
                {:else if item.kind === 'ensemble'}
                  <MacButton
                    variant="primary"
                    size="sm"
                    class="act"
                    onclick={() => act(item, { action: 'mark', status: 'done', resolution: 'kept' })}
                  >采纳补漏</MacButton>
                  {#if item.nearest_a}
                    <span class="ensemble-ref" title="主稿最近的句子">主稿：{item.nearest_a}</span>
                  {/if}
                {:else}
                  <MacButton
                    variant="secondary"
                    size="sm"
                    class="act"
                    onclick={() => act(item, { action: 'mark', status: 'done', resolution: 'kept' })}
                  >保留</MacButton>
                  <MacButton variant="destructive" size="sm" class="act" onclick={() => act(item, { action: 'delete_cue' })}>
                    删除此句
                  </MacButton>
                {/if}

                {#if cueIndex >= 0}
                  <MacButton
                    variant="ghost"
                    size="sm"
                    class="act"
                    onclick={() => runSecondOpinion([cueIndex])}
                    disabled={jobBusy() || secondOpinion.status === 'running'}
                    title={jobBusy()
                      ? '有任务在跑（同一时间只允许一个重任务）'
                      : secondOpinion.status === 'running'
                        ? '正在复核另一条…'
                        : `把这一句送给 ${selectedReviewEngineLabel() || '另一个引擎'} 再听一遍（换引擎约 20–40 秒）`}
                  >
                    {#if secondOpinion.status === 'running' && secondOpinion.requested.includes(cueIndex)}
                      <span class="spin"></span>复核中
                    {:else}
                      🎧 复核
                    {/if}
                  </MacButton>
                {/if}
                <MacButton variant="ghost" size="sm" class="act skip" onclick={() => act(item, { action: 'skip' })}>跳过</MacButton>
                {#if st !== 'pending'}
                  <MacButton variant="ghost" size="sm" class="act" onclick={() => toggle(item)}>放回</MacButton>
                {/if}
              </div>

              {#if cueIndex >= 0 && alternativeText(cueIndex)}
                <div class="alt">
                  <div class="alt-label">{resultEngineLabel() || selectedReviewEngineLabel()}</div>
                  <div class="alt-text">{alternativeText(cueIndex)}</div>
                  <div class="alt-acts">
                    <MacButton variant="primary" size="sm" class="act" onclick={() => adoptAlternative(cueIndex)}>
                      采用
                    </MacButton>
                    <MacButton variant="ghost" size="sm" class="act" onclick={() => dismissAlternative()}>收起</MacButton>
                  </div>
                </div>
              {/if}
            </div>
          </article>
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
  /* 停靠：填满右侧检查器的「质检待核」页签，不再覆盖画面 / 表格 / 侧栏。 */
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
  /* 浮窗：用户主动弹出时才出现；fixed + 可拖到任意位置。 */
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

  /* Stage 5 单行筛选条：来源下拉 + 横向可滚 Chips + 章节筛选 + 工具图标。 */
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
  .qa-bar :global(.qa-source-sel) {
    height: 24px;
    font-size: 11.5px;
    font-weight: 550;
    padding: 0 var(--sp-6) 0 var(--sp-2);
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
    mask-image: linear-gradient(to right, #000 calc(100% - 10px), transparent 100%);
    -webkit-mask-image: linear-gradient(to right, #000 calc(100% - 10px), transparent 100%);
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
  .qa-div {
    flex: 0 0 1px;
    width: 1px;
    height: 14px;
    background: var(--line);
    margin: 0 1px;
  }
  .qa-bar :global(.qa-chapter-btn),
  .qa-bar :global(.qa-tool) {
    flex: 0 0 auto;
    width: 24px;
    height: 24px;
  }
  .qa-tools {
    display: inline-flex;
    align-items: center;
    gap: 2px;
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
  .tqa-host {
    flex: 1;
    min-width: 0;
    min-height: 0;
    width: 100%;
    max-width: 100%;
    display: flex;
    overflow: hidden;
  }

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
  .qa-panel.dragging .qa-head {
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
  .icon-btn {
    appearance: none;
    border: 0;
    background: transparent;
    width: 24px;
    height: 24px;
    border-radius: 6px;
    display: grid;
    place-items: center;
    color: var(--ink-3);
    padding: 0;
    transition: background var(--dur-fast) var(--ease), color var(--dur-fast) var(--ease);
  }
  .icon-btn:hover:not(:disabled) {
    background: var(--fill);
    color: var(--ink);
  }
  .icon-btn:disabled {
    opacity: 0.35;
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

  /* 浮窗右下角的缩放手柄：只存在于 floating 模式。 */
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

  .empty {
    padding: var(--sp-6) var(--sp-5) 22px;
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 6px;
    text-align: center;
  }
  .empty-icon {
    width: 40px;
    height: 40px;
    border-radius: 12px;
    background: var(--fill);
    color: var(--ink-3);
    display: grid;
    place-items: center;
    margin-bottom: 2px;
  }
  .empty-title {
    font-size: 13px;
    line-height: 18px;
    font-weight: 600;
    color: var(--ink);
  }
  .empty-sub {
    font-size: 12px;
    line-height: 18px;
    color: var(--ink-3);
    max-width: 330px;
    overflow-wrap: anywhere;
  }
  .empty-tip {
    font-size: 11.5px;
    line-height: 16px;
    color: var(--ink-3);
    max-width: 330px;
    overflow-wrap: anywhere;
  }
  .source-chip {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    max-width: 100%;
    margin-top: 3px;
    padding: 3px var(--sp-2);
    border-radius: 6px;
    background: var(--fill);
    font-size: 12px;
    color: var(--ink-2);
  }
  .source-chip span {
    color: var(--ink-3);
    flex: 0 0 auto;
  }
  .source-chip b {
    min-width: 0;
    font-weight: 500;
    font-family: var(--font-mono);
    font-size: 11.5px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .empty-cta {
    margin-top: var(--sp-2);
  }

  .coverage {
    display: flex;
    gap: 6px;
    margin-top: var(--sp-2);
    flex-wrap: wrap;
    justify-content: center;
  }
  .cov {
    font-size: 11.5px;
    line-height: 16px;
    padding: 2px var(--sp-2);
    border-radius: var(--rad-pill);
    background: var(--accent-soft);
    color: var(--accent);
    font-variant-numeric: tabular-nums;
  }
  .cov b {
    font-weight: 600;
  }
  .cov.off {
    background: var(--fill);
    color: var(--ink-3);
  }

  .item {
    display: flex;
    gap: 9px;
    min-width: 0;
    max-width: 100%;
    padding: 11px 13px 10px var(--sp-3);
    position: relative;
    transition: background var(--dur-fast) var(--ease);
    animation: qaItemIn 180ms var(--ease) both;
  }
  @keyframes qaItemIn {
    from {
      opacity: 0;
      transform: translateY(3px);
    }
  }
  .item + .item {
    box-shadow: inset 0 1px 0 var(--separator-soft);
  }
  .item:hover {
    background: var(--row-hover);
  }
  .item.done {
    opacity: 0.64;
  }
  .item.done:hover {
    opacity: 0.82;
  }

  .check {
    appearance: none;
    width: 16px;
    height: 16px;
    flex: 0 0 16px;
    margin-top: 1px;
    border-radius: 5px;
    border: 1px solid var(--line);
    background: var(--raise);
    display: grid;
    place-items: center;
    color: var(--on-accent);
    padding: 0;
    transition: background var(--dur-fast) var(--ease),
      border-color var(--dur-fast) var(--ease), transform var(--dur-fast) var(--ease);
  }
  .check:hover {
    border-color: var(--accent);
  }
  .check:active {
    transform: scale(0.92);
  }
  .check.on {
    background: var(--control-on);
    border-color: var(--control-on);
  }

  .body {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: 5px;
  }

  .line1 {
    display: flex;
    align-items: baseline;
    gap: 7px;
    min-width: 0;
    font-size: 12px;
    line-height: 16px;
  }
  .kind {
    font-weight: 600;
    font-size: 11.5px;
    line-height: 16px;
    padding: 1px 7px;
    border-radius: var(--rad-pill);
    background: var(--fill);
    color: var(--ink-2);
    white-space: nowrap;
  }
  .k-coverage {
    background: var(--danger-soft);
    color: var(--danger);
  }
  .k-missed {
    background: var(--warn-soft);
    color: var(--warn);
  }
  .k-dropped {
    background: var(--danger-soft);
    color: var(--danger);
  }
  .k-suspect {
    background: var(--accent-soft);
    color: var(--accent);
  }
  .k-nonverbal {
    background: var(--fill);
    color: var(--ink-2);
  }
  .k-ensemble {
    background: var(--success-soft);
    color: var(--success);
  }
  .ensemble-ref {
    min-width: 0;
    max-width: 240px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    font-size: 11px;
    color: var(--ink-3);
  }
  .time {
    font-family: var(--font-mono);
    color: var(--ink-2);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }
  .dur {
    font-family: var(--font-mono);
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
  .stamp {
    margin-left: auto;
    display: inline-flex;
    align-items: center;
    gap: 3px;
    color: var(--success);
    white-space: nowrap;
  }

  .text {
    font-size: 13px;
    line-height: 19px;
    color: var(--ink);
    display: -webkit-box;
    -webkit-line-clamp: 2;
    -webkit-box-orient: vertical;
    overflow: hidden;
    overflow-wrap: anywhere;
  }

  .acts {
    display: flex;
    gap: var(--sp-1);
    flex-wrap: wrap;
    margin-top: 2px;
  }
  .acts :global(.act) {
    height: 22px;
    padding: 0 7px;
    font-size: 11.5px;
  }
  .acts :global(.act.skip) {
    margin-left: auto;
    color: var(--ink-3);
  }
  .alt {
    margin-top: 6px;
    padding: 6px var(--sp-2);
    border: 1px solid var(--accent-line, var(--line));
    border-radius: var(--rad-control);
    background: var(--accent-soft);
  }
  .alt-label {
    font-size: 11px;
    color: var(--ink-3);
    margin-bottom: 2px;
  }
  .alt-text {
    font-size: 12px;
    line-height: 1.45;
    white-space: pre-wrap;
    word-break: break-word;
    overflow-wrap: anywhere;
  }
  .alt-acts {
    display: flex;
    gap: 6px;
    margin-top: var(--sp-1);
  }

  .spin {
    width: 9px;
    height: 9px;
    flex: 0 0 9px;
    border-radius: 50%;
    border: 1.4px solid currentColor;
    border-top-color: transparent;
    animation: spin 650ms linear infinite;
  }
  @keyframes spin {
    to {
      transform: rotate(360deg);
    }
  }

  /* 紧凑模式（≤900px）：面板铺满工作区宽度，层级压到检查器抽屉（z 20）之下，
     打开抽屉时面板不会盖住正在编辑的当前句。 */
  @media (max-width: 900px) {
    .qa-panel {
      left: 8px;
      right: 8px;
      bottom: 8px;
      width: auto;
      max-height: min(58vh, 520px);
      z-index: 18;
    }
    .empty {
      padding: 18px 14px;
    }
  }
</style>
