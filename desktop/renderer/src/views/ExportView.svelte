<script lang="ts">
  /**
   * 交付页（Pro Monitor + Waveform Trim + Inspector，2026-12 重构）。
   *
   * - 左侧主舞台：**唯一**的画面监看区（实时按目标画幅构图 + 全模式实时叠字 +
   *   竖屏安全区参考线）+ 波形裁切台（连续缩放 / 章节色条 / 直接拖选）+ 规格与进度卡片；
   * - 右侧检查器（`--inspector-w` 348px）：只有「导出成片 | 导出字幕」2 个页签
   *   （清单 D2）。字幕样式在 burn / ASS 时由 `ExportStyleInline` 内联展开，
   *   画幅 / 编码 / 色彩 / 性能档位收进 `ExportVideoPanel` 的「高级设置」折叠区；
   * - 底部 Dock 固定：目录行 + 单行摘要 + 语义化主按钮，永不滚出首屏。
   *
   * 组件分工见 `components/export/`：`ExportMonitor` / `ExportTrimTimeline` /
   * `ExportScopePopover` / `ExportVideoPanel` / `ExportStyleInline` / `ExportSubtitlePanel`。
   */
  import { onDestroy, onMount, tick, untrack } from 'svelte';
  import Icon from '../components/Icon.svelte';
  import ExportMonitor from '../components/export/ExportMonitor.svelte';
  import ExportScopePopover from '../components/export/ExportScopePopover.svelte';
  import ExportStageStatus from '../components/export/ExportStageStatus.svelte';
  import ExportSubtitlePanel from '../components/export/ExportSubtitlePanel.svelte';
  import ExportSubtitlePreview from '../components/export/ExportSubtitlePreview.svelte';
  import ExportVideoPanel from '../components/export/ExportVideoPanel.svelte';
  import ExportTrimTimeline from '../components/export/ExportTrimTimeline.svelte';
  import {
    InfoTooltip,
    InsetGroup,
    InsetRow,
    MacButton,
    SegmentedControl,
    SelectControl,
    TabBar,
    ToggleSwitch,
    type SegmentOption,
  } from '../components/ui';
  import type {
    ExportAspect,
    ExportCodec,
    ExportColorSpace,
    ExportFitMode,
    ExportPerformance,
    SubtitleStylePayload,
  } from '../lib/api';
  import { chapters } from '../lib/chapters.svelte';
  import { chapterCount } from '../lib/chapters.svelte';
  import {
    FULL_CLIP,
    MIN_CLIP_S,
    clipLength,
    clipSpan,
    customScope,
    formatRange,
    normalizeClip,
    type ClipScope,
  } from '../lib/clipRange';
  import {
    scopeForChapterSelection,
    toggleChapterSelection,
  } from '../lib/exportSegments';
  import { pickVideoExportDir } from '../lib/mediaPath';
  import { monitorSrc, monitorVisual } from '../lib/monitorSource';
  import { switchMonitorVideo } from '../lib/proxySwitch.svelte';
  import { hasBlockingModalOpen } from '../lib/modalGuard.svelte';
  import {
    app,
    applyExportStylePreset,
    cancelExport,
    exporter,
    loadExportOptions,
    loadExportStyles,
    loadTranslations,
    refreshExportPlan,
    resetExportStyle,
    scheduleExportPlan,
    setExportAspect,
    setExportChapters,
    setExportClip,
    setExportColorSpace,
    setExportFitMode,
    setExportLang,
    setExportMode,
    setExportOutDir,
    setExportResolution,
    setExportSrt,
    setExportTrack,
    setView,
    startExport,
    toast,
    updateExportStyle,
  } from '../lib/store.svelte';
  import {
    setExportCodec,
    setExportPerformance,
  } from '../lib/exportRateControl.svelte';
  import { styleMatches } from '../lib/exportStyleRender';
  import {
    reconcileExportLangWith,
    syncExportLangTrack,
    syncExportOutDir,
  } from '../lib/exportDefaults.svelte';
  import { batchLabel, etaLabel, telemetryOf } from '../lib/exportProgress';
  import { resetExportOutputName, setExportOutputName } from '../lib/exportFilenameState.svelte';
  import { pipelineText } from '../lib/exportTelemetryText';
  import { pauseExport, resumeExport } from '../lib/exportRunControl.svelte';
