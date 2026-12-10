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
  import { onDestroy, onMount } from 'svelte';
  import Icon from '../components/Icon.svelte';
  import ExportMonitor from '../components/export/ExportMonitor.svelte';
  import ExportScopePopover from '../components/export/ExportScopePopover.svelte';
  import ExportSubtitlePanel from '../components/export/ExportSubtitlePanel.svelte';
  import ExportVideoPanel from '../components/export/ExportVideoPanel.svelte';
  import ExportTrimTimeline from '../components/export/ExportTrimTimeline.svelte';
  import {
    InfoTooltip,
    InsetGroup,
    InsetRow,
    MacButton,
    SegmentedControl,
    SelectControl,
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
  import { monitorSrc } from '../lib/monitorSource';
  import {
    app,
    applyExportStylePreset,
    cancelExport,
    exportCues,
    exporter,
    loadExportOptions,
    loadExportStyles,
    loadTranslations,
    refreshExportPlan,
    resetExportPanel,
    resetExportStyle,
    scheduleExportPlan,
    setExportAspect,
    setExportChapters,
    setExportClip,
    setExportCodec,
    setExportColorSpace,
    setExportFitMode,
    setExportLang,
    setExportMode,
    setExportOutDir,
    setExportPerformance,
    setExportResolution,
    setExportSrt,
    setExportTrack,
    setView,
    startExport,
    toast,
    updateExportStyle,
  } from '../lib/store.svelte';
  import { formatBytes, formatDuration, tcShort } from '../lib/time';
  import { batchLabel, etaLabel } from '../lib/exportProgress';
import { estimateState } from '../lib/estimateState.svelte';
  import { exportSpec, exportSpecLabel } from '../lib/exportSpec';
  import { mediaSpec } from '../lib/mediaSpec';
  import { isTypingTarget } from '../lib/typing';

  type InspectorTab = 'video' | 'subtitle';

  let inspectorTab = $state<InspectorTab>('video');
  let safeGuide = $state(false);
  let subFormat = $state<'SRT' | 'ASS' | 'VTT' | 'TXT'>('SRT');
  let subTrack = $state<'source' | 'target' | 'both'>('source');
  let subLang = $state('zh-Hans');
  let lastSubtitle = $state('');
  let subBusy = $state(false);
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
    exporter.track === 'source' ? null : (app.translations[exporter.lang] ?? null),
  );

  const duration = $derived(app.media?.duration || 0);
  const mediaFps = $derived(app.media?.video_fps && app.media.video_fps > 1 ? app.media.video_fps : 30);
  const videoSrc = $derived(monitorSrc(app.media));

  /**
   * 源片规格（2026-12 · G1）：统一走 `lib/mediaSpec.ts`。
   *
   * 旧代码在这里自己拼 `1920×1080 横屏 · 30fps`（`Math.round`），而顶栏与底栏
   * 用的是 `29.970 fps` —— 同屏两个帧率。现在全站只有一种帧率写法。
   */
  const sourceSummary = $derived.by(() => {
    const m = app.media;
    if (!m || !m.has_video) return '';
    const spec = mediaSpec(m);
    const parts = [spec.resolution, spec.orientation, spec.fpsLabel].filter(Boolean);
    if (m.is_hdr) parts.push(m.hdr_format || 'HDR');
    return parts.join(' · ');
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

  // 当前播放时刻命中的实时字幕（供互动画面叠层显示）
  const liveCaptionLines = $derived.by(() => {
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
    const tr =
      exporter.track !== 'source'
        ? (app.translations[exporter.lang]?.texts[hitIdx] || '').trim().replace(/\n+/g, ' ')
        : '';
    if (exporter.track === 'target') return tr ? [tr] : [];
    if (exporter.track === 'both') return tr ? [src, tr] : src ? [src] : [];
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
    if (!exporter.outDir) exporter.outDir = pickVideoExportDir(app.config);
    if (!exporter.plan) void refreshExportPlan();
    if (hasTranslations && !app.translations[app.trackLang]?.texts.length) {
      exporter.lang = translationLangs[0] ?? app.trackLang;
    } else {
      exporter.lang = app.trackLang;
    }
    if (app.track !== 'source' && app.translations[app.trackLang]?.texts.length) {
      exporter.track = app.track;
      subTrack = app.track;
    }
    subLang = exporter.lang;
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
    if (!langs.includes(exporter.lang)) exporter.lang = langs[0];
    if (!langs.includes(subLang)) subLang = exporter.lang;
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
    void exporter.clip.start;
    void exporter.clip.end;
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
    void subFormat;
  });

  const burnMode = $derived(exporter.mode === 'burn');
  const showStyleEditor = $derived(burnMode || subFormat === 'ASS');
  const showBilingualStyle = $derived(
    exporter.track === 'both' || (subFormat === 'ASS' && subTrack === 'both'),
  );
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
  const batchText = $derived(
    batchLabel(exporter.run.batchIndex, exporter.run.batchTotal, exporter.run.batchLabel),
  );
  const segmentCount = $derived(exporter.clip.segments?.length ?? 0);
  /** 产物数只认后端；plan 未回来时先按段数乐观显示，回来后以 output_count 为准。 */
  const plannedOutputs = $derived(plan?.output_count ?? segmentCount);
  const splitMode = $derived(
    segmentCount >= 2 && exporter.splitByChapter && plannedOutputs > 1,
  );
  const mergeMode = $derived(segmentCount >= 2 && !splitMode);
  /** 兜底：用户开了分章，但后端判定为单段（理论上修完不会再出现）。 */
  const splitDowngraded = $derived(
    segmentCount >= 2 && exporter.splitByChapter && plan?.output_count === 1,
  );
  const primaryLabel = $derived.by(() => {
    if (exporter.running) return '导出中…';
    if (exporter.result) return '再导一份';
    if (splitMode) return `按章导出 ${plannedOutputs} 个文件`;
    if (mergeMode) return `合并导出 ${segmentCount} 个章节`;
    if (scoped) return '导出本段成片';
    return '开始导出';
  });
  const dockSummary = $derived.by(() => {
    if (inspectorTab === 'subtitle') {
      const trk = exporter.track === 'both' ? '双语' : exporter.track === 'target' ? '译文' : '原文';
      const cnt = scoped ? `${scopeSpan.count} 条` : `${app.cues.length} 条`;
      return `${subFormat} · ${trk} · ${cnt}`;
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
    },
  );
  const secScaleRange = $derived(styleRanges.secondary_scale ?? ([0.55, 1.1] as [number, number]));

  const scoped = $derived(exporter.clip.end > 0);
  const scopeSpan = $derived(clipSpan(app.cues, exporter.clip));
  const scopeLength = $derived(clipLength(exporter.clip, app.media?.duration || 0));

  function sameNumber(a: number, b: number): boolean {
    return Math.abs(a - b) < 0.005;
  }

  function styleMatches(style: SubtitleStylePayload): boolean {
    const current = exporter.style;
    return (
      current.font === style.font &&
      current.weight === style.weight &&
      sameNumber(current.size, style.size) &&
      sameNumber(current.outline, style.outline) &&
      current.shadow === style.shadow &&
      current.position === style.position &&
      sameNumber(current.margin, style.margin) &&
      current.fill.toUpperCase() === style.fill.toUpperCase() &&
      current.outline_color.toUpperCase() === style.outline_color.toUpperCase()
    );
  }

  const matchedPreset = $derived(
    stylePresets.find((preset) => styleMatches(preset.style))?.key ?? '',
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

  async function exportSubtitle() {
    if (!app.cues.length || subBusy) return;
    if (subTrack !== 'source' && !hasTranslations) {
      toast('还没有译文轨；先到「双语翻译」生成并应用一版', 'warn');
      return;
    }
    if (scoped && !scopeSpan.count) {
      toast('这个导出范围里没有字幕：换一个章节或调整入/出点', 'warn');
      return;
    }
    subBusy = true;
    try {
      const res = await exportCues(subFormat, {
        track: subTrack,
        lang: subTrack === 'source' ? '' : subLang || app.trackLang,
        clipStart: scoped ? exporter.clip.start : 0,
        clipEnd: scoped ? exporter.clip.end : 0,
        clipLabel: scoped ? exporter.clip.label : '',
      });
      if (res) lastSubtitle = res.path;
    } finally {
      subBusy = false;
    }
  }

  function openResultDir() {
    const target = exporter.result?.path || exporter.outDir;
    if (target) void window.kikusub.openPath(target.replace(/\/[^/]+$/, ''));
  }

  function revealResult() {
    if (exporter.result?.path) window.kikusub.revealInFinder(exporter.result.path);
  }

  function again() {
    resetExportPanel({ record: true, keepOutDir: true });
    void refreshExportPlan();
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
  <section class="export-stage">
    <!--
      P4-9：舞台合并成一个滚动上下文 —— 监视器 + 规格卡在 `.stage-scroll` 里滚，
      裁切台固定在舞台底部（`flex: 0 0 auto`）。原来舞台与裁切台各滚一次，
      窗口一矮就两条滚动条。
    -->
    <div class="stage-scroll">
      <ExportMonitor
      {videoSrc}
      hasMedia={Boolean(app.media)}
      mediaWidth={app.media?.video_width || 1280}
      mediaHeight={app.media?.video_height || 720}
      planWidth={plan?.width || 0}
      planHeight={plan?.height || 0}
      aspect={exporter.aspect}
      fitMode={exporter.fitMode}
      aspectChanged={Boolean(plan?.aspect_changed)}
      showBurnStyle={showStyleEditor}
      style={exporter.style}
      {liveCaptionLines}
      {safeGuide}
      {playing}
      currentTime={playTime}
      {duration}
      fps={mediaFps}
      clipStart={exporter.clip.start}
      clipEnd={exporter.clip.end}
      {loopSelection}
      disabled={exporter.running}
      onvideo={(node) => (videoNode = node)}
      onsafeguidechange={(on) => (safeGuide = on)}
      ontoggleplay={togglePlay}
      onstepframe={stepFrame}
      onmarkin={markIn}
      onmarkout={markOut}
      onjumpin={() => seekTo(scoped ? exporter.clip.start : 0)}
      onjumpout={() => seekTo(scoped ? exporter.clip.end : duration)}
      onresetclip={() => setExportClip(FULL_CLIP)}
      onloopchange={(on) => (loopSelection = on)}
      onimport={() => setView('import')}
      ontimeupdate={(t) => (playTime = t)}
      onplaystate={(p) => (playing = p)}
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
      {#if plan}
        <!--
          P4-3 + §7 #2：规格**只在这一处**。
            - 「成片监看」卡片头那行 `640×360 · 740 KB · 7s` 已删；
            - 「裁切范围」这一行也删 —— 裁切台头部与走带时钟已经各说了一次，
              这里是第三份（同一件事说三遍）。
          下面两行读的都是 G1 的同一个 `planSpec` 对象。
        -->
        <div class="spec-well metrics">
          <div class="spec-item">
            <span class="spec-k">输出规格</span>
            <b class="spec-v mono">{outLabel}</b>
          </div>
          <div class="spec-item">
            <span class="spec-k">预计体积与耗时</span>
            <b class="spec-v mono">{estimated}</b>
          </div>
        </div>
        {#if plan.container === 'mkv' || plan.warnings.length || splitDowngraded}
          <div class="plan-warns">
            {#if plan.container === 'mkv'}
              <span class="warn-text">MKV 容器输出</span>
            {/if}
            {#if splitDowngraded}
              <span class="warn-text">
                所选的 {segmentCount} 个章节首尾相接，按章拆分不适用，将合并为 1 个成片
              </span>
            {/if}
            {#each plan.warnings as warning (warning)}
              <span class="warn-text">{warning}</span>
            {/each}
          </div>
        {/if}
      {:else if exporter.planLoading}
        <div class="spec-well muted">正在估算输出…</div>
      {:else if exporter.planError}
        <div class="spec-well warn-text">{exporter.planError}</div>
      {/if}

      {#if exporter.running}
        <div class="run-card">
          <div class="run-top">
            <span class="spin"></span>
            <b>{exporter.stage || '正在导出…'}</b>
            <span class="run-pct">{exporter.progress}%</span>
          </div>
          <div class="run-bar"><i style="width:{Math.max(2, exporter.progress)}%"></i></div>
          <div class="run-meta">
            <span>已处理 {formatDuration(exporter.outS)} / {formatDuration(plan?.duration ?? 0)}</span>
            {#if exporter.speed}<span>{exporter.speed}</span>{/if}
            {#if etaText}<span class="run-eta">{etaText}</span>{/if}
            {#if batchText}<span class="run-batch">{batchText}</span>{/if}
            <div class="spacer"></div>
            <MacButton
              variant="ghost"
              size="sm"
              onclick={cancelExport}
              disabled={exporter.stage === '正在停止导出…'}
            >
              {exporter.stage === '正在停止导出…' ? '停止中…' : '取消'}
            </MacButton>
          </div>
        </div>
      {:else if exporter.result}
        <div class="done-card">
          <div class="done-top">
            <span class="done-ico"><Icon name="check" size={12} /></span>
            <b>导出完成</b>
            <span class="done-meta">
              {formatBytes(exporter.result.size)} · {exporter.result.width}×{exporter.result.height} ·
              {exporter.result.elapsed.toFixed(1)}s
            </span>
          </div>
          <!--
            清单 §4.5：单文件显示文件名 + 定位；按章拆分时列出**每章一行**
            （文件名 + 体积 + 单独定位），而不是只给第一个文件让人自己去目录里翻。
          -->
          {#if (exporter.result.outputs?.length ?? 0) > 1}
            <div class="done-list">
              {#each exporter.result.outputs ?? [] as item (item.path)}
                <div class="done-row">
                  <span class="done-row-name mono" title={item.path}>{item.name}</span>
                  <span class="done-row-size mono">{formatBytes(item.size)}</span>
                  <button
                    type="button"
                    class="done-row-locate"
                    title={`在访达中显示 ${item.name}`}
                    aria-label={`在访达中显示 ${item.name}`}
                    onclick={() => window.kikusub.revealInFinder(item.path)}
                  >
                    <Icon name="folder" size={11} />
                  </button>
                </div>
              {/each}
            </div>
          {:else}
            <div class="done-path mono" title={exporter.result.path}>{exporter.result.name}</div>
          {/if}
          {#if exporter.result.srt_path}
            <div class="done-sub">字幕同时导出了：{exporter.result.srt_path.split('/').pop()}</div>
          {/if}
          <div class="done-actions">
            <MacButton variant="secondary" size="sm" onclick={revealResult}>
              <Icon name="folder" size={11} />在访达中显示
            </MacButton>
            <MacButton variant="ghost" size="sm" onclick={openResultDir}>打开文件夹</MacButton>
            <MacButton variant="ghost" size="sm" onclick={() => setView('review')}>回到核对台</MacButton>
            <MacButton variant="ghost" size="sm" onclick={again}>重置</MacButton>
          </div>
        </div>
      {:else if exporter.error}
        <div class="err-card">
          <Icon name="warn" size={13} />
          <span>{exporter.error}</span>
        </div>
      {/if}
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

    <div class="inspector-body">
      {#if !hasTranslations}
        <p class="track-note" role="status">
          <Icon name="warn" size={12} />
          <span>{NO_TRANSLATION_HINT}</span>
          <MacButton variant="ghost" size="sm" onclick={() => setView('translate')}>
            去双语翻译
          </MacButton>
        </p>
      {/if}

      {#if inspectorTab === 'video'}
        <ExportVideoPanel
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
          defaultTrack={exporter.track}
          defaultLang={exporter.lang}
          splitByChapter={exporter.splitByChapter}
        />
      {/if}
    </div>

    <!--
      D2：输出目录固定在底部 Dock，永不滚出首屏；摘要与主按钮同一块。
      主按钮文案按「全片 / 单段 / 合并多章 / 按章拆分」四种语义给出，不再永远写「开始导出」。
    -->
    <div class="inspector-foot">
      <div class="dock-dir">
        <Icon name="folder" size={11} />
        <span class="out-path mono" title={exporter.outDir}>{exporter.outDir || '—'}</span>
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
      <div class="foot-summary">{dockSummary}</div>
      <div class="actions">
        {#if inspectorTab === 'subtitle'}
          <MacButton
            variant="primary"
            size="lg"
            class="go-btn"
            onclick={exportSubtitle}
            disabled={!app.cues.length || subBusy || (scoped && !scopeSpan.count)}
          >
            <Icon name="export" size={13} />
            {subBusy ? '导出中…' : scoped ? '导出本段字幕' : '导出字幕'}
          </MacButton>
        {:else}
          <MacButton
            variant="primary"
            size="lg"
            class="go-btn"
            onclick={startExport}
            disabled={!app.media || exporter.running || !app.cues.length || (scoped && !scopeSpan.count) || (exporter.track !== 'source' && !selectedTranslation)}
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
   * 舞台里可滚的那一段（监视器 + 规格卡）。
   *
   * P4-9：舞台合并成一个滚动上下文 —— 监视器 + 规格卡在这里滚，
   * 裁切台固定在舞台底部（`flex: 0 0 auto`）。原来舞台与裁切台各滚一次，
   * 窗口一矮就两条滚动条。
   */
  .stage-scroll {
    flex: 1 1 auto;
    min-height: 0;
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
    overflow-y: auto;
  }

  .stage-foot {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    /* A4 硬约束：规格卡有 `flex-shrink: 0` 保底，绝不被视频区压扁或挤出视口。 */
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
    background: rgba(255, 255, 255, 0.06);
    color: var(--hud-ink-2);
    font: inherit;
    font-size: 11px;
    cursor: default;
    white-space: nowrap;
  }
  .stage-nav:hover {
    color: var(--hud-ink);
    background: rgba(255, 255, 255, 0.12);
    border-color: var(--hud-border);
  }
  .spec-well {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-3);
    background: var(--surface);
    box-shadow: var(--shadow-card);
    border-radius: var(--rad-card);
    padding: var(--sp-2) var(--sp-4);
    font-size: 12px;
  }
  .spec-well.muted {
    color: var(--ink-3);
  }
  .spec-item {
    display: flex;
    align-items: baseline;
    gap: var(--sp-2);
  }
  .spec-k {
    color: var(--ink-3);
    font-size: 11.5px;
  }
  .spec-v {
    color: var(--ink);
    font-weight: 550;
    font-variant-numeric: tabular-nums;
  }
  .plan-warns {
    display: flex;
    flex-wrap: wrap;
    gap: var(--sp-2);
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
    border-bottom: 0.5px solid var(--line-2);
    flex: 0 0 auto;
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
  .done-list {
    display: flex;
    flex-direction: column;
    gap: 2px;
    max-height: 132px;
    overflow-y: auto;
    margin: var(--sp-1) 0;
  }
  .done-row {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto auto;
    align-items: center;
    gap: var(--sp-2);
    font-size: 11px;
  }
  .done-row-name {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    color: var(--ink-2);
  }
  .done-row-size {
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
  .done-row-locate {
    appearance: none;
    border: 0;
    background: transparent;
    color: var(--accent);
    padding: 0 2px;
    cursor: default;
    display: inline-flex;
    align-items: center;
  }
  .run-eta,
  .run-batch {
    color: var(--ink-2);
    font-variant-numeric: tabular-nums;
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
    background: var(--warn-soft);
    color: var(--warn);
    font-size: 11.5px;
    line-height: 16px;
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
    color: var(--warn);
    font-size: 11.5px;
    line-height: 16px;
  }

  .dim {
    opacity: 0.55;
  }

  .out-path {
    flex: 1 1 90px;
    min-width: 0;
    font-weight: 400;
    font-size: 11.5px;
    color: var(--ink-2);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    text-align: right;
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
    border: 0;
    border-radius: var(--rad-control);
    background: var(--well);
    padding: 6px var(--sp-2);
    text-align: center;
    color: var(--ink);
    font-size: 12px;
    font-weight: 500;
    cursor: default;
    transition: background var(--dur-fast) var(--ease);
  }
  .style-preset:hover:not(:disabled) {
    background: var(--well-hover);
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
    background: var(--well);
  }
  .inspector-body :global(.path-link) {
    max-width: 180px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    color: var(--accent-text);
  }

  .warn-text {
    font-size: 11.5px;
    color: var(--warn);
  }

  .run-card,
  .done-card,
  .err-card {
    border-radius: var(--rad-card);
    padding: var(--sp-3) var(--sp-4);
    background: var(--surface);
    box-shadow: var(--shadow-card);
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
  .done-card {
    background: var(--success-soft);
    box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--success) 32%, transparent);
  }
  .err-card {
    flex-direction: row;
    align-items: center;
    background: var(--danger-soft);
    color: var(--danger);
    font-size: 12px;
  }
  .run-top,
  .done-top {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    font-size: 12.5px;
    color: var(--ink);
  }
  .run-pct {
    margin-left: auto;
    font-family: var(--font-mono);
    font-size: 12px;
    color: var(--accent-text);
    font-variant-numeric: tabular-nums;
  }
  .run-bar {
    height: 5px;
    border-radius: 3px;
    background: var(--well);
    overflow: hidden;
  }
  .run-bar i {
    display: block;
    height: 100%;
    background: var(--accent);
    transition: width 180ms linear;
  }
  .run-meta,
  .done-meta {
    font-size: 11px;
    color: var(--ink-2);
    font-variant-numeric: tabular-nums;
  }
  .run-meta {
    display: flex;
    align-items: center;
    gap: var(--sp-3);
  }
  .spacer {
    flex: 1;
  }
  .done-ico {
    width: 18px;
    height: 18px;
    border-radius: 50%;
    display: grid;
    place-items: center;
    background: var(--success);
    color: var(--on-accent);
  }
  .done-path {
    font-size: 12px;
    color: var(--ink);
    word-break: break-all;
  }
  .done-sub {
    font-size: 11.5px;
    color: var(--ink-2);
  }
  .done-actions {
    display: flex;
    gap: var(--sp-2);
    flex-wrap: wrap;
  }
  .spin {
    width: 12px;
    height: 12px;
    border-radius: 50%;
    border: 2px solid var(--accent-soft);
    border-top-color: var(--accent);
    animation: spin 800ms linear infinite;
  }
  @keyframes spin {
    to {
      transform: rotate(360deg);
    }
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
