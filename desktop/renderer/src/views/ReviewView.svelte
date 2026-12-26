<script lang="ts">
  /**
   * 核对工作台。
   *
   * 这一屏是整个应用最像「专业工具」的地方，交互必须对得上肌肉记忆：
   *
   * - 波形可缩放（滚轮 / 捏合 / 滑块）与平移（双指横移 / ⌥ 拖动选区外部），
   * - 单击波形 = 跳转；按住并移动超过 4px 才算框选——全局视图下 1px 就是好几秒，
   *   手抖绝不能把「单击」判成「框选」；
   * - 顶部刻度条与播放头两侧 8px 是专属擦洗区：按住拖动即可逐帧预览，
   *   视频进度条同样支持拖动，三者共用一个「暂停 → 跟手 seek → 松手恢复」的擦洗器；
   * - 底部字幕轨道用品牌蓝块表示「这段有字幕」：拖块体整体平移、拖两端改起止；
   *   双语同区间的多行作为一块成组编辑，提交走一次撤回；
   * - 播放头进入某句字幕时，底部表格滚到该句、右侧检查器同步选中（播放中也一样）；
   * - 跟随是持久化偏好：只有点按钮才会改变；跳转（哪怕暂停）会把播放头带回视窗，
   *   播放时则整页平移跟随。缩放/平移波形不会偷偷关掉它；
   * - 每一行都能单独重转，不会冲掉整张表；
   * - 质检面板通过 store 的 focusRange 定位到这里，跳转是真的跳。
   */
  import { tick as nextTick, untrack } from 'svelte';
  import ReviewHeader from '../components/review/ReviewHeader.svelte';
  import ReviewTransport from '../components/review/ReviewTransport.svelte';
  import ReviewWaveTrack from '../components/review/ReviewWaveTrack.svelte';
  import ReviewStage from '../components/review/ReviewStage.svelte';
  import ReviewTable from '../components/review/ReviewTable.svelte';
  import ReviewContextMenu from '../components/review/ReviewContextMenu.svelte';
  import ReviewVoiceDialog from '../components/review/ReviewVoiceDialog.svelte';
  import { api, logEvent } from '../lib/api';
  import { monitorVisual } from '../lib/monitorSource';
  import { app, applyCueTimes, closeFind, deleteCue, deleteCues, findState, isTranslationStale, play, previewRange, seekTo, qa, setTrackMode, setView as switchView, startProxyJob, toast, translationAt, transcribeRange } from '../lib/store.svelte';
  import { chapters, loadChapters, seekToMark } from '../lib/chapters.svelte';
  import { switchMonitorVideo } from '../lib/proxySwitch.svelte';
  import { cueMarks } from '../lib/reviewMargin';
  import { flagFilter, refocusAfterFlagFilter, resetFlagFilter, syncFlagFilterProjection } from '../lib/reviewFlags.svelte';
  import { exportRowClip, toggleRowFlag } from '../lib/reviewRowActions.svelte';
  import { scrollRowFor, tableProjection } from '../lib/reviewFlagTable';
  import { scrollRowIntoView } from '../lib/reviewScroll';
  import { resolveBookmarkIndex } from '../lib/reviewBookmark';
  import { proxyJobBusy } from '../lib/jobState';
  import { tc, tcShort } from '../lib/time';
  import { isTypingTarget } from '../lib/typing';
  import { flushCueDraftForCanvas } from '../lib/cueDraftCommit';
  import { clearDeleteAnchor, markCueDeleted, registerCueDelete, takeDeleteAnchor } from '../lib/reviewDelete';
  import { triggerResplitAtPlayhead } from '../lib/cueResplit.svelte';
  import { takeCanvasFocus } from '../lib/reviewFocus';
  import { videoGateState } from '../lib/videoFallback';
  import { useBlankFrameWatch } from '../lib/blankFrameWatch.svelte';
  import { type CueBlock, type CueDragState, clampCueDrag, cueDragTimes, planCueDrag, cueDragMoved, cueIndexAtTime, cueRange, deleteTargets, indicesForLaneKeys, keysInRangeTolerant, laneKey, mergeTargetsFor, nextRangeAnchor, rangeSelection, selectionForLaneKeys, stepIndexAfterDelete, stepSelection, waveHitZone } from '../lib/selection';
  import { CLICK_SLOP, CUE_EDGE as EDGE, FOCUS_ZOOM, HIT_ZONES, LANE_H, MIN_SPAN, RESIZE_H, RULER_H } from '../lib/reviewConstants';
  import { reviewDragPrefs } from '../lib/reviewDragPrefs.svelte';
  import { captionLinesAt, clampMenuPoint, cueDisplayText, cueIndexAtTimeExclusive } from '../lib/reviewCues';
  import { type CueRollDragState, type CueSeam, ROLL_DRAG_SLOP, applyCueDragLive, applyRollDragLive, planRollDrag, resolveWaveHover, resolveWaveLaneHover, rollDragChanges, rollDragMoved, rollbackCueDrag, rollbackRollDrag, seamDragTip, stepRollDrag } from '../lib/cueRoll';
  import { collectSnapTargets, snapCueTimes, snapThreshold } from '../lib/cueSnap';
  import { createScrubber, createScrubPan } from '../lib/scrub';
  import { createSeekGate } from '../lib/seekGate';
  import { createStageKeyframesLoader } from '../lib/stageKeyframes.svelte';
  import { KEYFRAME_SCRUB_MIN_INTERVAL_MS, createStageTrackpadScrubber, formatScrubDelta } from '../lib/stageTrackpadScrub';
  import { bindStallProbe, createVideoStallProbe } from '../lib/videoStallProbe';
  import { openMonitorPanel } from '../lib/monitorPanel.svelte';
  import {
    bindVideoFramePump,
    createFramePump,
    createPlayheadTracker,
    needsPlaybackFrames,
  } from '../lib/reviewPlaybackLoop';
  import { snapPrefs } from '../lib/snapPrefs.svelte';
  import { resetCondensedTracking, stepCondensedPlayback } from '../lib/condensedState.svelte';
  import {
    attachVideo,
    detachVideo,
    pausePlayback,
    resetRate,
    togglePlayback,
  } from '../lib/transport.svelte';
  import { clampTimelineView, focusTimelineSpan, revealTimelineView, sliderToSpan, spanToSlider, toggleFitView, zoomTimelineView } from '../lib/timelineView';
  import { binsForWidth, createFrameScheduler, paintReviewCanvas } from '../lib/waveformCanvas';
  import { appearance } from '../lib/appearanceState.svelte';
  import { cachedPeaks, peakCacheKey, planViewportRestore, readViewportForRestore, rememberViewport, resolveCueIndex, snapshotOf, storePeaks, takeExplicitJump } from '../lib/reviewViewport';
  import { claimTranslationDefault, planInitialReviewView } from '../lib/reviewStart';
  import { createReviewFind } from '../lib/reviewFind.svelte';
  import { rowHeightFor, virtualWindow } from '../lib/reviewTable';
  import { clampStageHeight, readStageHeight, saveStageHeight, stageMaxHeight } from '../lib/stagePrefs';

  let { engine = $bindable('whisper') }: { engine?: string } = $props();

  let video = $state<HTMLVideoElement | null>(null);
  let waveWrap = $state<HTMLDivElement | null>(null);
  let canvas = $state<HTMLCanvasElement | null>(null);
  let rowsEl = $state<HTMLDivElement | null>(null);

  let peaks = $state<number[]>([]);
  let peaksFrom = $state(0);
  let peaksSpan = $state(0);
  let loadingPeaks = $state(false);
  let videoFailed = $state(false);
  let scrollTop = $state(0);
  let viewH = $state(0);
  let waveW = $state(0);
  // 波形高度：默认 80（D 稿），拖底部把手可调并记住。2026-11-21 曾随字幕轨道抬到 88，轨道回到 17 后一并回到 80。
  // 监看区高度（0 = 16:9 自然高度）。偏好与纯计算都在 lib/stagePrefs。
  let stageHeight = $state(readStageHeight());
  const maxStageHeight = $derived(stageMaxHeight(typeof window !== 'undefined' ? window.innerHeight : 900));

  function setStageHeight(h: number) {
    const next = clampStageHeight(h, typeof window !== 'undefined' ? window.innerHeight : 900);
    stageHeight = next;
    saveStageHeight(next);
  }

  const savedHeight = Number(localStorage.getItem('kikusub.waveHeight') || 0);
  let waveHeight = $state(Math.max(72, Math.min(300, savedHeight || 80)));

  // 波形视窗（秒）。duration 来自媒体元数据。
  const duration = $derived(app.media?.duration ?? 0);
  let viewStart = $state(0);
  let viewSpan = $state(60);
  /** `<video>` 元数据就绪后才 seek 历史播放头（早于 loadedmetadata 写 currentTime 会被丢掉）。 */
  let videoMetaReady = $state(false);
  /** 已经为哪部影片恢复过现场（每次换片只恢复一次）。 */
  let restoreDoneFor = '';
  /** 当前核对台里实际挂载的影片路径，用于换片前把上一条现场落盘。 */
  let openedPath = '';
  /** 全片适应前记住的视窗；再次 ⇧Z 恢复。 */
  let preFitView = $state<{ start: number; span: number } | null>(null);
  /** 拖字幕块时命中的参考线；松开 / 取消即清空。 */
  let snapGuide = $state<number | null>(null);
  /** 跟随是持久化用户偏好：只由按钮改变，缩放 / 平移 / 跳转 / 点行都不许悄悄关掉它。 */
  let follow = $state(localStorage.getItem('kikusub.follow') !== '0');
  let selection = $state<{ start: number; end: number } | null>(null);

  // 交互常量统一在 `lib/reviewConstants.ts`（单一来源 + 契约对账守卫）。改之前先读那里的注释。

  // 光标与高亮（悬停/拖动的字幕块用 key 标识，双语同区间的两行算同一块）
  let waveCursor = $state('crosshair');
  let hoverKey = $state('');
  let dragKey = $state('');
  let seamTime = $state<number | null>(null);
  let cueTip = $state<{ x: number; label: string } | null>(null);
  /** 音轨/字幕表右键菜单；`mergeBlocked` = 选中不连续时菜单里的说明文字。 */
  let contextMenu = $state<{
    x: number;
    y: number;
    t: number;
    index: number;
    merge: number[];
    mergeBlocked: string;
  } | null>(null);
  /** 底部字幕轨道多选：存块 key（`start:end`），双语同区间算一块。 */
  let laneSelection = $state<string[]>([]);
  $effect(() => registerCueDelete(() => void deleteSelectedNow()));
  /**
   * ⇧ 连选的锚点行：最近一次普通单击 / ⌘ 单击的那一行。连选后**不移动**锚点，
   * 这样连续按 ⇧ 调整终点时始终从同一句开始扩（和 Finder 一致）。
   * 不用 `play.selected`：它会跟着播放头走，锚点会被播放悄悄改掉。
   */
  let rangeAnchor = -1;
  /** 只保留仍存在的块：整表被转写/导入替换后，旧 key 会让工具条卡住、行也不高亮。 */
  const multiKeys = $derived(laneSelection.filter((key) => app.cues.some((cue) => laneKey(cue) === key)));
  /** 「以此句音频新建音色」浮层：命名 + 可选参考文本。 */
  let voiceDialog = $state<{ index: number; name: string; refText: string } | null>(null);

  // 视频进度条拖动
  let trackDrag = $state(false);
  // 最近一次自动滚到/选中过的字幕行，避免同一句反复滚动
  let lastRevealed = -1;

  // 有代理就走代理：Chromium 解不开 MKV / HEVC，原片喂进去只会黑屏。
  // 挂了封面图时 `video` 退回原片（声音仍要从片源出），画面由 `.poster` 层负责。
  const visual = $derived(monitorVisual(app.media));
  const src = $derived(visual.video);
  const proxyBusy = $derived(proxyJobBusy());
  // 黑屏兜底计时（容器卡死时 `<video>` 可能既不报 error 也不触发 loadedmetadata）。
  // 生命周期与判定都在 lib/blankFrameWatch，这里只保留接线。
  const blankWatch = useBlankFrameWatch({
    getVideo: () => video,
    getMedia: () => app.media,
    getSrc: () => src,
    onReset: () => {
      videoFailed = false;
    },
  });
  const videoGate = $derived(
    videoGateState({
      hasMedia: Boolean(app.media),
      hasVideo: Boolean(app.media?.has_video),
      proxyReason: app.media?.proxy_reason ?? '',
      proxyReady: Boolean(app.media?.proxy_ready),
      proxyBusy,
      failed: videoFailed,
      blankTimedOut: blankWatch.timedOut,
    }),
  );

  // 当前播放到的字幕。双语 SRT 的两行区间完全相同，必须一起显示。
  // 纯计算在 lib/reviewCues（二分查找 + 分块 + 轨道拼行），这里只保留依赖。
  const captionLines = $derived.by(() => {
    // 显式依赖：切换显示模式或译文更新时，画面字幕要立刻跟着变
    void app.track;
    void app.translations[app.trackLang]?.texts.length;
    return captionLinesAt(app.cues, play.time, app.track, translationAt);
  });

  const cueIndex = $derived(cueIndexAtTimeExclusive(app.cues, play.time));

  /**
   * 当前画面对应的「字幕块」区间。双语 SRT 的日/中两行完全同区间，
   * 表格高亮与检查器都必须认这一整块，而不是只认第一条。
   */
  const activeKey = $derived.by(() => {
    const c = cueIndex >= 0 ? app.cues[cueIndex] : null;
    return c ? `${c.start}:${c.end}` : '';
  });

  // 双语是**固定双行高**：自动测量会和虚拟滚动的绝对定位打架（开发文档 §6.3.2）。
  // 窗口计算是纯函数，在 lib/reviewTable.ts（可单测，也不占这里的行数预算）。
  const rowHeight = $derived(rowHeightFor(app.track));
  /** 页边记号：待核 / 已核来自质检队列；蓝铅笔只在「原文」模式下点——译文已经摊在表里时它什么也没多说。 */
  const marks = $derived(cueMarks(app.cues, qa.payload, app.track === 'source' ? app.translations[app.trackLang]?.texts : null));
  const vwin = $derived(
    virtualWindow({ scrollTop, viewH, total: app.cues.length, rowH: rowHeight }),
  );
  const rowStart = $derived(vwin.start);
  const rowEnd = $derived(vwin.end);
  /** 表格行投影：虚拟窗口 + 疑难筛选 + 页边记号，一次算完（`lib/reviewFlagTable.ts`）。 */
  const rows = $derived(tableProjection(app.cues, app.uncertain, flagFilter.only, rowStart, rowEnd, rowHeight));
  const flagFiltered = $derived(rows.filtered);

  const zoomX = $derived(duration > 0 ? Math.max(1, duration / Math.max(viewSpan, 0.001)) : 1);
  const progressPct = $derived(
    Math.max(0, Math.min(100, duration > 0 ? (play.time / duration) * 100 : 0)),
  );
  const busy = $derived(
    app.job?.status === 'queued' ||
      app.job?.status === 'running' ||
      app.job?.status === 'cancelling',
  );
  const rangeBusy = $derived(busy && app.jobMeta?.scope === 'range');

  // ---------------- 视窗与坐标 ----------------
  /**
   * 改视窗只负责缩放/平移；跟随是独立偏好，绝不在这里被顺手关掉。
   * 专业剪辑软件也不会因为缩放时间线就取消「跟随播放头」。
   */
  function setView(start: number, span: number) {
    const next = clampTimelineView(start, span, duration, MIN_SPAN);
    viewStart = next.start;
    viewSpan = next.span;
  }

  /**
   * 跳转（包括暂停状态下点字幕）后把播放头带回视窗。
   *
   * 以前只有「播放中 + 跟随」才会平移视窗，于是暂停时点一句远处的字幕，
   * 视频跳到了对应帧，波形上的播放头却跑出画面外；用户只能先开跟随再敲空格。
   * 现在跟随开启时，任何 seek 都会补一次平移，不要求先播放。
   */
  function revealPlayhead(t = play.time) {
    const next = revealTimelineView({ start: viewStart, span: viewSpan }, t, duration, MIN_SPAN, follow);
    if (next.start !== viewStart) viewStart = next.start;
  }

  function xOf(time: number) {
    return ((time - viewStart) / (viewSpan || 1)) * waveW;
  }

  function timeAt(clientX: number) {
    if (!waveWrap) return 0;
    const r = waveWrap.getBoundingClientRect();
    const ratio = Math.max(0, Math.min(1, (clientX - r.left) / Math.max(1, r.width)));
    return viewStart + ratio * viewSpan;
  }

  /** 把某部影片的现场落盘（默认当前片）。切换影片前必须先调一次。 */
  function persistViewport(path = app.media?.path ?? '') {
    if (!path) return;
    // 还没给这部片定过现场（历史恢复 / 首次默认态都还没跑）就不要写：
    // 那一刻视窗还是「全片 1.0×」的复位值，写下去会变成现场快照，
    // 下一次打开反而把它当用户位置恢复回来了。
    if (restoreDoneFor !== path) return;
    rememberViewport(
      path,
      snapshotOf(app.cues, play.selected, play.time, viewStart, viewSpan, selection),
    );
  }

  // 章节标记按媒体加载；检查器里的「将选区设为章节」需要当前时间选区。
  $effect(() => {
    const path = app.media?.path ?? '';
    if (path) void loadChapters(true);
  });
  $effect(() => {
    chapters.selection = selection ? { start: selection.start, end: selection.end } : null;
  });

  // 媒体变化：先把上一条的现场落盘，再视窗归零、清空选区与波形
  $effect(() => {
    void app.media?.id;
    void app.media?.duration;
    const path = app.media?.path ?? '';
    // 此刻还没执行下面的复位：viewStart / viewSpan / play.time 仍是上一条的值，
    // 所以这里落盘拿到的才是用户离开时的现场（不是归零后的）。
    if (openedPath && openedPath !== path) persistViewport(openedPath);
    openedPath = path;
    videoMetaReady = false;
    restoreDoneFor = '';
    const d = app.media?.duration ?? 0;
    play.duration = d;
    viewStart = 0;
    viewSpan = d || 60;
    preFitView = null;
    snapGuide = null;
    untrack(() => resetRate(false));
    selection = null;
    rangeAnchor = -1;
    peaks = [];
    peaksFrom = 0;
    peaksSpan = 0;
    hoverKey = '';
    dragKey = '';
    seamTime = null;
    rollDrag = null;
    cueTip = null;
    prevFlagFiltered = false; lastRevealed = -1; resetFlagFilter();
    stageScrub.cancel();
  });

  // ---------------- 波形包络 ----------------
  let peakSeq = 0;
  let peakTimer = 0;

  async function fetchPeaks(id: string, from: number, span: number, width: number) {
    const bins = binsForWidth(width);
    const key = peakCacheKey(id, from, span, bins);
    const hit = cachedPeaks(key);
    if (hit) {
      // 进程内缓存命中：切回核对台时不再闪一帧空白，也不再发同一个请求
      peaks = hit;
      peaksFrom = from;
      peaksSpan = span;
      loadingPeaks = false;
      return;
    }
    const seq = ++peakSeq;
    loadingPeaks = true;
    try {
      const data = await api.peaks(id, { from, to: from + span, bins });
      if (seq !== peakSeq) return;
      peaks = data.peaks;
      peaksFrom = from;
      peaksSpan = span;
      storePeaks(key, data.peaks);
    } catch {
      if (seq === peakSeq) peaks = [];
    } finally {
      if (seq === peakSeq) loadingPeaks = false;
    }
  }

  $effect(() => {
    const id = app.media?.id;
    const width = waveW;
    const from = viewStart;
    const span = viewSpan;
    if (!id || width <= 0 || span <= 0) return;
    const hit = cachedPeaks(peakCacheKey(id, from, span, binsForWidth(width)));
    if (hit) {
      // 同步命中：不等 70ms 防抖，也不重新请求——切页回来时波形立刻就在
      peaks = hit;
      peaksFrom = from;
      peaksSpan = span;
      loadingPeaks = false;
      return;
    }
    clearTimeout(peakTimer);
    peakTimer = window.setTimeout(() => void fetchPeaks(id, from, span, width), 70);
    return () => clearTimeout(peakTimer);
  });

  // ---------------- 画布 ----------------
  /** 画法整段在 lib/waveformCanvas.ts：组件只负责传当前状态。 */
  function draw() {
    if (!canvas || !waveWrap) return;
    paintReviewCanvas({
      canvas,
      waveWrap,
      peaks,
      peaksFrom,
      peaksSpan,
      viewStart,
      viewSpan,
      cues: app.cues,
      selectedIndex: play.selected,
      playTime: play.time,
      activeKey,
      hoverKey,
      dragKey,
      laneSelection,
      snapGuide,
      seamTime,
      seamActive: dragMode === 'cue-roll',
      rulerH: RULER_H,
      laneH: LANE_H,
      resizeH: RESIZE_H,
    });
  }

  const drawScheduler = createFrameScheduler(draw);

  $effect(() => {
    void peaks;
    void viewStart;
    void viewSpan;
    void app.cues;
    void play.selected;
    void activeKey;
    void hoverKey;
    void dragKey;
    void laneSelection;
    void app.theme, appearance.palette;
    void waveW;
    void snapGuide;
    void seamTime;
    void play.time;
    drawScheduler.schedule();
  });

  $effect(() => {
    if (!waveWrap) return;
    const ro = new ResizeObserver(() => {
      waveW = waveWrap?.clientWidth ?? 0;
      drawScheduler.schedule();
    });
    ro.observe(waveWrap);
    waveW = waveWrap.clientWidth;
    return () => { ro.disconnect(); drawScheduler.cancel(); };
  });

  // ---------------- 播放头 / 擦洗 ----------------

  // 所有写 `video.currentTime` 的路径（连点章节 / 拖播放头 / 逐帧 / 现场恢复）都过
  // 这一道单飞闸门：一次只有一个在途 seek，其余只覆盖「最新落点」。
  // 连点 40 次章节时旧代码会同时砸 40 个 seek，Chromium 不断中止再开新的，
  // 画面就停在旧帧上「卡死」——这是问题二的 A 类根因。
  const seekGate = createSeekGate({ getVideo: () => video });
  const stageKeyframes = createStageKeyframesLoader();
  let stageScrubHud = $state<{ timeText: string; deltaText: string; keyframe: boolean } | null>(null);
  let stageScrubActive = $state(false);
  $effect(() => {
    const m = app.media;
    const useProxy = Boolean(m?.proxy_ready && m.monitor_visual !== 'image');
    const hasVisualVideo = Boolean(m && (useProxy || m.has_video));
    stageKeyframes.sync({ mediaId: m?.id ?? '', useProxy, proxyVersion: m?.proxy_version ?? '', hasVisualVideo });
  });
  const stageScrub = createStageTrackpadScrubber({
    getDuration: () => duration,
    getTime: () => play.time,
    getPlaying: () => Boolean(video && !video.paused && !video.ended),
    getKeyframes: () => stageKeyframes.list,
    onBegin: () => { scrub.cancel(); stageScrubActive = true; },
    onEnd: () => { stageScrubActive = false; },
    pause: () => video?.pause(),
    resume: () => { if (video && video.paused) void video.play().catch(() => {}); },
    setTime: (t) => { play.time = t; play.stopAt = 0; },
    seekKeyframe: (t) => seekGate.request(t, { minIntervalMs: KEYFRAME_SCRUB_MIN_INTERVAL_MS }),
    seekFallback: (t) => seekGate.request(t),
    commitSeek: (t, onLanded) => seekGate.request(t, { exact: true, onLanded }),
    onFinish: (t) => { resetCondensedTracking(t); revealPlayhead(t); },
    onHud: (hud) => {
      stageScrubHud = hud ? { timeText: tc(hud.targetTime, false), deltaText: formatScrubDelta(hud.deltaSec), keyframe: hud.keyframe } : null;
    },
  });
  $effect(() => { if (app.view !== 'review') stageScrub.cancel(); });

  // 擦洗：拖动播放头或进度条时，play.time 立刻跟手，video.currentTime 最多每 110ms 写一次，
  // 避免一次拖动触发上百个 seek 请求把解码器拖死。状态机在 lib/scrub.ts。
  const scrub = createScrubber({
    getVideo: () => video,
    getDuration: () => duration,
    getPlaying: () => play.playing,
    setTime: (t) => {
      play.time = t;
      play.stopAt = 0;
    },
    onFinish: (t) => revealPlayhead(t),
    seek: (t) => seekGate.request(t),
    // 松手落点必须精确：走闸门的 exact 通道，等落点兑现后再恢复播放。
    flushSeek: (t, onLanded) => seekGate.request(t, { exact: true, onLanded }),
  });

  /**
   * 播放头拖到边缘后的自动推进（NLE 的 edge autoscroll）。
   *
   * 指针位置由 pointermove 记下，推进由 rAF 驱动：指针压住不动时不会再发事件，
   * 只有每帧自己算速度才能「一直滚」。擦洗与推进器都在 lib/scrub.ts。
   */
  const scrubPan = createScrubPan({
    // 擦洗被外部定位打断（scrub.cancel）时立刻停止推进，别让视窗自己漂
    isDragging: () => scrub.active && dragMode === 'playhead',
    getRect: () => waveWrap?.getBoundingClientRect() ?? null,
    getView: () => ({ start: viewStart, span: viewSpan }),
    getDuration: () => duration,
    clampStart: (start, span) => clampTimelineView(start, span, duration, MIN_SPAN).start,
    setView: (start) => setView(start, viewSpan),
    advance: (delta) => scrub.set(scrub.target + delta),
  });

  const playhead = createPlayheadTracker({
    stepPan: () => scrubPan.step(),
    getVideo: () => video,
    scrubActive: () => scrub.active || stageScrub.active,
    play,
    follow: () => follow,
    getView: () => ({ start: viewStart, span: viewSpan }),
    setViewStart: (start) => {
      viewStart = start;
    },
    duration: () => duration,
    clampView: (start, span) => clampTimelineView(start, span, duration, MIN_SPAN),
    seeking: () => seekGate.busy,
    onPlayingTick: (t, vid) => stepCondensedPlayback(t, vid, (target, onLanded) => seekGate.request(target, { exact: true, onLanded })),
  });
  const playbackLoop = createFramePump({
    shouldRun: () =>
      needsPlaybackFrames({
        scrubbing: scrub.active,
        video,
        stopAt: play.stopAt,
        hidden: document.hidden,
      }),
    frame: () => playhead.step(),
  });
  // 停滞看门狗：双轨判活（时间 + 解码帧数），nudge → reload → give-up 分级恢复。
  // 采样只在播放时跑（暂停 0 定时器），判定逻辑在 lib/videoHealth.ts。
  const stallProbe = createVideoStallProbe({
    getVideo: () => video,
    hasVideo: () => Boolean(app.media?.has_video),
    onStall: (action, detail) => {
      logEvent(action === 'give-up' ? 'error' : 'warn', `video-${action === 'give-up' ? 'stall' : 'recover'}`, detail);
      if (action === 'give-up') toast('画面解码停滞，可尝试重新打开或压制代理', 'error');
    },
  });

  function bindVideo(node: HTMLVideoElement) {
    // `{@attach}` 运行在 tracked $effect 内：必须整体 untrack，否则 pump.kick()->shouldRun()
    // 读到刚写过的 video / play.stopAt 会触发无限拆装循环（effect_update_depth_exceeded）。
    return untrack(() => {
      video = node;
      attachVideo(node);
      const unbindLoop = bindVideoFramePump(node, playbackLoop, document, window, {
        onForeground: () => stallProbe.restart(),
      });
      // 暂停 / 播完把镜像归零；verify_video_stall.mjs 读 __kikusubVideoHealth 断言无误杀。
      const unbindHealth = bindStallProbe(node, stallProbe, () => (play.playing = false));
      (window as any).__kikusubVideoHealth = stallProbe.counts;
      return () => untrack(() => {
        unbindHealth();
        // 组件级闸门只能 cancel 不能 dispose（`{#if src}` 重建节点后仍要继续用）。
        stageScrub.cancel();
        seekGate.cancel();
        unbindLoop();
        detachVideo(node);
        video = null;
      });
    });
  }

  // 播放状态或擦洗状态变化时唤醒帧泵：暂停/擦洗完就自然停转，不用额外收尾。
  $effect(() => {
    if (scrub.active || play.playing) playbackLoop.kick();
  });

  // 波形高度拖拽
  let resizeStart: { y: number; h: number } | null = null;

  function onResizeDown(e: PointerEvent) {
    e.stopPropagation();
    e.preventDefault();
    resizeStart = { y: e.clientY, h: waveHeight };
    try {
      (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
    } catch {
      /* ignore */
    }
  }

  function onResizeMove(e: PointerEvent) {
    if (!resizeStart) return;
    const next = Math.max(72, Math.min(300, resizeStart.h + (e.clientY - resizeStart.y)));
    waveHeight = next;
  }

  function onResizeUp() {
    if (!resizeStart) return;
    resizeStart = null;
    localStorage.setItem('kikusub.waveHeight', String(Math.round(waveHeight)));
    drawScheduler.schedule();
  }

  // 所有「定位」入口都通过 seekNonce 进来，视频与播放头不会各走各的
  let seenSeek = 0;
  $effect(() => {
    const nonce = play.seekNonce;
    if (nonce === seenSeek) return;
    seenSeek = nonce;
    // 只依赖 nonce：play.time / playAfterSeek 用 untrack 读，否则「读一下再写回」
    // 会让这个 effect 自己触发自己（effect_update_depth_exceeded）。
    const request = untrack(() => ({ time: play.time, play: play.playAfterSeek }));
    // 消费即清：本 effect 是它唯一的读者，留着 true 只会在下一次跳转时多播一次。
    play.playAfterSeek = false;
    const t = Math.max(0, Math.min(request.time, video?.duration || duration || request.time));
    // 暂停时的跳转也要让播放头可见（跟随开启时）；视频尚未绑定也要平移波形
    untrack(() => revealPlayhead(t));
    if (!video) return;
    stageScrub.cancel();
    scrub.cancel(t);
    // 走闸门而不是直写：连点章节时只保留最后一个落点，不把解码器踩死。
    // 起播必须等**落点兑现**（`onLanded`）——闸门可能把这次请求排队、甚至整条去重，
    // 那时立刻 `play()` 播的是上一处位置（常常在出点之后），下一帧就被判「已到出点」
    // 而暂停：现场症状就是「试听跳到片段结尾，然后再也播不动」。
    seekGate.request(t, {
      exact: true,
      onLanded: () => {
        if (request.play && video && video.paused) void video.play().catch(() => {});
      },
    });
  });

  /**
   * 恢复这部影片上次的工作现场；没有现场时用「第 1 条 + ~50× 视野」的默认态。
   *
   * 时机由 `videoMetaReady` 把关（`<video>` 的 loadedmetadata）：早于它 seek 会被
   * 浏览器丢弃，缩放也没有 duration 可夹。显式跳转（双引擎复核 / 质检面板点
   * 时间码）在 `focusRange()` 里记过一笔，这里消费掉并且**整次跳过历史恢复**，
   * 保证「用户刚点的那一下」不会被旧位置覆盖。
   *
   * 默认态（`lib/reviewStart`）解决的是长片第一次打开时「全片 1.0× + 播放头停在
   * 片头黑场」：没有快照就聚焦第 1 条字幕，而不是把整部片压进几百像素。
   */
  $effect(() => {
    const media = app.media;
    const ready = videoMetaReady;
    const d = duration;
    if (!media || !ready || d <= 0 || restoreDoneFor === media.path) return;
    const raw = readViewportForRestore(media.path);
    // 既没有现场快照、字幕也还没来：等字幕到了再定默认态（否则会停在片头全片）。
    // 这里先不记 restoreDoneFor，effect 会在 cues 变化时再跑一次。
    if (!raw && !app.cues.length) return;
    restoreDoneFor = media.path;
    const explicit = takeExplicitJump(media.path);
    const plan = planViewportRestore(raw, d, MIN_SPAN, { explicit });
    if (plan) {
      if (plan.span > 0) setView(plan.viewStart, plan.span);
      if (plan.selection) selection = { start: plan.selection.start, end: plan.selection.end };
      const index = resolveCueIndex(app.cues, raw);
      if (index !== null) {
        play.selected = index;
        play.selectNonce += 1;
      }
      // metadata 已经就绪：这里的 seek 一定落得下去
      if (plan.seekTo !== null) seekTo(plan.seekTo);
      return;
    }
    const start = explicit ? null : planInitialReviewView(d, app.cues, MIN_SPAN);
    if (!start) return;
    setView(start.viewStart, start.span);
    play.selected = start.cueIndex;
    play.selectNonce += 1;
    if (start.seekTo !== null) seekTo(start.seekTo);
  });

  /**
   * 已经挂了译文轨就默认双语：首次满足「有字幕 + 有译文轨」即消耗本次启动名额，
   * 仅当当时确实处于 `'source'` 时才自动翻成 `'both'`；之后用户选什么就是什么。
   */
  $effect(() => {
    const hasTrack = Boolean(app.translations[app.trackLang]);
    if (!app.cues.length || !hasTrack) return;
    if (claimTranslationDefault() && app.track === 'source') setTrackMode('both');
  });

  // 质检 / 选区聚焦请求
  let seenFocus = 0;
  $effect(() => {
    const req = play.focus;
    if (!req || req.nonce === seenFocus) return;
    seenFocus = req.nonce;
    // 右栏「聚焦」/ 质检定位也统一 69×：区间本身仍然框出来，但倍率不叠加。
    const span = focusSpan();
    const center = (req.start + req.end) / 2;
    // 这是程序化定位，不是用户手势：不要顺手关掉跟随
    setView(center - span / 2, span);
    selection = { start: req.start, end: req.end };
  });

  // ---------------- 交互 ----------------
  type DragMode =
    | 'none'
    | 'pending' // 已按下但还没超过阈值：仍可能只是单击
    | 'select'
    | 'playhead'
    | 'pan'
    | 'cue-move'
    | 'cue-l'
    | 'cue-r'
    | 'cue-roll'
    | 'resize-l'
    | 'resize-r';

  let dragMode: DragMode = $state('none');
  let dragAnchor = 0;
  let dragMoved = false;
  let downX = 0;
  let downY = 0;
  let panStartX = 0;
  let panStartView = 0;

  let cueDrag: CueDragState | null = null;
  let rollDrag: CueRollDragState | null = null;

  // 播放 / 暂停的动作层在 `lib/transport.svelte.ts`（本文件只剩别名，省行数预算）。
  const togglePlay = togglePlayback;

  /** 指针按在画布上：先 flush 草稿 + 移走文本焦点，否则空格仍被当成打字（见 lib/reviewFocus.ts）。 */
  const canvasFocus = (e: PointerEvent) =>
    takeCanvasFocus(e, document.activeElement as HTMLElement | null, flushCueDraftForCanvas);

  function seek(time: number) {
    // 外部定位打断在途擦洗，且不把播放重新拉起来
    stageScrub.cancel();
    scrub.cancel(time);
    scrubPan.reset();
    seekTo(time);
  }

  // ---------------- 视频进度条（逐帧拖动预览） ----------------
  function timeFromTrack(clientX: number, el: HTMLElement) {
    const r = el.getBoundingClientRect();
    const ratio = Math.max(0, Math.min(1, (clientX - r.left) / Math.max(1, r.width)));
    return ratio * (duration || 0);
  }

  function onTrackPointerDown(e: PointerEvent) {
    if (e.button !== 0 || duration <= 0) return;
    e.preventDefault();
    canvasFocus(e);
    trackDrag = true;
    stageScrub.cancel();
    try {
      (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
    } catch {
      /* ignore */
    }
    scrub.begin(timeFromTrack(e.clientX, e.currentTarget as HTMLElement));
  }

  function onTrackPointerMove(e: PointerEvent) {
    if (!trackDrag) return;
    scrub.set(timeFromTrack(e.clientX, e.currentTarget as HTMLElement));
  }

  function onTrackPointerUp(e: PointerEvent) {
    if (!trackDrag) return;
    trackDrag = false;
    try {
      (e.currentTarget as HTMLElement).releasePointerCapture(e.pointerId);
    } catch {
      /* ignore */
    }
    scrub.end();
    rangeAnchor = nextRangeAnchor(rangeAnchor, laneSelection.length, cueIndexAtTime(app.cues, play.time));
  }

  function wavePoint(e: PointerEvent) {
    const r = (waveWrap as HTMLDivElement).getBoundingClientRect();
    return { x: e.clientX - r.left, y: e.clientY - r.top, w: r.width, h: r.height };
  }

  /**
   * ⌘ 单击选一块字幕（表格行 / 波形主体 / 底部轨道条共用）。
   *
   * 基准是「当前句」：用户已经选中第 3 句，⌘ 点第 4 句就是 {3,4}，不需要先 ⌘ 点在 3 上。
   * 取消选中（⌘ 点已选的那块）时把当前行移到剩下的一块，避免当前行留在选中集合之外。
   */
  function metaSelect(i: number): void {
    const cue = app.cues[i];
    if (!cue) return;
    const anchor = app.cues[play.selected];
    const step = stepSelection(laneSelection.length > 1 ? laneSelection : [], anchor ? laneKey(anchor) : '', laneKey(cue));
    laneSelection = step.keys;
    const first = step.kept ? i : indicesForLaneKeys(app.cues, step.keys)[0];
    const target = first >= 0 ? first : i;
    clearDeleteAnchor(); play.selected = target; rangeAnchor = target;
    selection = selectionForLaneKeys(app.cues, laneSelection);
    drawScheduler.schedule();
  }

  /**
   * ⇧ 单击（表格行 / 底部轨道块共用）：从锚点到这一句整段连选（含两端），
   * 并把时间选区设成「首块起点 → 末块终点」，方便在音轨上微调后同步到转写页。
   * 不 seek：跟随模式下跟过去会把视窗从选中的这一大段上带走。
   */
  function rangeSelectTo(i: number): void {
    const anchor =
      rangeAnchor >= 0 && rangeAnchor < app.cues.length ? rangeAnchor : play.selected;
    rangeAnchor = anchor;
    const range = rangeSelection(app.cues, anchor, i);
    if (!range) return;
    laneSelection = range.keys;
    selection = { start: range.start, end: range.end };
    // 默认视窗是全片，长选区两端拖不住：只在选区比视窗宽时缩到刚好装下（不放大、不 seek）。
    const span = range.end - range.start;
    if (span > viewSpan) setView(range.start - Math.max(0.2, span * 0.06), span * 1.12);
    clearDeleteAnchor(); play.selected = i;
    drawScheduler.schedule();
  }

  function beginPlayhead(t: number, clientX: number) {
    dragMode = 'playhead';
    dragMoved = true;
    waveCursor = 'ew-resize';
    // 武装交给第一次 pointermove：单击刻度条时指针本来就在近缘热区里，
    // 不能因为按下的位置靠边就自己滚起来。
    scrubPan.arm(clientX);
    stageScrub.cancel();
    scrub.begin(t);
  }

  function beginSelectRange(a: number, b: number) {
    dragMode = 'select';
    dragMoved = true;
    dragAnchor = a;
    selection = { start: Math.min(a, b), end: Math.max(a, b) };
    laneSelection = [];
  }

  // 命中哪一端、吸附候选与邻句边界都在 lib 里算（纯函数、可单测）；
  // 全景视图里很短的一句两端抓手会重叠，那里已经把它当「移动」处理。
  function beginCueDrag(e: PointerEvent, block: CueBlock, x: number, forcedEdge?: 'move' | 'start' | 'end') {
    const targets = collectSnapTargets(app.cues, block.indices, play.time, duration);
    const plan = planCueDrag(app.cues, block, x, xOf, timeAt(e.clientX), play.time, duration, EDGE, targets);
    cueDrag = plan.drag;
    dragMode = plan.mode as typeof dragMode;
    dragKey = block.key; hoverKey = block.key; seamTime = null; waveCursor = plan.cursor;
    if (forcedEdge && forcedEdge !== plan.edge) {
      plan.drag.edge = forcedEdge;
      dragMode = forcedEdge === 'move' ? 'cue-move' : forcedEdge === 'start' ? 'cue-l' : 'cue-r';
      waveCursor = forcedEdge === 'move' ? 'grabbing' : 'ew-resize';
    }
    selection = null;
    if (block.indices.length) { clearDeleteAnchor(); play.selected = block.indices[0]; }
  }

  function updateCueDrag(t: number) {
    const drag = cueDrag;
    if (!drag) return;
    const max = duration > 0 ? duration : Math.max(drag.end, viewStart + viewSpan);
    const base = cueDragTimes(drag, t, max);
    const snapped = snapCueTimes(
      base,
      drag.edge,
      drag.snapTargets,
      snapThreshold(waveW, viewSpan),
      max,
      drag.activeGuide,
      snapPrefs.enabled,
    );
    // 吸附之后再夹一次邻句边界：磁吸不能把块吸到邻居身上（0ms 贴齐仍允许）。
    // 传 `drag` 的原始起止当基准：改动前就重叠的两条要能朝分离方向拖开
    // （不给基准的话一按下就会被边界弹走，见 `clampCueDrag` 的注释）。
    const bounded = clampCueDrag(snapped, drag.edge, drag.bounds, {
      start: drag.start,
      end: drag.end,
    });
    const { start, end } = bounded;
    const keptSnap = start === snapped.start && end === snapped.end;
    drag.activeGuide = keptSnap ? snapped.guide : null;
    snapGuide = drag.activeGuide;
    if (drag.curStart === start && drag.curEnd === end) return;
    drag.curStart = start;
    drag.curEnd = end;
    applyCueDragLive(app.cues, drag.indices, start, end);
    const mid = (start + end) / 2;
    cueTip = {
      x: Math.max(44, Math.min(Math.max(44, waveW - 44), xOf(mid))),
      label: `${tcShort(start)} → ${tcShort(end)}`,
    };
    drawScheduler.schedule();
  }

  function finishCueDrag() {
    const drag = cueDrag;
    cueDrag = null;
    dragMode = 'none';
    dragKey = '';
    cueTip = null;
    snapGuide = null;
    waveCursor = 'crosshair';
    if (!drag) return;
    if (!cueDragMoved(drag)) {
      // 点了一下字幕块：和点表格行一样 seek，并把选区落到这一句。
      selection = { start: drag.start, end: drag.end };
      seek(drag.start + 0.02);
      return;
    }
    const start = drag.curStart as number;
    const end = drag.curEnd as number;
    laneSelection = [`${start}:${end}`];
    if (reviewDragPrefs.selectAfterDrag && end > start) selection = { start, end };
    void applyCueTimes(drag.indices.map((index) => ({ index, start, end })));
  }

  function beginRollDrag(e: PointerEvent, seam: CueSeam) {
    const targets = collectSnapTargets(app.cues, [...seam.left.indices, ...seam.right.indices], play.time, duration);
    rollDrag = planRollDrag(seam, timeAt(e.clientX), targets);
    dragMode = 'cue-roll'; dragKey = seam.left.key; hoverKey = seam.left.key;
    seamTime = seam.seamTime; waveCursor = 'col-resize'; selection = null;
    clearDeleteAnchor(); play.selected = seam.left.indices[0]; rangeAnchor = seam.left.indices[0];
  }

  function updateRollDrag(t: number, clientX: number, clientY: number) {
    if (!rollDrag) return;
    if (!rollDrag.moved && Math.hypot(clientX - downX, clientY - downY) < ROLL_DRAG_SLOP) return;
    rollDrag.moved = true;
    const res = stepRollDrag(rollDrag, t, snapThreshold(waveW, viewSpan), duration, snapPrefs.enabled);
    rollDrag.activeGuide = res.guide; snapGuide = res.guide; seamTime = res.time;
    if (rollDrag.curTime === res.time) return;
    rollDrag.curTime = res.time;
    applyRollDragLive(app.cues, rollDrag, res.time);
    cueTip = seamDragTip(res.time, xOf, waveW);
    drawScheduler.schedule();
  }

  function finishRollDrag() {
    const drag = rollDrag;
    rollDrag = null; dragMode = 'none'; dragKey = ''; seamTime = null; cueTip = null; snapGuide = null; waveCursor = 'crosshair';
    if (!drag) return;
    if (!rollDragMoved(drag)) {
      rollbackRollDrag(app.cues, drag); drawScheduler.schedule(); seek(drag.initialSeam); return;
    }
    const t = drag.curTime as number;
    laneSelection = [`${drag.left.start}:${t}`];
    void applyCueTimes(rollDragChanges(drag), '联动调整相邻字幕接缝');
  }

  function onWavePointerCancel(e: PointerEvent) {
    try { (e.currentTarget as HTMLElement).releasePointerCapture?.(e.pointerId); } catch { /* ignore */ }
    if (cueDrag) { rollbackCueDrag(app.cues, cueDrag); cueDrag = null; }
    if (rollDrag) { rollbackRollDrag(app.cues, rollDrag); rollDrag = null; }
    if (dragMode === 'playhead') { scrub.cancel(); scrubPan.reset(); }
    dragMode = 'none'; dragKey = ''; seamTime = null; cueTip = null; snapGuide = null; waveCursor = 'crosshair';
    drawScheduler.schedule();
  }

  function updateHover(e: PointerEvent) {
    if (!waveWrap) return;
    const pt = wavePoint(e);
    const zone = waveHitZone(pt, xOf(play.time), HIT_ZONES);
    const next = resolveWaveHover(zone, app.cues, pt.x, xOf, waveW, EDGE);
    if (hoverKey !== next.hoverKey) hoverKey = next.hoverKey;
    if (seamTime !== next.seamTime) seamTime = next.seamTime;
    waveCursor = next.cursor;
    cueTip = next.cueTip;
  }

  function onWavePointerDown(e: PointerEvent) {
    if (!waveWrap || e.button !== 0) return;
    e.preventDefault();
    canvasFocus(e);
    contextMenu = null;
    try {
      (e.currentTarget as HTMLElement).setPointerCapture?.(e.pointerId);
    } catch {
      /* 合成事件 / 已释放的 pointerId：忽略即可，拖动逻辑不依赖捕获 */
    }
    const pt = wavePoint(e);
    const t = timeAt(e.clientX);
    dragMoved = false;
    downX = e.clientX;
    downY = e.clientY;
    cueTip = null;

    if (e.altKey) {
      dragMode = 'pan';
      panStartX = e.clientX;
      panStartView = viewStart;
      waveCursor = 'grabbing';
      // ⌥ 拖动只是临时平移视窗；跟随偏好保持不变（下次跳转/播放仍会带回播放头）
      return;
    }

    const zone = waveHitZone(pt, xOf(play.time), HIT_ZONES);
    // 1) 顶部刻度条与波形主体的播放头 ±8px：专属擦洗区（底部字幕轨道优先，不被播放头拦截）
    if (zone === 'ruler' || zone === 'playhead') {
      beginPlayhead(t, e.clientX);
      return;
    }

    // 2) 底部字幕轨道：接缝中心 ±4px 联动 Roll Edit，外缘/块体单侧裁剪或整体移动
    if (zone === 'lane') {
      const hit = resolveWaveLaneHover(app.cues, pt.x, xOf, EDGE);
      if (hit.kind !== 'empty') {
        const targetIdx = hit.kind === 'seam' ? hit.seam.left.indices[0] : hit.block.indices[0];
        if (e.metaKey || e.ctrlKey) { metaSelect(targetIdx); dragMode = 'none'; return; }
        if (e.shiftKey) { rangeSelectTo(targetIdx); dragMode = 'none'; return; }
        if (hit.kind === 'seam') { beginRollDrag(e, hit.seam); return; }
        laneSelection = [hit.block.key]; rangeAnchor = targetIdx;
        beginCueDrag(e, hit.block, pt.x, hit.edge);
        return;
      }
      if (laneSelection.length) {
        laneSelection = [];
        drawScheduler.schedule();
      }
      dragMode = 'pending';
      dragAnchor = t;
      return;
    }

    // 4) 波形主体：⌘ 点在句子范围内 = 多选（和底部轨道条同一个 key）；
    //    Shift 直接框选；否则先当作「可能是单击」。
    if (e.metaKey || e.ctrlKey) {
      const hit = app.cues.findIndex((cue) => cue.start <= t && t <= cue.end);
      if (hit >= 0) {
        metaSelect(hit);
        return;
      }
    }
    if (e.shiftKey) {
      beginSelectRange(play.time, t);
      return;
    }
    dragMode = 'pending';
    dragAnchor = t;
  }

  function onWavePointerMove(e: PointerEvent) {
    if (!waveWrap) return;
    if (dragMode === 'none') {
      updateHover(e);
      return;
    }
    const t = Math.max(0, Math.min(duration || viewStart + viewSpan, timeAt(e.clientX)));
    if (dragMode === 'pan') {
      const dx = e.clientX - panStartX;
      const shift = -(dx / Math.max(1, waveW)) * viewSpan;
      setView(panStartView + shift, viewSpan);
      dragMoved = true;
      return;
    }
    if (dragMode === 'pending') {
      // 超过阈值才升级成框选：全局视图下 1px 可能是好几秒，
      // 但手抖不该把「单击跳转」判成「框选了几秒」。
      if (Math.hypot(e.clientX - downX, e.clientY - downY) < CLICK_SLOP) return;
      beginSelectRange(dragAnchor, t);
      return;
    }
    if (dragMode === 'playhead') {
      // 越界时把指针夹回可视区：外侧由 scrubPan 推进视窗与时间，
      // 不能让 timeAt(越界 x) 把播放头一步跳到视窗外。
      scrubPan.move(e.clientX);
      const rect = waveWrap.getBoundingClientRect();
      const x = Math.max(rect.left, Math.min(rect.left + rect.width, e.clientX));
      scrub.set(timeAt(x));
      return;
    }
    if (dragMode === 'cue-move' || dragMode === 'cue-l' || dragMode === 'cue-r') {
      updateCueDrag(t);
      return;
    }
    if (dragMode === 'cue-roll') {
      updateRollDrag(t, e.clientX, e.clientY);
      return;
    }
    if (!selection) return;
    if (dragMode === 'resize-l' || dragMode === 'resize-r') {
      selection = dragMode === 'resize-l'
        ? { start: Math.min(t, selection.end - 0.05), end: selection.end }
        : { start: selection.start, end: Math.max(t, selection.start + 0.05) };
      laneSelection = keysInRangeTolerant(app.cues, selection.start, selection.end);
      dragMoved = true;
      return;
    }
    dragMoved = true;
    selection = { start: Math.min(dragAnchor, t), end: Math.max(dragAnchor, t) };
  }

  // 工作现场定时落盘：播放头/视窗/选区一起存，重启或切页回来能接上。
  // 不在 $effect 里直接写：播放时 play.time 每帧变化，会变成每帧一次 localStorage。
  $effect(() => {
    const media = app.media;
    if (!media) return;
    const path = media.path;
    const timer = setInterval(() => {
      // 换片后旧 effect 的清理可能晚一拍：只写仍然挂着的那部片
      if (app.media?.path === path) persistViewport(path);
    }, 1500);
    return () => {
      clearInterval(timer);
      // 卸载（切去别的页面）时补一次；换片的情况由媒体变化 effect 负责
      if (app.media?.path === path) persistViewport(path);
    };
  });

  /** 右键菜单落点：贴光标、不越窗（夹取口径在 `lib/reviewCues.ts`，两边共用）。 */
  function menuAt(e: MouseEvent, t: number, index: number) {
    const plan = mergeTargetsFor(app.cues, laneSelection, selection);
    const { x, y } = clampMenuPoint(e.clientX, e.clientY, {
      width: window.innerWidth,
      height: window.innerHeight,
    });
    contextMenu = { x, y, t, index, merge: plan.indices, mergeBlocked: plan.reason };
  }

  /** 波形区右键：按时间命中字幕，命中就顺带选中它。 */
  function onWaveContextMenu(e: MouseEvent) {
    e.preventDefault();
    const t = Math.max(0, Math.min(duration || Number.POSITIVE_INFINITY, timeAt(e.clientX)));
    const hit = cueIndexAtTime(app.cues, t);
    if (hit >= 0) { clearDeleteAnchor(); play.selected = hit; }
    menuAt(e, t, hit);
  }

  /** 字幕表整行右键：选中这一行。 */
  function onCueContextMenu(e: MouseEvent, index: number) {
    e.preventDefault();
    e.stopPropagation();
    clearDeleteAnchor(); play.selected = index;
    menuAt(e, app.cues[index]?.start ?? timeAt(e.clientX), index);
  }

  async function deleteSelectedNow() {
    if (!app.cues.length) {
      toast('当前没有可删除的字幕', 'warn');
      return;
    }
    const indices = deleteTargets(app.cues, laneSelection, play.selected);
    if (!indices.length) {
      toast('先在底部字幕轨道点选一条，⌘ 点击可以多选', 'warn');
      return;
    }
    const anchor = Math.min(...indices);
    const ok = indices.length > 1 ? (await deleteCues(indices)) > 0 : await deleteCue(indices[0]);
    if (!ok) return;
    if (indices.length === 1) toast('已删除这条字幕（⌘Z 可撤销）');
    laneSelection = [];
    lastRevealed = -1;
    play.selected = app.cues.length ? Math.min(anchor, app.cues.length - 1) : -1;
    play.selectNonce += 1;
    markCueDeleted(anchor, app.cuesRevision, app.translationsRevision);
  }

  /** 供 App 的「删除选中的字幕」快捷键调用。 */
  export function api_deleteSelected() {
    void deleteSelectedNow();
  }

  function onWavePointerUp(e: PointerEvent) {
    try {
      (e.currentTarget as HTMLElement).releasePointerCapture?.(e.pointerId);
    } catch {
      /* ignore */
    }
    const mode = dragMode;
    if (mode === 'playhead') {
      dragMode = 'none';
      scrub.end();
      scrubPan.reset();
      rangeAnchor = nextRangeAnchor(rangeAnchor, laneSelection.length, cueIndexAtTime(app.cues, play.time));
      return;
    }
    if (mode === 'pan') {
      dragMode = 'none';
      waveCursor = 'crosshair';
      return;
    }
    if (mode === 'cue-move' || mode === 'cue-l' || mode === 'cue-r') {
      finishCueDrag();
      return;
    }
    if (mode === 'cue-roll') {
      finishRollDrag();
      return;
    }
    if (mode === 'pending') {
      // 没超过阈值 = 单击跳转；绝不因为手抖变成框选
      dragMode = 'none';
      selection = null;
      seek(dragAnchor);
      rangeAnchor = nextRangeAnchor(rangeAnchor, laneSelection.length, cueIndexAtTime(app.cues, dragAnchor));
      return;
    }
    dragMode = 'none';
    if (mode === 'select' || mode === 'resize-l' || mode === 'resize-r') {
      if (mode === 'select' && (!selection || !dragMoved || selection.end - selection.start < 0.08)) {
        const t = selection ? selection.start : dragAnchor;
        selection = null; seek(t);
        rangeAnchor = nextRangeAnchor(rangeAnchor, laneSelection.length, cueIndexAtTime(app.cues, t));
      } else if (selection) {
        if (mode === 'select') laneSelection = keysInRangeTolerant(app.cues, selection.start, selection.end);
        const hit = laneSelection.length ? indicesForLaneKeys(app.cues, laneSelection) : [];
        if (hit.length) { play.selected = hit[0]; rangeAnchor = hit[0]; }
      }
    }
  }

  function onWaveWheel(e: WheelEvent) {
    e.preventDefault();
    if (duration <= 0) return;
    const panning = e.shiftKey || (Math.abs(e.deltaX) > Math.abs(e.deltaY) && !e.ctrlKey);
    if (panning) {
      const delta = e.shiftKey ? e.deltaY : e.deltaX;
      setView(viewStart + (delta / Math.max(1, waveW)) * viewSpan, viewSpan);
      return;
    }
    // 触控板捏合在 macOS 上是 ctrlKey=true 的 wheel
    const factor = Math.exp(e.deltaY * (e.ctrlKey ? 0.012 : 0.0022));
    zoomAt(timeAt(e.clientX), factor);
  }

  function zoomAt(time: number, factor: number) {
    const next = zoomTimelineView({ start: viewStart, span: viewSpan }, time, factor, duration, MIN_SPAN);
    setView(next.start, next.span);
  }

  function zoomSliderInput(e: Event) {
    const v = Number((e.currentTarget as HTMLInputElement).value);
    // 0=全景，100=最深
    const span = sliderToSpan(v, duration, MIN_SPAN);
    const center = play.time;
    setView(center - span / 2, span);
  }

  const sliderValue = $derived(spanToSlider(viewSpan, duration, MIN_SPAN));

  /** 聚焦统一用同一个 span：duration / 69。媒体还没就绪时才退回 2–12 秒。 */
  const focusSpan = () => focusTimelineSpan(duration, viewSpan, MIN_SPAN, FOCUS_ZOOM);

  /** 一键聚焦：把播放头附近放大到固定 69×（不随当前缩放叠加）。 */
  function focusPlayhead() {
    const span = focusSpan();
    setView(play.time - span / 2, span);
    follow = true;
  }

  function focusSelection() {
    if (!selection) return;
    const span = focusSpan();
    const center = (selection.start + selection.end) / 2;
    setView(center - span / 2, span);
  }

  function toggleFollow() {
    follow = !follow;
    // 开启的瞬间就把当前播放头带回画面，不必先播放一下
    if (follow) revealPlayhead(play.time);
  }

  function selectCue(i: number, doSeek = true, withRange = false) {
    const cue = app.cues[i];
    if (!cue) return;
    clearDeleteAnchor(); play.selected = i;
    rangeAnchor = i;
    // 普通单击 = 单选。集合必须同步成 {这一句}，否则之后 ⌘ 点第二句只能得到一条。
    laneSelection = [laneKey(cue)];
    if (withRange) selection = cueRange(cue);
    if (doSeek) seek(cue.start + 0.02);
  }

  // ---------------- 查找与替换（⌘F，覆盖原文 / 译文 / 双语） ----------------
  // 命中 / 跳过 / 当前处 / 替换都收在 lib/reviewFind.svelte.ts；这里只接线。
  const find = createReviewFind();

  async function retranscribeRow(i: number) {
    if (busy) {
      toast('已有任务在跑，请先等它完成或中途打断', 'warn');
      return;
    }
    const cue = app.cues[i];
    if (!cue) return;
    play.selected = i;
    await transcribeRange({
      start: cue.start,
      end: cue.end,
      engine,
      label: `第 ${i + 1} 条`,
    });
  }

  async function transcribeSelection() {
    if (!selection) return;
    if (busy) {
      toast('已有任务在跑，请先等它完成或中途打断', 'warn');
      return;
    }
    await transcribeRange({
      start: selection.start,
      end: selection.end,
      engine,
      label: '选区',
      padStart: 0.1,
      padEnd: 0.2,
    });
  }

  function sendSelectionToTranscribe() {
    if (!selection) return;
    app.slice = {
      start: tcShort(selection.start),
      end: tcShort(selection.end),
      nonce: (app.slice?.nonce ?? 0) + 1,
    };
    switchView('transcribe');
    toast('已把时间选区同步到转写页，可直接开始局部转写');
  }

  /**
   * 把某一句滚进视野。
   *
   * 注意传进来的 `i` 是**真实下标**（`app.cues` 里的位置），而疑难筛选会把表格投影
   * 成只剩标记行：此时第 520 句在列表里可能是第 3 行，直接拿 520 算偏移会把列表
   * 滚到筛选结果之外（表现就是「点波形跳过去了，表格纹丝不动」）。
   * 行位置换算走 `scrollRowFor()`，滚动动画本身在 `lib/reviewScroll.ts`。
   */
  function revealRow(i: number) {
    if (!rowsEl) return;
    const row = scrollRowFor(rows, i, rows.filtered);
    if (row < 0) return;
    scrollRowIntoView(rowsEl, row, { rowHeight, instant: play.playing });
  }

  /**
   * 播放头（点波形 / 拖播放头 / 播放中）进入某句字幕时：
   * 底部表格滚到那一行，右侧检查器切到那一条。
   * 双语同区间的两行以块内第一条为准，表格里整块都会高亮。
   */
  $effect(() => {
    const hit = cueIndex;
    if (hit < 0) return;
    const hitCue = app.cues[hit];
    if (!hitCue) return;
    const key = `${hitCue.start}:${hitCue.end}`;
    const selected = app.cues[play.selected];
    // 用户点的是同一块里的第 2/3 行（双语/三语）时保留他的选择，
    // 不要因为我们“块内第一条”的规则把选中行抢回去。
    const selectedInBlock = Boolean(
      selected && `${selected.start}:${selected.end}` === key,
    );
    let first = hit;
    while (first > 0 && `${app.cues[first - 1].start}:${app.cues[first - 1].end}` === key) {
      first -= 1;
    }
    if (first === lastRevealed) return;
    lastRevealed = first;
    if (isTypingTarget()) return;
    // 筛选态下播放头那句多半不在表里：别把选中行拖到看不见的行上（那会把
    // 「退出筛选回不到原句」变成另一个版本），只把列表滚到最近的标记句。
    if (rows.filtered && !rows.flagged.has(first)) {
      revealRow(first);
      return;
    }
    if (!selectedInBlock && play.selected !== first) { clearDeleteAnchor(); play.selected = first; rangeAnchor = nextRangeAnchor(rangeAnchor, laneSelection.length, first); }
    revealRow(selectedInBlock ? play.selected : first);
  });

  /**
   * 程序化选中（转写选区完成 / 右键添加字幕 / 查找定位）必须强制滚到目标行。
   * cueIndex 的 effect 有 lastRevealed 去重：局部转写的新句经常落在同一下标，
   * 只改 play.selected 会被当成「已经在看这句」而不滚动——用户必须手动点一下
   * 新字幕才能让底部和右侧同步。selectNonce 每次自增，绕过去重。
   */
  let seenSelect = 0;
  $effect(() => {
    const nonce = play.selectNonce;
    if (nonce === seenSelect) return;
    seenSelect = nonce;
    const index = untrack(() => play.selected);
    if (index < 0 || index >= app.cues.length) return;
    lastRevealed = index;
    revealRow(index);
  });

  // 字幕被删除 / 切割 / 合并后，多选里的旧 key 已经不存在：悄悄清掉。
  $effect(() => {
    void app.cuesRevision;
    if (!laneSelection.length) return;
    const keys = new Set(app.cues.map((cue) => `${cue.start}:${cue.end}`));
    const next = laneSelection.filter((key) => keys.has(key));
    if (next.length !== laneSelection.length) laneSelection = next;
  });

  // 疑难筛选进出后重新定位（作废滚动去重锚点 + 选中最近的一句），逻辑在 lib。
  let prevFlagFiltered = false;
  $effect(() => {
    const filtered = flagFiltered;
    syncFlagFilterProjection(filtered);
    if (filtered === prevFlagFiltered) return;
    prevFlagFiltered = filtered; lastRevealed = -1;
    void nextTick().then(refocusAfterFlagFilter);
  });
  // 切回「原文 / 译文 / 双语」时，表格要滚到当前时间对应的那一句（双语双行高，等 DOM 更新后 revealRow）。
  let lastTrackKey = `${app.track}:${app.trackLang}`;
  $effect(() => {
    const key = `${app.track}:${app.trackLang}`;
    if (key === lastTrackKey) return;
    lastTrackKey = key;
    const hit = untrack(() => cueIndex);
    const target = hit >= 0 ? hit : untrack(() => play.selected);
    if (target < 0 || target >= app.cues.length) return;
    lastRevealed = -1;
    play.selected = target;
    play.selectNonce += 1;
    void nextTick().then(() => revealRow(target));
  });

  // 跟随是持久偏好：重开应用也记住用户的选择
  $effect(() => {
    localStorage.setItem('kikusub.follow', follow ? '1' : '0');
  });

  $effect(() => {
    if (!rowsEl) return;
    const ro = new ResizeObserver(() => {
      viewH = rowsEl?.clientHeight ?? 0;
    });
    ro.observe(rowsEl);
    viewH = rowsEl.clientHeight;
    return () => ro.disconnect();
  });

  // 菜单 / 快捷键
  export function api_play() {
    togglePlay();
  }
  /** 只暂停，不切换（离开核对台时用；幂等，见 `lib/transport.svelte.ts`）。 */
  export function api_pause() {
    pausePlayback();
  }
  export function api_step(delta: number) {
    const at = takeDeleteAnchor(app.cuesRevision, app.translationsRevision);
    const next = stepIndexAfterDelete(app.cues.length, play.selected, at, delta);
    if (app.cues[next]) selectCue(next);
  }

  /** Esc：只清时间选区，不动当前行 / 多选集合。返回是否真的清掉了。 */
  export function api_clearSelection(): boolean {
    if (!selection) return false;
    selection = null;
    rangeAnchor = play.selected;
    return true;
  }
  export function api_focus() {
    focusPlayhead();
  }

  /** ⇧Z：全片适应 / 回到上一次缩放。 */
  export function api_toggleFit() {
    const next = toggleFitView({ start: viewStart, span: viewSpan }, preFitView, duration, MIN_SPAN);
    preFitView = next.saved;
    setView(next.view.start, next.view.span);
  }

  /** 供 App 的「在播放头重断为两句」快捷键调用。 */
  export function api_resplitAtPlayhead() {
    void triggerResplitAtPlayhead(laneSelection, selection, () => { laneSelection = []; selection = null; });
  }
  /** 供 App 的「查找：上一处 / 下一处」快捷键调用。 */
  export function api_findStep(delta: number) {
    if (!findState.open) return;
    find.go(delta);
  }
</script>

<div class="review">
  <ReviewHeader bind:engine />
  <div class="stage">
    <ReviewStage
      {src}
      poster={visual.poster}
      posterFit={app.media?.monitor_fit ?? 'cover'}
      hasVideo={Boolean(app.media?.has_video)}
      mediaName={app.media?.name ?? ''}
      onpickcover={() => openMonitorPanel('cover')}
      {captionLines}
      {stageHeight}
      maxStageHeight={maxStageHeight}
      ondragbar={(h) => setStageHeight(h)}
      onwheelscrub={(e) => { if (stageScrub.onWheel(e)) e.preventDefault(); }}
      scrubHud={stageScrubHud}
      scrubActive={stageScrubActive}
      gate={videoGate}
      proxyReason={app.media?.proxy_reason ?? ''}
      onvideo={(node) => (video = node)}
      attach={bindVideo}
      onerror={(el) => {
        videoFailed = true;
        blankWatch.failed();
        logEvent('warn', 'video-error', `code=${el.error?.code ?? '?'} src=${el.currentSrc.slice(0, 160)}`);
      }}
      onloadedmetadata={(el) => {
        videoFailed = false;
        play.duration = el.duration || duration;
        const t = play.time;
        // 探针发起的 video.load() 会自行恢复 currentTime，这里让位避免双重 seek 冲刷音频。
        if (t > 0.2 && !stallProbe.reloading) el.currentTime = t;
        // 现场的恢复 effect 等这个开关：metadata 之前 seek 会被浏览器丢掉
        videoMetaReady = true;
      }}
      onloadeddata={(el) => {
        // 首帧真正出来：兜底计时与提示都作废（慢盘误判最多闪一下）。
        // videoWidth 为 0 说明容器读到了但视频轨道解不出来，仍要按黑屏处理。
        if (!blankWatch.firstFrame(el)) return;
        videoFailed = false;
      }}
      onstartproxy={() => void startProxyJob()}
      onimportproxy={() => void switchMonitorVideo()}
    />
  </div>

  <ReviewTransport
    playing={play.playing}
    time={play.time}
    {duration}
    {progressPct}
    fps={app.media?.video_fps ?? null}
    {trackDrag}
    {zoomX}
    {sliderValue}
    {follow}
    {selection}
    laneSelection={multiKeys}
    {rangeBusy}
    ontogglePlay={togglePlay}
    onTrackDown={onTrackPointerDown}
    onTrackMove={onTrackPointerMove}
    onTrackUp={onTrackPointerUp}
    onZoomAt={zoomAt}
    onZoomSlider={zoomSliderInput}
    onFocus={focusPlayhead}
    onFit={api_toggleFit}
    onToggleFollow={toggleFollow}
    onDelete={deleteSelectedNow}
    onTranscribe={transcribeSelection}
    onFocusSelection={focusSelection}
    onSendSelection={sendSelectionToTranscribe}
    onSeekSelection={() => selection && seekTo(selection.start, { stopAt: selection.end, play: true })}
    onClearLane={() => { laneSelection = []; rangeAnchor = play.selected; }}
    onClearSelection={() => { selection = null; rangeAnchor = play.selected; }}
  />

  <div class="timeline">
    <ReviewWaveTrack
      height={waveHeight}
      cursor={waveCursor}
      dragging={dragMode !== 'none'}
      marks={chapters.marks}
      {duration}
      {viewStart}
      {viewSpan}
      rulerH={RULER_H}
      playTime={play.time}
      bookmarkTime={app.bookmark?.time ?? null}
      playheadX={xOf(play.time)}
      {waveW}
      selectionLeft={selection ? xOf(selection.start) : null}
      selectionWidth={selection ? xOf(selection.end) - xOf(selection.start) : 0}
      {cueTip}
      {loadingPeaks}
      hasPeaks={peaks.length > 0}
      onwrap={(node) => (waveWrap = node)}
      oncanvas={(node) => (canvas = node)}
      onpointerdown={onWavePointerDown}
      onpointermove={onWavePointerMove}
      onpointerup={onWavePointerUp}
      onpointercancel={onWavePointerCancel}
      onpointerleave={(e) => {
        if (dragMode === 'none') {
          hoverKey = '';
          seamTime = null;
          cueTip = null;
          waveCursor = 'crosshair';
        }
      }}
      onwheel={onWaveWheel}
      oncontextmenu={onWaveContextMenu}
      onseekmark={(id) => seekToMark(id)}
      onview={(start) => setView(start, viewSpan)}
      onselectionresize={(edge, e) => {
        if (e.button !== 0) return;
        e.stopPropagation();
        e.preventDefault();
        canvasFocus(e);
        contextMenu = null;
        cueTip = null;
        try { waveWrap?.setPointerCapture?.(e.pointerId); } catch { /* ignore */ }
        dragMode = edge === 'l' ? 'resize-l' : 'resize-r';
      }}
      onfocusplayhead={focusPlayhead}
      onresizedown={onResizeDown}
      onresizemove={onResizeMove}
      onresizeup={onResizeUp}
    />
  </div>

  <ReviewTable
    view={{
      track: app.track,
      rows: rows.rows,
      rowStart,
      rowEnd,
      rowIndices: rows.indices,
      total: rows.total,
      rowHeight,
      padTop: rows.padTop,
      padBottom: rows.padBottom,
      selected: play.selected,
      multiKeys,
      activeKey,
      marks,
      flaggedRows: rows.flagged,
      bookmarkRow: resolveBookmarkIndex(app.cues, app.bookmark),
      matchedSet: find.matchedCues,
      findCue: find.current?.cue ?? -1,
      busy,
      displayText: cueDisplayText,
      translationAt,
      isStale: isTranslationStale,
      highlight: find.highlight,
      ordinalFor: find.ordinalFor,
      skippedFor: find.skippedFor,
    }}
    find={{
      open: findState.open,
      query: findState.query,
      replacement: findState.replacement,
      caseSensitive: findState.caseSensitive,
      count: find.matches.length,
      total: findState.pos,
      rawTotal: find.rawMatches.length,
      skipped: find.skippedCount,
      busy: find.busy,
      prevKey: find.prevKey,
      nextKey: find.nextKey,
      onQuery: find.setQuery,
      onReplacement: find.setReplacement,
      onGo: find.go,
      onReplace: () => void find.replaceCurrent(),
      onSkip: find.skip,
      onReplaceAll: find.replaceAll,
      onToggleCase: () => {
        findState.caseSensitive = !findState.caseSensitive;
        find.resetSession();
      },
      onClose: closeFind,
    }}
    onscroll={(top) => (scrollTop = top)}
    rowclick={(i, e) => {
      if (e.metaKey || e.ctrlKey) {
        metaSelect(i);
        return;
      }
      if (e.shiftKey) {
        rangeSelectTo(i);
        return;
      }
      selectCue(i, true, true);
    }}
    rowcontext={onCueContextMenu}
    rowaudition={(i) => previewRange(app.cues[i].start, app.cues[i].end)}
    rowretranscribe={retranscribeRow}
    rowflag={toggleRowFlag}
    rowclip={exportRowClip}
    onrows={(node) => (rowsEl = node)}
    findInput={find.bindInput}
  />
  <ReviewContextMenu
    bind:menu={contextMenu}
    bind:selection
    bind:laneSelection
    bind:voiceDialog
  />
  <ReviewVoiceDialog bind:dialog={voiceDialog} />
</div>

<style>
  /* 核对台是三块不同明度的面（2026-11-26 深碳阶）：
     舞台是房间（--stage-bg，最深）→ 走带 + 时间轴坞（--paper，一阶亮）→
     台本表（--raise，再亮一阶）。这样影片与波形条自然跳出来，而不是
     在「一块近黑到底」的板子上失去参照。 */
  .review {
    flex: 1;
    min-height: 0;
    display: flex;
    flex-direction: column;
    background: var(--canvas);
  }

  /* 时间轴与走带、字幕表共用同一条 16px 页边（Step 4.2 的最大视口原则：
     外框留白只留一次，竖向空间全部让给画面 / 波形 / 表格）。 */
  .timeline {
    padding: 2px var(--sp-4) 0;
    flex: 0 0 auto;
  }

  /* 监看舞台通栏（2026-11-24 Phase 2）：不再留左右 26px 的亮底，暗底一直铺到窗口边，
     下面再接走带与时间轴（它们仍有自己的内边距）。 */
  .stage {
    display: flex;
    flex-direction: column;
    flex: 0 0 auto;
    background: var(--stage-bg);
  }

  /* ============================================================
     紧凑模式（≤900px；200% 页面缩放后是 680×419 / 540×340）。
     三块保持原顺序、整屏纵向滚动：播放器按可用宽度等比缩，
     时间线跟其后，表格保底 200px（虚拟列表自己滚），
     不再出现「内容区 96px、视频 44×25」的塌陷。
     ============================================================ */
  @media (max-width: 900px) {
    .review {
      overflow-x: hidden;
      overflow-y: auto;
    }
    .stage {
      padding: var(--sp-3) var(--sp-4) 0;
    }
    .timeline {
      padding: 2px var(--sp-4) 0;
    }
    /* 紧凑模式里 `.player` / `.table-area` / `.transport` 的规则已经搬回它们
       各自的组件（ReviewStage / ReviewTable / ReviewTransport）：Svelte 的
       scoped 样式到不了子组件，写在这里的三条从来就没生效过。 */
  }
</style>