import { estimateState } from '../lib/estimateState.svelte';
  import {
    exportSubtitle,
    anchorSubtitleDefaults,
    syncSubtitleDefaults,
    subtitleTrackLabel,
    runSubtitleExport,
  } from '../lib/exportSubtitle.svelte';
  import { exportSpec, exportSpecLabel } from '../lib/exportSpec';
  import { mediaSpec, sourceSpecLine } from '../lib/mediaSpec';
  import { formatDisplayPath } from '../lib/formatPath';
  import { isTypingTarget } from '../lib/typing';

  type InspectorTab = 'video' | 'subtitle';
  type VideoSubTab = 'general' | 'style' | 'encode';

  let inspectorTab = $state<InspectorTab>('video');
  let subTab = $state<VideoSubTab>('general');
  let mounted = false;

  // 互动视频播放器状态
  let videoNode = $state<HTMLVideoElement | null>(null);
  let playing = $state(false);
  let playTime = $state(0);
  let loopSelection = $state(false);

  const translationLangs = $derived(Object.keys(app.translations).sort());
  const hasTranslations = $derived(translationLangs.length > 0);
  const NO_TRANSLATION_HINT = '还没有译文轨';
  const selectedTranslation = $derived(
    exporter.track === 'source' || exporter.track === 'none'
      ? null
      : (app.translations[exporter.lang] ?? null),
  );

  const duration = $derived(app.media?.duration || 0);
  const mediaFps = $derived(app.media?.video_fps && app.media.video_fps > 1 ? app.media.video_fps : 30);
  const videoSrc = $derived(monitorSrc(app.media));
  /**
   * 纯音频 + 封面图（D3/D4）：舞台要渲染封面 `<img>` 而不是一块黑框，
   * 而且媒体尺寸要取封面图（导出规划 `plan.width/height` 也按它算）。
   */
  const visual = $derived(monitorVisual(app.media));
  const audioWithCover = $derived(
    Boolean(
      app.media &&
        !app.media.has_video &&
        app.media.monitor_visual === 'image' &&
        visual.poster,
    ),
  );
  const stageWidth = $derived(
    audioWithCover ? (app.media?.cover_width || 0) || 1280 : (app.media?.video_width || 1280),
  );
  const stageHeightPx = $derived(
    audioWithCover ? (app.media?.cover_height || 0) || 720 : (app.media?.video_height || 720),
  );

  /**
   * 源片规格（2026-12 · G1）：统一走 `lib/mediaSpec.ts`。
   *
   * 旧代码在这里自己拼 `1920×1080 横屏 · 30fps`（`Math.round`），而顶栏与底栏
   * 用的是 `29.970 fps` —— 同屏两个帧率。现在全站只有一种帧率写法。
   */
  const sourceSummary = $derived.by(() => {
    const m = app.media;
    if (!m || !m.has_video) return '';
    // E6：源文件规格给全（分辨率 · 帧率 · 编码位深 · 源码率 · HDR · 音频），
    // 与 HandBrake 的「源文件」栏同密度；方向交给 `mediaSpec` 的 orientation 位。
    const line = sourceSpecLine(m);
    const spec = mediaSpec(m);
    return spec.orientation && spec.orientation !== '横屏' ? `${line} · ${spec.orientation}` : line;
  });

  function setMode(key: string) {
    setExportMode(key as 'burn' | 'soft' | 'copy');
  }
  function setResolution(key: string) {
    setExportResolution(key as 'source' | '2160p' | '1440p' | '1080p' | '720p' | '480p');
  }
  function setAspect(key: string) {
    setExportAspect(key as ExportAspect);
  }
  function setFitMode(key: string) {
    setExportFitMode(key as ExportFitMode);
  }
  function setCodec(key: string) {
    setExportCodec(key as ExportCodec);
  }
  function setColorSpace(key: string) {
    setExportColorSpace(key as ExportColorSpace);
  }
  function setPerformance(key: string) {
    setExportPerformance(key as ExportPerformance);
  }

  const plan = $derived(exporter.plan);
  const modesList = $derived(
    exporter.options?.modes ?? [
      { key: 'burn', label: '烧录硬字幕', hint: '字幕画进画面，全平台通用' },
      { key: 'soft', label: '软字幕 MP4', hint: '独立字幕轨，播放器可开关' },
      { key: 'copy', label: '仅封装', hint: '不重编码，几秒无损输出' },
    ],
  );
  const resolutionList = $derived(
    exporter.options?.resolutions ?? [
      { key: 'source', label: '原始' },
      { key: '2160p', label: '4K' },
      { key: '1440p', label: '2K' },
      { key: '1080p', label: '1080p' },
      { key: '720p', label: '720p' },
      { key: '480p', label: '480p' },
    ],
  );
  const aspectList = $derived(
    exporter.options?.aspects ?? [
      { key: 'source', label: '原比例', hint: '保持原片画幅比例与横竖方向' },
      { key: '9:16', label: '9:16 竖屏', hint: '抖音 / 小红书 / Reels / Shorts' },
      { key: '16:9', label: '16:9 横屏', hint: 'B站 / YouTube 标准横屏' },
      { key: '3:4', label: '3:4 竖图', hint: '小红书常见 3:4 竖屏' },
      { key: '4:5', label: '4:5 竖屏', hint: 'Instagram 信息流竖屏' },
      { key: '1:1', label: '1:1 方形', hint: '社交媒体方形画幅' },
    ],
  );
  const fitModeList = $derived(
    exporter.options?.fit_modes ?? [
      { key: 'cover', label: '居中裁切', hint: '等比放大满屏无留边' },
      { key: 'blur', label: '模糊背景', hint: '完整主画面 + 高斯模糊背景' },
      { key: 'pad', label: '黑边保留', hint: '完整主画面 + 纯黑留边' },
    ],
  );
  const codecList = $derived(
    exporter.options?.codecs ?? [
      { key: 'h264', label: 'H.264', hint: '全平台最高兼容' },
      { key: 'hevc', label: 'H.265', hint: '同画质体积小约 30%，4K 推荐' },
    ],
  );
  const colorSpaceList = $derived(
    exporter.options?.color_spaces ?? [
      { key: 'auto', label: '自动（HDR 转 Rec.709）', hint: 'HDR 自动映射为标准 Rec.709' },
      { key: 'bt709', label: '转 Rec.709 (SDR)', hint: '统一输出标准 Rec.709' },
      { key: 'keep', label: '保持原色彩', hint: '不做色调映射' },
    ],
  );
  const perfList = $derived(
    exporter.options?.performances ?? [
      { key: 'quiet', label: '后台流畅', hint: '约 15% CPU，边导出边办公不卡顿' },
      { key: 'balanced', label: '平衡', hint: '约 25–30% CPU，速度与流畅度兼顾' },
      { key: 'max', label: '性能拉满', hint: '全核冲刺，最快出片' },
    ],
  );

  /**
   * 行内**短标签**（2026-12 前端优化 · P4-5 ②③④）。
   *
   * 完整说明留在 tooltip 里 —— 右栏只有 348px，长文案会把这一行挤成两行
   * （锯齿）。这里只把「同一个意思」压缩成 2–4 个字。
   *
   * 注意：这是**显示层**的压缩，不改服务端返回的 `label`（A5：选项表的 fallback
   * 保留兜底，去重是另记的后端任务）。
   */
  const SHORT_LABELS: Record<string, string> = {
    auto: '自动',
    bt709: 'Rec.709',
    keep: '保持原色彩',
    quiet: '低',
    balanced: '平衡',
    max: '高',
  };

  /** 取短标签；服务端没给这个 key 时回落到原 label。 */
  function shortLabel(key: string, fallback: string): string {
    return SHORT_LABELS[key] ?? fallback;
  }

  const activePerfHint = $derived(perfList.find((p) => p.key === exporter.performance)?.hint ?? '');
  const activeCodecHint = $derived(codecList.find((c) => c.key === exporter.codec)?.hint ?? '');
  const activeColorHint = $derived(
    colorSpaceList.find((c) => c.key === exporter.colorSpace)?.hint ?? '',
  );

  /**
   * W1-3：在「导出字幕」页签选 ASS 时，左侧监看舞台也按 ASS 样式 1:1 叠字；
   * 轨道 / 语种跟随字幕面板选中的轨道 / 语种（双语时显示双语预览），
   * 不再错误读取成片轨 `exporter.track`（旧版 subTrack/subLang 是僵尸变量）。
   */
  const subtitleTabAss = $derived(inspectorTab === 'subtitle' && exportSubtitle.format === 'ASS');
  const previewTrack = $derived(subtitleTabAss ? exportSubtitle.track : exporter.track);

  // 当前播放时刻命中的实时字幕（供互动画面叠层显示）
  const liveCaptionLines = $derived.by(() => {
    if (previewTrack === 'none') return [];
    const t = playTime;
    const cues = app.cues;
    if (!cues.length) return [];
    let hitIdx = -1;
    for (let i = 0; i < cues.length; i++) {
      if (t >= cues[i].start && t <= cues[i].end) {
        hitIdx = i;
        break;
      }
    }
    if (hitIdx < 0) return [];
    const src = (cues[hitIdx].text || '').trim().replace(/\n+/g, ' ');
    // W1-3：ASS 字幕页签下，监看舞台按字幕面板选中的轨道与语种叠字；
    // 成片页签仍读 exporter.*，两条路径互不串台。
    const previewLang = subtitleTabAss ? exportSubtitle.lang || app.trackLang : exporter.lang;
    const tr =
      previewTrack !== 'source'
        ? (app.translations[previewLang]?.texts[hitIdx] || '').trim().replace(/\n+/g, ' ')
        : '';
    if (previewTrack === 'target') return tr ? [tr] : [];
    if (previewTrack === 'both') return tr ? [src, tr] : src ? [src] : [];
    return src ? [src] : [];
  });

  function seekTo(t: number) {
    const clamped = Math.max(0, Math.min(duration || 0, t));
    playTime = clamped;
    if (videoNode) {
      videoNode.currentTime = clamped;
    }
  }

  function scrubTo(t: number) {
    const clamped = Math.max(0, Math.min(duration || 0, t));
    playTime = clamped;
    if (videoNode) {
      if (!videoNode.paused) {
        videoNode.pause();
        playing = false;
      }
      videoNode.currentTime = clamped;
    }
  }

  function togglePlay() {
    if (!videoNode) return;
    if (videoNode.paused) {
      if (loopSelection && scoped && (videoNode.currentTime < exporter.clip.start || videoNode.currentTime >= exporter.clip.end - 0.03)) {
        videoNode.currentTime = exporter.clip.start;
        playTime = exporter.clip.start;
      }
      void videoNode.play().catch(() => {});
    } else {
      videoNode.pause();
    }
  }

  function stepFrame(delta: number) {
    if (videoNode && !videoNode.paused) videoNode.pause();
    const step = 1 / Math.max(1, mediaFps);
    seekTo(playTime + delta * step);
  }

  function markIn() {
    if (exporter.running || !(duration > 0)) return;
    const currentEnd = scoped ? exporter.clip.end : duration;
    const nextStart = Math.max(0, Math.min(duration - MIN_CLIP_S, playTime));
    const nextEnd = currentEnd - nextStart >= MIN_CLIP_S ? currentEnd : duration;
    const next =
      nextStart <= 0.05 && nextEnd >= duration - 0.05
        ? FULL_CLIP
        : normalizeClip(customScope(nextStart, nextEnd), duration);
    setExportClip(next);
  }

  function markOut() {
    if (exporter.running || !(duration > 0)) return;
    const currentStart = scoped ? exporter.clip.start : 0;
    const nextEnd = Math.max(MIN_CLIP_S, Math.min(duration, playTime));
    const nextStart = nextEnd - currentStart >= MIN_CLIP_S ? currentStart : 0;
    const next =
      nextStart <= 0.05 && nextEnd >= duration - 0.05
        ? FULL_CLIP
        : normalizeClip(customScope(nextStart, nextEnd), duration);
    setExportClip(next);
  }

  function onKeydown(e: KeyboardEvent) {
    if (app.view !== 'export' || !app.media) return;
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    if (isTypingTarget()) return;
    // 弹窗 / 浮层打开时不接管走带键：这里是自己挂在 window 上的第二个监听，
    // App.svelte 的模态守卫拦不到它（Wave 3 · 坑 6）。
    if (hasBlockingModalOpen()) return;
    const k = e.key.toLowerCase();
    if (e.code === 'Space') {
      e.preventDefault();
      togglePlay();
    } else if (k === 'i') {
      e.preventDefault();
      markIn();
    } else if (k === 'o') {
      e.preventDefault();
      markOut();
    } else if (k === 'x') {
      e.preventDefault();
      if (scoped && !exporter.running) setExportClip(FULL_CLIP);
    } else if (e.key === '[') {
      e.preventDefault();
      seekTo(scoped ? exporter.clip.start : 0);
    } else if (e.key === ']') {
      e.preventDefault();
      seekTo(scoped ? exporter.clip.end : duration);
    } else if (e.key === ',') {
      e.preventDefault();
      stepFrame(-1);
    } else if (e.key === '.') {
      e.preventDefault();
      stepFrame(1);
    }
  }

  function handleTabChange(next: string) {
    inspectorTab = next as InspectorTab;
  }

  onMount(() => {
    mounted = true;
    window.addEventListener('keydown', onKeydown);
    void loadExportOptions();
    void loadExportStyles();
    void loadTranslations();
    // 默认值回填走 store 的「无历史同步」入口（见 lib/exportDefaults.svelte.ts）：
    // 这里直写 exporter.* 会让每进一次导出页就往 50 步撤销栈里塞假记录。
    syncExportOutDir();
    if (!exporter.plan) void refreshExportPlan();
    const initialTrack = syncExportLangTrack() ? app.track : exporter.track;
    anchorSubtitleDefaults(initialTrack === 'none' ? 'source' : initialTrack, exporter.lang);
    return () => {
      mounted = false;
      window.removeEventListener('keydown', onKeydown);
    };
  });

  onDestroy(() => {
    if (videoNode && !videoNode.paused) videoNode.pause();
  });

  $effect(() => {
    const langs = translationLangs;
    if (!langs.length) return;
    // 同上：语种兜底也不进历史。写回 `exporter.lang` / `exportSubtitle.lang` 放在
    // untrack 里：这两个字段也是本 effect 读的，不隔离就会「写一次再跑一轮」。
    untrack(() => {
      reconcileExportLangWith(langs);
      if (!langs.includes(exportSubtitle.lang)) exportSubtitle.lang = exporter.lang;
    });
  });

  /**
   * W1-1：成片轨/译文语种**默认值本身变化**时才同步一次面板状态。
   * `syncSubtitleDefaults` 内部用纯函数 `reconcileSubtitleDefaults` 记录
   * 「上一次见到的默认值」，用户手动点原文/译文时 defaultTrack 没变 → 不回弹
   * （旧 $effect 同时读 prop 与本地 $state 的 Bug 根因）。
   */
  $effect(() => {
    if (exporter.track !== 'none') {
      syncSubtitleDefaults({ track: exporter.track, lang: exporter.lang });
    }
  });

  $effect(() => {
    void app.media?.id;
    void exporter.mode;
    void exporter.track;
    void exporter.resolution;
    void exporter.preset;
    void exporter.rateControl;
    void exporter.quality;
    void exporter.bitrateKbps;
    void exporter.aspect;
    void exporter.fitMode;
    void exporter.codec;
    void exporter.colorSpace;
    void exporter.performance;
    void exporter.engine;
    void exporter.clip.start;
    void exporter.clip.end;
    // 分章开关会改变 plan.output_count / plan.segments：不放进依赖里，切「分章」
    // 之后 plan 永远停在上一次的 output_count=1，主按钮就一直写「合并导出」。
    void exporter.splitByChapter;
    if (mounted && app.connected) scheduleExportPlan();
  });

  $effect(() => {
    void app.media?.id;
    void exporter.mode;
    void exporter.track;
    void exporter.lang;
    void exporter.aspect;
    void exporter.fitMode;
    void exporter.colorSpace;
    void exporter.plan?.width;
    void exporter.plan?.height;
    void exporter.stylesLoaded;
    void exportSubtitle.format;
  });

  const burnMode = $derived(exporter.mode === 'burn');
  const showStyleEditor = $derived((burnMode && exporter.track !== 'none') || subtitleTabAss);

  $effect(() => {
    if ((!burnMode || exporter.track === 'none') && subTab === 'style') subTab = 'general';
  });

  const subTabOptions = $derived<SegmentOption[]>([
    { value: 'general', label: '常规' },
    {
      value: 'style',
      label: '样式',
      disabled: !burnMode || exporter.track === 'none',
      title: !burnMode
        ? '仅烧录硬字幕支持自定义样式'
        : exporter.track === 'none'
          ? '无字幕导出无需配置字幕样式'
          : '硬字幕字体、字号与配色',
    },
    {
      value: 'encode',
      label: '编码',
      badge: app.media?.is_hdr ? 'HDR' : undefined,
      badgeTone: 'accent',
    },
  ]);
  /**
   * 导出规格的**单一对象**（2026-12 · G1）。
   *
   * 旧代码在这里有 `outLabel` / `dockSummary` / 监视器 `specText` / 规格卡四份拼法，
   * 于是「640×360」在同屏出现四次。现在全部渲染 `planSpec` 这一个对象。
   */
  const planSpec = $derived(exportSpec(plan, exporter.codec, estimateState.bytes));
  /**
   * 「预计体积与耗时」：画质优先下体积没有公式值，只有试算值 —— 没试算就照实说
   * 「体积待试算」，不要把耗时单独摆在「体积」栏里冒充预估。
   */
  const estimated = $derived.by(() => {
    const size = planSpec.estimatedBytes;
    const time = planSpec.estimatedSeconds;
    if (exporter.mode !== 'copy' && exporter.rateControl === 'quality' && !size) {
      return time ? `体积待试算 · ${time}` : '体积待试算';
    }
    return [size, time].filter(Boolean).join(' · ') || '—';
  });
  const outLabel = $derived(exportSpecLabel(plan, exporter.codec, exporter.mode));
  /** 当前选中的章节 ID（与 `exporter.clip.segments` 同源，波形色条与弹层都读它）。 */
  const selectedChapterIds = $derived(
    (exporter.clip.segments ?? []).map((seg) => seg.chapterId || '').filter(Boolean),
  );

  /** 点章节色条 = 勾选 / 取消（与弹层里的复选框走同一个纯函数，绝不各写一套）。 */
  function toggleChapter(chapterId: string) {
    const nextIds = toggleChapterSelection(selectedChapterIds, chapterId);
    setExportClip(scopeForChapterSelection(chapters.marks, nextIds));
  }

  // 进度卡的两段读数：文案格式化在 lib/exportProgress.ts（纯函数，有单测）。
  const etaText = $derived(etaLabel(exporter.run.etaS));
  /** HandBrake 级遥测（fps / 均帧 / 倍速 / 已写体积 / 阶段 / 目标文件名）。 */
  const telemetry = $derived(telemetryOf(exporter));
  /**
   * 输出文件名预览（E5）：后端 `plan.planned_filename` 是唯一真相，
   * 用户手填 `exporter.outputName` 时先乐观显示它（plan 回来再对齐）。
   */
  const plannedFilename = $derived(plan?.planned_filename ?? '');
  const filenamePreview = $derived(exporter.outputName || plannedFilename || '按默认规则生成');
  /** 目录弱化显示：home → ~、超长中间省略（完整路径留在 title）。 */
  const outDirDisplay = $derived(formatDisplayPath(exporter.outDir || ''));
  const fullOutputTitle = $derived(
    exporter.outDir ? `${exporter.outDir.replace(/\/+$/, '')}/${filenamePreview}` : filenamePreview,
  );
  let editingName = $state(false);
  let nameDraft = $state('');
  let nameInput = $state<HTMLInputElement | null>(null);

  function beginEditName() {
    nameDraft = exporter.outputName || plannedFilename.replace(/\.[^.]+$/, '');
    editingName = true;
    void tick().then(() => nameInput?.select());
  }
  function commitName() {
    setExportOutputName(nameDraft);
    editingName = false;
  }
  const batchText = $derived(
    batchLabel(exporter.run.batchIndex, exporter.run.batchTotal, exporter.run.batchLabel),
  );
  const segmentCount = $derived(exporter.clip.segments?.length ?? 0);
  /**
   * 产物数只认后端，但**只认「这次真的是多段」的那份 plan**。
   *
   * 切「合并 / 分章」的瞬间 plan 还是上一次的（`output_count=1`、`segments=[]`），
   * 直接读它会把主按钮从「按章导出 N 个文件」压回「合并导出 N 个章节」——
   * 2026-12-10 的 `verify_export_scope_chip.mjs` 抓到的就是这个。所以：plan 明确
   * 报了多段时以 `output_count` 为准，否则先按段数乐观显示。
   */
  const planSplitCount = $derived(
    (plan?.segments?.length ?? 0) >= 2 ? plan?.output_count ?? 0 : 0,
  );
  const plannedOutputs = $derived(planSplitCount > 0 ? planSplitCount : segmentCount);
  const splitMode = $derived(
    segmentCount >= 2 && exporter.splitByChapter && plannedOutputs > 1,
  );
  const mergeMode = $derived(segmentCount >= 2 && !splitMode);
  /** 兜底：用户开了分章，但后端判定只能出 1 个成片（理论上修完不会再出现）。
   *  读后端的 `split_downgraded`，**不拿 `output_count === 1` 去猜**——切开关的
   *  瞬间 plan 还是上一次的，猜出来会闪一条假警告。 */
  const splitDowngraded = $derived(segmentCount >= 2 && Boolean(plan?.split_downgraded));
  const primaryLabel = $derived.by(() => {
    if (exporter.running) return '导出中…';
    if (exporter.result) return '重新导出';
    if (splitMode) return `按章导出 ${plannedOutputs} 个文件`;
    if (mergeMode) return `合并导出 ${segmentCount} 个章节`;
    if (scoped) return '导出本段成片';
    return '开始导出';
  });
  const dockSummary = $derived.by(() => {
    if (inspectorTab === 'subtitle') {
      // W1-2：摘要读字幕面板的单一真源（不再读僵尸 exporter.track）。
      const cnt = scoped ? `${scopeSpan.count} 条` : `${app.cues.length} 条`;
      return `${exportSubtitle.format} · ${subtitleTrackLabel()} · ${cnt}`;
    }
    if (mergeMode) return `${segmentCount} 个章节 · 合并为 1 个成片 · ${planSpec.estimated || '—'}`;
    if (splitMode) return `按章拆分 ${plannedOutputs} 个文件 · ${planSpec.estimated || '—'}`;
    if (!app.media) return '字幕文件可随时导出 · 成片需先导入媒体';
    // P4-4：摘要**只留核心预估**。原来这里是
    // `烧录硬字幕 · 原文 · 640×360 · 平台推荐 · ≈ 740 KB · 7s` ——
    // 分辨率 / 平台推荐 / 体积耗时三样都已经在别处说了（左下规格卡），
    // 这里是第四份。压缩成 `预计 740 KB · 约 7 秒`。
    return planSpec.estimated ? `预计 ${planSpec.estimated}` : '正在估算输出…';
  });

  const stylePresets = $derived(exporter.styles?.presets ?? []);
  const styleFonts = $derived(exporter.styles?.fonts ?? []);
  const styleWeights = $derived(
    exporter.styles?.weights ?? [
      { key: 'regular', label: '常规' },
      { key: 'medium', label: '中等' },
      { key: 'bold', label: '粗体' },
    ],
  );
  const styleRanges = $derived(
    exporter.styles?.ranges ?? {
      size: [0.7, 1.6] as [number, number],
      outline: [0, 2.4] as [number, number],
      margin: [1, 14] as [number, number],
      secondary_scale: [0.55, 1.1] as [number, number],
      glow_radius: [0, 2.4] as [number, number],
    },
  );
  const secScaleRange = $derived(styleRanges.secondary_scale ?? ([0.55, 1.1] as [number, number]));

  const scoped = $derived(exporter.clip.end > 0);
  const scopeSpan = $derived(clipSpan(app.cues, exporter.clip));
  const scopeLength = $derived(clipLength(exporter.clip, app.media?.duration || 0));

  const matchedPreset = $derived(
    stylePresets.find((preset) => styleMatches(exporter.style, preset.style))?.key ?? '',
  );

  function setWeight(key: string) {
    updateExportStyle({ weight: key as SubtitleStylePayload['weight'] });
  }
  function setPosition(key: 'bottom' | 'top') {
    updateExportStyle({ position: key });
  }

  async function chooseOutDir() {
    try {
      const picked = await window.kikusub.pickDirectory({
        title: '选择成片导出文件夹',
        defaultPath: exporter.outDir || pickVideoExportDir(app.config),
      });
      if (!picked) return;
      setExportOutDir(picked);
      await refreshExportPlan();
    } catch (err) {
      toast((err as Error).message, 'error');
    }
  }

  /** 任务条只留一个定位入口：单文件选中它，多文件打开目录。 */
  function locateResult() {
    const result = exporter.result;
    if (!result) return;
    if ((result.outputs?.length ?? 0) > 1) {
      if (exporter.outDir) void window.kikusub.openPath(exporter.outDir);
    } else {
      window.kikusub.revealInFinder(result.path);
    }
  }

  const inspectorTabOptions: SegmentOption[] = [
    { id: 'exp-tab-video', value: 'video', label: '导出成片' },
    { id: 'exp-tab-subtitle', value: 'subtitle', label: '导出字幕' },
  ];

  const modeOptions = $derived<SegmentOption[]>(
    modesList.map((m) => ({
      value: m.key,
      label: m.key === 'burn' ? '烧录硬字幕' : m.key === 'soft' ? '软字幕' : '仅封装',
      title: m.hint,
      disabled: exporter.running,
    })),
  );

  const videoTrackOptions = $derived<SegmentOption[]>([
    { value: 'source', label: '原文' },
    { value: 'target', label: '译文', disabled: !hasTranslations },
    { value: 'both', label: '双语', disabled: !hasTranslations },
  ]);

  const subTrackOptions = $derived<SegmentOption[]>([
    { value: 'source', label: '原文' },
    { value: 'target', label: '译文', disabled: !hasTranslations },
    { value: 'both', label: '双语', disabled: !hasTranslations },
  ]);

  const subFormatOptions: SegmentOption[] = [
    { value: 'SRT', label: 'SRT' },
    { value: 'ASS', label: 'ASS' },
    { value: 'VTT', label: 'VTT' },
    { value: 'TXT', label: 'TXT' },
  ];

  const fitModeOptions = $derived<SegmentOption[]>(
    fitModeList.map((f) => ({
      value: f.key,
      label: f.label,
      title: f.hint,
      disabled: exporter.running || exporter.mode === 'copy',
    })),
  );

  const codecOptions = $derived<SegmentOption[]>(
    codecList.map((c) => ({
      value: c.key,
      label: c.key === 'hevc' ? 'H.265' : 'H.264',
      title: c.hint,
      disabled: exporter.running || exporter.mode === 'copy',
    })),
  );

  const perfOptions = $derived<SegmentOption[]>(
    perfList.map((p) => ({
      value: p.key,
      label: p.label,
      title: p.hint,
      disabled: exporter.running || exporter.mode === 'copy',
    })),
  );

  const weightOptions = $derived<SegmentOption[]>(
    styleWeights.map((w) => ({
      value: w.key,
      label: w.label,
      disabled: exporter.running,
    })),
  );

  const positionOptions = $derived<SegmentOption[]>([
    { value: 'bottom', label: '底部', disabled: exporter.running },
    { value: 'top', label: '顶部', disabled: exporter.running },
  ]);

  /**
   * 任务条的提示条目：`plan.warnings` + MKV 容器 + 分章降级 + 规划失败。
   * 全部塞进一颗「⚠ N 条提示」按钮，警告条数变化不再改变舞台高度。
   */
  const stageWarnings = $derived.by(() => {
    if (exporter.planError) return [exporter.planError];
    if (!plan) return [];
    const list = [...plan.warnings];
    if (plan.container === 'mkv') list.unshift('MKV 容器输出');
    if (splitDowngraded) {
      list.unshift(
        `所选的 ${segmentCount} 个章节首尾相接，按章拆分不适用，将合并为 1 个成片`,
      );
    }
    return list;
  });

  const rangeHintText = $derived(
    scoped
      ? `只导出 ${formatRange(exporter.clip)}，字幕与章节自动平移到 0 起。可按 I / O 或拖波形把手微调。`
      : '全片导出 · 播放视频时按 I 设入点、O 设出点，或直接拖动下方波形把手裁切导出范围。',
  );
  const modeInfoText = $derived(modesList.map((m) => `${m.label}：${m.hint}`).join('；'));
  const showFitRow = $derived(Boolean(plan?.aspect_changed || exporter.aspect !== 'source'));
</script>

<div class="export-view">
  <!--
    左侧主舞台：画面监看（全模式实时叠字）+ 波形裁切台。

    2026-12 重构后卡片头只有三样东西，**不许再加**（加一样就会挤成 `导… / 命…`）：
      - 左端：范围胶囊 `<ExportScopePopover>`（全片 / 单章 / 多章合并 / 多章分章 / 自定义）；
      - 右端：「字幕显隐」+「竖屏安全区」（仅竖屏）+「回到核对台」；
      - 顶栏**不再有手输起止时间框**（F4 的根因），时间码只在下方裁切台以只读胶囊出现。
  -->
  <section class="export-stage" class:subtitle-stage-wrap={inspectorTab === 'subtitle'}>
    {#if inspectorTab === 'subtitle'}
      <!--
        Stage 4C：切到「导出字幕」时左舞台同步切换——视频监看 / 编码规格 /
        入出点波形只属于成片导出，这里换成字幕预览（摘要 + 样式效果 + 行列表）。
      -->
      <ExportSubtitlePreview {scoped} clip={exporter.clip} scopeCount={scopeSpan.count} />
    {:else}
    <!--
      P4-9：舞台合并成一个滚动上下文 —— 监视器 + 规格卡在 `.stage-scroll` 里滚，
      裁切台固定在舞台底部（`flex: 0 0 auto`）。原来舞台与裁切台各滚一次，
      窗口一矮就两条滚动条。
    -->
    <div class="stage-scroll">
      <ExportMonitor
      {videoSrc}
      hasMedia={Boolean(app.media)}
      poster={audioWithCover ? visual.poster : ''}
      posterFit={app.media?.monitor_fit ?? 'cover'}
      hasVideo={Boolean(app.media?.has_video)}
      onpickcover={() => void switchMonitorVideo('image')}
      mediaWidth={stageWidth}
      mediaHeight={stageHeightPx}
      planWidth={plan?.width || 0}
      planHeight={plan?.height || 0}
      aspect={exporter.aspect}
      fitMode={exporter.fitMode}
      aspectChanged={Boolean(plan?.aspect_changed)}
      showBurnStyle={showStyleEditor}
      style={exporter.style}
      {liveCaptionLines}
      {playing}
      currentTime={playTime}
      {duration}
      fps={mediaFps}
      clipStart={exporter.clip.start}
      clipEnd={exporter.clip.end}
      {loopSelection}
      disabled={exporter.running}
      onvideo={(node) => (videoNode = node)}
      ontoggleplay={togglePlay}
      onstepframe={stepFrame}
      onmarkin={markIn}
      onmarkout={markOut}
      onjumpin={() => seekTo(scoped ? exporter.clip.start : 0)}
      onjumpout={() => seekTo(scoped ? exporter.clip.end : duration)}
      onloopchange={(on) => (loopSelection = on)}
      onimport={() => setView('import')}
      ontimeupdate={(t) => (playTime = t)}
      onplaystate={(p) => (playing = p)}
      active={app.view === 'export'}
    >
      {#snippet headExtra()}
        <ExportScopePopover />
      {/snippet}
      {#snippet headRight()}
        <!--
          这是**页面导航**，不是预览工具：它长在深色舞台卡片头上，所以不能再用
          `MacButton variant="ghost"` —— 那套皮肤取的是浅色主题的 `--ink-2`（深灰），
          画在近黑底上对比度约 1.6:1，实际看不见（2026-12-10 截图里那行几乎消失）。
        -->
        <button type="button" class="stage-nav" onclick={() => setView('review')}>
          <Icon name="listcheck" size={12} />回到核对台
        </button>
      {/snippet}
    </ExportMonitor>

    <div class="stage-foot">
      <!--
        舞台任务条（2026-12-10 · 舞台定高）：**永远 64px、永远在**。
        旧版这里是「规格卡 + 警告行 + 进度卡 + 完成卡」四块可增可减的内容，
        任何一块出现都会把上面的视频区挤压一次，于是切模式时黑框上下横跳。
        现在四态同高，完成清单走弹层，警告合并成一颗按钮。
      -->
      <ExportStageStatus
        {plan}
        specLabel={plan ? outLabel : exporter.planError ? '规划失败' : '正在估算输出…'}
        estimateLabel={plan ? estimated : '—'}
        running={exporter.running}
        progress={exporter.progress}
        stageText={exporter.stage}
        {etaText}
        etaS={exporter.run.etaS}
        {telemetry}
        {batchText}
        pipelineInfo={pipelineText(exporter.result?.pipeline)}
        onPause={() => void pauseExport()}
        onResume={() => void resumeExport()}
        done={exporter.result}
        error={exporter.error}
        outDir={exporter.outDir}
        warnings={stageWarnings}
        onCancel={cancelExport}
        onLocate={locateResult}
      />
    </div>
    </div>

    <!--
      P4-9 + A4 硬约束：裁切台**固定在舞台底部**（`flex: 0 0 auto` + 不缩），
      监视器吃掉剩余高度。规格卡同理有 `flex-shrink: 0` 保底 ——
      在最小窗 1080×680 下绝不被视频区压扁或挤出视口。
    -->
    {#if app.media}
      <ExportTrimTimeline
        mediaId={app.media.id}
        {duration}
        cues={app.cues}
        chapters={chapters.marks}
        {playTime}
        clip={exporter.clip}
        selectedChapterIds={selectedChapterIds}
        disabled={exporter.running}
        onseek={seekTo}
        onscrub={scrubTo}
        oncommitclip={(scope: ClipScope) => setExportClip(scope)}
        ontogglechapter={toggleChapter}
      />
    {/if}
    {/if}
  </section>

  <!-- 右侧固定宽度 macOS Inspector -->
  <aside class="export-inspector">
    <div class="inspector-head">
      <SegmentedControl
        block
        value={inspectorTab}
        options={inspectorTabOptions}
        ariaLabel="导出配置分类"
        onchange={handleTabChange}
      />
    </div>

    {#if inspectorTab === 'video'}
      <div class="inspector-subtabs">
        <TabBar
          value={subTab}
          options={subTabOptions}
          itemClass="exp-subtab"
          ariaLabel="成片设置分类"
          onchange={(v) => (subTab = v as VideoSubTab)}
        />
      </div>
    {/if}

    <div class="inspector-body">
      {#if !hasTranslations && (inspectorTab === 'subtitle' || (exporter.track !== 'none' && app.cues.length > 0))}
        <p class="track-note" role="status">
          <Icon name="info" size={13} />
          <span>{NO_TRANSLATION_HINT}</span>
          <MacButton variant="link" size="sm" onclick={() => setView('translate')}>
            去双语翻译
          </MacButton>
        </p>
      {/if}

      {#if inspectorTab === 'video'}
        <ExportVideoPanel
          {subTab}
          {scoped}
          {scopeLength}
          {hasTranslations}
          {translationLangs}
          {plan}
        />
      {:else}
        <ExportSubtitlePanel
          {scoped}
          clip={exporter.clip}
          {hasTranslations}
          {translationLangs}
          splitByChapter={exporter.splitByChapter}
        />
      {/if}
    </div>

    <!--
      D2：输出目录固定在底部 Dock，永不滚出首屏；摘要与主按钮同一块。
      主按钮文案按「全片 / 单段 / 合并多章 / 按章拆分」四种语义给出，不再永远写「开始导出」。
    -->
    <div class="inspector-foot">
      <!-- 两行元信息（Stage 4C）：① 弱化的输出目录（~ 缩写 + 中间省略，hover 全路径）② 完整文件名。 -->
      <div class="dock-dir">
        <Icon name="folder" size={11} />
        <span class="out-path" title={exporter.outDir || '未设置输出目录'}>{outDirDisplay}</span>
        <MacButton variant="ghost" size="sm" onclick={chooseOutDir} disabled={exporter.running}>
          更改
        </MacButton>
        <MacButton
          variant="ghost"
          size="sm"
          onclick={() => exporter.outDir && window.kikusub.openPath(exporter.outDir)}
        >
          打开
        </MacButton>
      </div>
      <!--
        另存为（E5）：导出前所见即所得。只读预览 + 点一下就地编辑；
        留空 = 回到默认模板，非法字符由 `setExportOutputName` 净化。
        文件名独占一行（不再被「文件名」标签挤窄），完整显示 + hover 全路径。
      -->
      <div class="dock-name">
        <input
          class="name-preview mono"
          class:custom={Boolean(exporter.outputName)}
          class:editing={editingName}
          value={editingName ? nameDraft : filenamePreview}
          readonly={!editingName || exporter.running}
          aria-label="输出文件名"
          placeholder="留空使用默认模板"
          title={editingName ? '回车确认，Esc 取消' : `${fullOutputTitle}（点击改名，留空用默认模板）`}
          bind:this={nameInput}
          onclick={() => {
            if (!editingName && !exporter.running) beginEditName();
          }}
          oninput={(e) => {
            if (editingName) nameDraft = e.currentTarget.value;
          }}
          onkeydown={(e) => {
            if (e.key === 'Enter') commitName();
            if (e.key === 'Escape') editingName = false;
          }}
          onblur={() => {
            if (editingName) commitName();
          }}
        />
        {#if !editingName && !exporter.running}
          <span class="name-edit-hint" aria-hidden="true">
            <Icon name="pencil" size={11} />
          </span>
        {/if}
        {#if exporter.outputName}
          <MacButton variant="ghost" size="sm" onclick={resetExportOutputName} title="恢复默认文件名">
            恢复
          </MacButton>
        {/if}
      </div>
      {#if inspectorTab === 'subtitle'}
        <!-- 字幕页签的摘要（格式 · 轨道 · 条数）；成片页签的规格/预计只在左舞台任务条出现一次。 -->
        <div class="foot-summary">{dockSummary}</div>
      {/if}
      <div class="actions">
        {#if inspectorTab === 'subtitle'}
          <MacButton
            variant="primary"
            size="lg"
            class="go-btn"
            onclick={() => void runSubtitleExport(exporter.clip, scoped, hasTranslations, exporter.splitByChapter)}
            disabled={!app.cues.length || exportSubtitle.busy || (scoped && !scopeSpan.count)}
          >
            <Icon name="export" size={13} />
            {exportSubtitle.busy ? '导出中…' : scoped ? '导出本段字幕' : '导出字幕'}
          </MacButton>
        {:else}
          <MacButton
            variant="primary"
            size="lg"
            class="go-btn"
            onclick={startExport}
            title={exporter.result ? '会再生成一份带 (2) 的新文件，不覆盖上一份' : undefined}
            disabled={!app.media || exporter.running || (exporter.track !== 'none' && (!app.cues.length || (scoped && !scopeSpan.count) || (exporter.track !== 'source' && !selectedTranslation)))}
          >
            <Icon name="export" size={13} />
            {primaryLabel}
          </MacButton>
        {/if}
      </div>
    </div>
  </aside>
</div>

<style>
  .export-view {
    flex: 1;
    min-height: 0;
    display: flex;
    overflow: hidden;
    background: var(--canvas);
  }

  /* 左侧主舞台 */
  .export-stage {
    flex: 1 1 58%;
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
    padding: var(--sp-3) var(--sp-5) var(--sp-4);
    /*
      P4-9：左舞台原来有**两层独立滚动区**（`.export-stage` 自己滚 +
      `ExportTrimTimeline` 内部也滚），窗口一矮就同时出现两条滚动条。
      现在合并成一个滚动上下文：舞台整体滚，裁切台固定在舞台底部、
      监视器吃掉剩余高度。
    */
    overflow: hidden;
  }
  /**
   * 舞台里可滚的那一段（监视器 + 任务条）。
   *
   * 2026-12-10 舞台定高：`overflow-y: auto` → `hidden`，舞台不再整段滚
   * （右栏才是滚动区）。四兄弟节点的定高见契约 §3.8.2.3：
   *   monitor-top 28 / transport-bar 26 / stage-status 64（组件自带）。
   * 弹性只留给视频区，所以它的高度只由窗口高度决定，与导出模式、进度、
   * 完成状态、警告条数**无关**。
   */
  .stage-scroll {
    flex: 1 1 auto;
    min-height: 0;
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
    overflow: hidden;
  }
  /* 窄窗堆叠（<960px）时舞台不再定高，必须还原滚动，否则视频会被压成 0。
     最小窗 1080 不触发这个断点，但别把它删掉。 */
  @media (max-width: 960px) {
    .stage-scroll {
      overflow: visible;
    }
    .stage-scroll :global(.stage-monitor) {
      flex: none;
    }
  }

  .stage-foot {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    /* 任务条自带 flex: 0 0 64px，这里只保证不被压扁 */
    flex: 0 0 auto;
    flex-shrink: 0;
  }
  /**
   * 舞台卡片头里的**页面导航**按钮（回到核对台）。
   *
   * 不用 `MacButton`：那套皮肤读 `--ink-2`（浅色主题的深灰），画在近黑底上
   * 对比度约 1.6:1，等于没字。这里与 `.guide-btn` 同皮肤（`--hud-*`），
   * 高度对齐 22px，和左边的「字幕 / 安全区」在同一基线上。
   */
  .stage-nav {
    appearance: none;
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    height: 22px;
    padding: 0 var(--sp-2);
    border: 1px solid var(--hud-border);
    border-radius: var(--rad-control);
    background: var(--stage-tint-1);
    color: var(--hud-ink-2);
    font: inherit;
    font-size: 11px;
    cursor: default;
    white-space: nowrap;
  }
  .stage-nav:hover {
    color: var(--hud-ink);
    background: var(--stage-tint-2);
    border-color: var(--hud-border);
  }
  /* 右侧 Inspector 检查器 */
  .export-inspector {
    /* P3-5：统一到全站 `--inspector-w`（348px）。原来这里是 368px，
       与核对台的 348px 对不齐 —— 同一窗口左右两栏宽度差 20px。
       **这会少 20px**，所以必须配合 P4-5 的文案缩短一起做，并在
       1080×680 最小窗验「每行 scrollWidth <= clientWidth」。 */
    width: var(--inspector-w);
    flex: 0 0 var(--inspector-w);
    background: var(--bg-inspector);
    border-left: 1px solid var(--line);
    display: flex;
    flex-direction: column;
    min-height: 0;
  }
  .inspector-head {
    padding: var(--sp-3) var(--sp-3) var(--sp-2);
    border-bottom: 1px solid var(--line);
    background: var(--bg-inspector);
    flex: 0 0 auto;
    position: relative;
    z-index: 1;
  }
  .inspector-subtabs {
    flex: 0 0 auto;
    height: 30px;
    padding: 0 var(--sp-3);
    border-bottom: 1px solid var(--line);
    background: var(--bg-inspector);
    display: flex;
    align-items: stretch;
  }
  .inspector-subtabs :global(.ui-tabbar) {
    width: 100%;
    border-bottom: 0;
  }
  .inspector-body {
    flex: 1 1 auto;
    min-height: 0;
    overflow-y: auto;
    padding: var(--sp-3);
    display: flex;
    flex-direction: column;
    /* 16px：分组标题是 11.5px 灰字，12px 的组间距会让它像「浮在两块卡片的缝里」。 */
    gap: var(--sp-4);
  }
  .inspector-foot {
    flex: 0 0 auto;
    padding: var(--sp-3);
    border-top: 1px solid var(--line);
    background: var(--bg-inspector);
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
  /* D2：目录行固定在底部 Dock，路径截断但不折行，两个按钮不参与压缩。 */
  .dock-dir {
    display: flex;
    align-items: center;
    gap: 5px;
    min-width: 0;
    color: var(--ink-3);
  }
  .dock-dir .out-path {
    flex: 1 1 auto;
    text-align: left;
    max-width: 100%;
  }
  .dock-dir :global(button) {
    flex: 0 0 auto;
  }
  /* 文件名行：预览单行省略，点一下变输入框（不占额外高度）。 */
  .dock-name {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    min-width: 0;
  }
  .name-preview {
    flex: 1 1 auto;
    min-width: 0;
    width: 100%;
    height: 24px;
    padding: 0 var(--sp-1);
    margin-left: calc(var(--sp-1) * -1);
    border: 0.5px solid transparent;
    border-radius: var(--rad-control);
    background: transparent;
    color: var(--ink);
    font: inherit;
    font-size: 11.5px;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    cursor: text;
  }
  .name-preview:hover:not(.editing) {
    background: var(--fill);
  }
  .name-preview:read-only {
    cursor: text;
  }
  .name-preview.editing {
    border-color: var(--accent-ui);
    background: var(--input-bg);
    box-shadow: 0 0 0 2px var(--accent-soft), var(--input-shadow);
    color: var(--ink);
    outline: none;
  }
  .name-preview.custom {
    color: var(--ink);
    font-weight: 550;
  }
  .name-edit-hint {
    flex: 0 0 auto;
    display: inline-flex;
    align-items: center;
    color: var(--ink-3);
    opacity: 0.7;
    pointer-events: none;
  }
  .dock-name:hover .name-edit-hint {
    opacity: 1;
    color: var(--ink-2);
  }
  .foot-summary {
    font-size: 11px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .actions {
    display: flex;
  }
  .actions :global(.go-btn) {
    width: 100%;
  }

  .track-note {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    margin: 0;
    padding: var(--sp-2) var(--sp-3);
    border-radius: var(--rad-control);
    background: var(--surface);
    border: 0.5px solid var(--line);
    box-shadow: var(--shadow-card);
    color: var(--ink-2);
    font-size: 11.5px;
    line-height: 16px;
  }
  .track-note :global(svg) {
    flex: 0 0 auto;
    color: var(--warn);
  }
  .track-note span {
    flex: 1;
    min-width: 0;
  }

  .clip-copy-hint {
    display: flex;
    align-items: flex-start;
    gap: 6px;
    padding: var(--sp-2) var(--sp-4);
    border-top: 0.5px solid var(--line-2);
    background: var(--warn-soft);
    color: var(--ink-2);
    font-size: 11.5px;
    line-height: 16px;
  }
  .clip-copy-hint :global(svg) {
    flex: 0 0 auto;
    color: var(--warn);
  }

  .dim {
    opacity: 0.55;
  }

  /* 目录行弱化：11px、--ink-3、左对齐；home 缩写与中间省略在 `formatDisplayPath` 里算。 */
  .out-path {
    flex: 1 1 90px;
    min-width: 0;
    font-weight: 400;
    font-size: 11px;
    color: var(--ink-3);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    text-align: left;
  }
  .mono {
    font-family: var(--font-mono);
  }

  .style-disabled-note {
    display: flex;
    flex-direction: column;
    align-items: flex-start;
    gap: var(--sp-2);
    padding: var(--sp-3) var(--sp-4);
    font-size: 12px;
    color: var(--ink-2);
    line-height: 17px;
  }

  .preset-grid {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 6px;
    padding: var(--sp-3);
  }
  .style-preset {
    appearance: none;
    border: 0.5px solid var(--line-2);
    border-radius: var(--rad-control);
    background: var(--canvas);
    padding: 6px var(--sp-2);
    text-align: center;
    color: var(--ink);
    font-size: 12px;
    font-weight: 500;
    cursor: default;
    transition: background var(--dur-fast) var(--ease);
  }
  .style-preset:hover:not(:disabled) {
    background: var(--raise-hover);
  }
  .style-preset.on {
    background: var(--accent-soft);
    color: var(--accent-text);
    box-shadow: inset 0 0 0 1px var(--accent-line);
    font-weight: 600;
  }

  .slider {
    width: 110px;
    accent-color: var(--accent);
  }
  .num {
    font-size: 11px;
    color: var(--ink-2);
    min-width: 36px;
    text-align: right;
    font-variant-numeric: tabular-nums;
  }
  .color {
    width: 28px;
    height: 22px;
    padding: 1px;
    border: 1px solid var(--well-line);
    border-radius: var(--rad-xs);
    background: var(--input-bg);
  }
  .inspector-body :global(.path-link) {
    max-width: 180px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    color: var(--accent-text);
  }

  @media (max-width: 960px) {
    .export-view {
      flex-direction: column;
      overflow-y: auto;
    }
    .export-stage {
      flex: none;
      overflow: visible;
    }
    .export-inspector {
      width: auto;
      flex: none;
      border-left: 0;
      border-top: 1px solid var(--line);
    }
  }
</style>
