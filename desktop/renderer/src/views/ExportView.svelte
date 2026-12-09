<script lang="ts">
  /**
   * 交付页（Pro Monitor + Waveform Trim + Inspector）：
   * - 左侧主舞台：互动视频监看（实时按目标画幅构图 + 精渲/特写切换 + 安全区参考线）
   *   + 波形入点/出点（In/Out）可视化裁切时间轴 + 规格与进度卡片
   * - 右侧检查器（364px）：[导出成片 | 字幕样式 | 字幕文件] + 画幅/填充/分辨率/码率/编码/色彩/CPU 档位
   */
  import { onDestroy, onMount } from 'svelte';
  import Icon from '../components/Icon.svelte';
  import ClipScopePicker from '../components/ClipScopePicker.svelte';
  import ExportMonitor, { type MonitorMode } from '../components/export/ExportMonitor.svelte';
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
    scheduleStylePreview,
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
    setExportQuality,
    setExportResolution,
    setExportSrt,
    setExportTrack,
    setPreviewAt,
    setPreviewText,
    setPreviewZoom,
    setView,
    startExport,
    toast,
    updateExportStyle,
  } from '../lib/store.svelte';
  import { formatBytes, formatDuration, tcShort } from '../lib/time';
  import { exportSpec, exportSpecLabel } from '../lib/exportSpec';
  import { mediaSpec } from '../lib/mediaSpec';
  import { isTypingTarget } from '../lib/typing';

  type InspectorTab = 'video' | 'style' | 'subtitle';

  let inspectorTab = $state<InspectorTab>('video');
  let monitorMode = $state<MonitorMode>('video');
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
  const NO_TRANSLATION_HINT =
    '还没有译文轨：先到「双语翻译」生成并应用一版，这里才能选译文 / 双语。';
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
  function setPreset(key: string) {
    setExportQuality(key as 'small' | 'balanced' | 'high' | 'ultra');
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
  const presetCards = $derived(
    exporter.options?.presets ?? [
      { key: 'small', label: '轻量分享', factor: 0.56, crf: 24, hint: '体积更小，适合发群或传网盘。' },
      { key: 'balanced', label: '平台推荐', factor: 1, crf: 20, hint: '短视频平台抗二压甜点。' },
      { key: 'high', label: '高画质', factor: 1.67, crf: 17, hint: '保留更多纹理与暗部细节。' },
      { key: 'ultra', label: '母版收藏', factor: 2.67, crf: 14, hint: '接近源画质的收藏档。' },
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

  const activePresetHint = $derived(presetCards.find((p) => p.key === exporter.preset)?.hint ?? '');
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
    if (monitorMode !== 'video') {
      setPreviewAt(clamped);
      scheduleStylePreview(160);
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
    if (monitorMode !== 'video') {
      monitorMode = 'video';
      setPreviewZoom(false);
    }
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

  function handleMonitorMode(next: MonitorMode) {
    if (next !== 'video' && videoNode && !videoNode.paused) {
      videoNode.pause();
    }
    monitorMode = next;
    setPreviewAt(playTime > 0 ? playTime : null);
    setPreviewZoom(next === 'zoom');
    if (next !== 'video') scheduleStylePreview(0);
  }

  function handleTabChange(next: string) {
    inspectorTab = next as InspectorTab;
    if (inspectorTab === 'style' && showStyleEditor && monitorMode === 'video') {
      handleMonitorMode('render');
    }
  }

  onMount(() => {
    mounted = true;
    window.addEventListener('keydown', onKeydown);
    void loadExportOptions();
    void loadExportStyles().then(() => scheduleStylePreview(80));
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
    if (mounted && app.connected && showStyleEditor && exporter.stylesLoaded) {
      scheduleStylePreview(160);
    }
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
  const planSpec = $derived(exportSpec(plan, exporter.codec));
  const estimated = $derived(planSpec.estimated || '—');
  const outLabel = $derived(exportSpecLabel(plan, exporter.codec, exporter.mode));
  const dockSummary = $derived.by(() => {
    if (inspectorTab === 'subtitle') {
      const trk = subTrack === 'both' ? '双语' : subTrack === 'target' ? '译文' : '原文';
      const cnt = scoped ? `${scopeSpan.count} 条` : `${app.cues.length} 条`;
      return `${subFormat} · ${trk} · ${cnt}`;
    }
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
    { id: 'exp-tab-style', value: 'style', label: '字幕样式' },
    { id: 'exp-tab-subtitle', value: 'subtitle', label: '字幕文件' },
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

  const presetOptions = $derived<SegmentOption[]>(
    presetCards.map((p) => ({
      value: p.key,
      label: p.label,
      title: p.hint,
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
  const previewMetaText = $derived(
    `${styleFonts.find((font) => font.key === exporter.style.font)?.label ?? '—'} · ${
      styleWeights.find((weight) => weight.key === exporter.style.weight)?.label ?? ''
    }`,
  );
</script>

<div class="export-view">
  <!--
    左侧主舞台：互动视频监看 + 波形入/出点裁切台。

    2026-12 前端优化 · P4-2：**原来那条独立的子工具栏整条删掉**
    （导出范围 / 源片规格胶囊 / 回到核对台），因为它和预览卡的卡片头信息重叠。
    现在：
      - 「导出范围」并进预览卡卡片头左上角（与「成片监看」同一行）；
      - 「回到核对台」并进卡片头右上角（与交互模式分段同一行）；
      - 源片规格胶囊也删了 —— 规格在全站只留在顶栏片名的悬停气泡（G1/G2）。
    预览画面因此再大一圈。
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
      mode={monitorMode}
      showBurnStyle={showStyleEditor}
      style={exporter.style}
      stylePreviewUrl={exporter.stylePreviewUrl}
      stylePreviewBusy={exporter.stylePreviewBusy}
      previewText={exporter.previewText}
      previewMeta={previewMetaText}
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
      onmodechange={handleMonitorMode}
      onsafeguidechange={(on) => (safeGuide = on)}
      onpreviewtext={setPreviewText}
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
        <!--
          P4-8：命中条数改用 `ClipScopePicker` **自带的**计数（`showCounts`），
          删掉页面手写的那份 `.cue-count` —— 同一个数算两遍、且格式不一致。
        -->
        <ClipScopePicker
          compact
          label="导出范围"
          showCounts
          onDark
          disabled={exporter.running}
        />
      {/snippet}
      {#snippet headRight()}
        <MacButton variant="ghost" size="sm" onclick={() => setView('review')}>
          <Icon name="listcheck" size={12} />回到核对台
        </MacButton>
      {/snippet}
    </ExportMonitor>

    <div class="stage-foot">
      {#if exporter.stylePreviewError}
        <div class="warn-text">{exporter.stylePreviewError}</div>
      {/if}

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
        {#if plan.container === 'mkv' || plan.warnings.length}
          <div class="plan-warns">
            {#if plan.container === 'mkv'}
              <span class="warn-text">MKV 容器输出</span>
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
          <div class="done-path mono" title={exporter.result.path}>{exporter.result.name}</div>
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
        disabled={exporter.running}
        onseek={seekTo}
        onscrub={scrubTo}
        oncommitclip={(scope: ClipScope) => setExportClip(scope)}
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
        <InsetGroup
          title="封装与字幕"
          description="章节标记按起点排序写入容器，IINA 等播放器可直接跳转（可在核对台右侧「章节」页签添加）。"
        >
          <InsetRow label="形式" info={modeInfoText}>
            <SegmentedControl
              size="sm"
              value={exporter.mode}
              options={modeOptions}
              ariaLabel="导出形式"
              onchange={setMode}
            />
          </InsetRow>

          {#if scoped && exporter.mode === 'copy'}
            <div class="clip-copy-hint">
              <Icon name="warn" size={12} />
              <span>
                仅封装按关键帧切片，精切（严格 {formatDuration(scopeLength)}）请改用「烧录硬字幕」或「软字幕」。
              </span>
            </div>
          {/if}

          <InsetRow label="字幕轨">
            <SegmentedControl
              size="sm"
              value={exporter.track}
              options={videoTrackOptions}
              ariaLabel="成片字幕轨"
              onchange={(v) => setExportTrack(v as 'source' | 'target' | 'both')}
            />
          </InsetRow>

          {#if exporter.track !== 'source'}
            <InsetRow label="译文语种" nowrap>
              <!-- N2：统一外壳的原生 select；保留 `.insp-select` 作兼容钩子。 -->
              <SelectControl
                selectClass="insp-select"
                value={exporter.lang}
                onchange={(e) => setExportLang((e.currentTarget as HTMLSelectElement).value)}
                ariaLabel="译文语种"
                title="选择译文语种"
              >
                {#each translationLangs as lang (lang)}
                  <option value={lang}>{lang}</option>
                {/each}
              </SelectControl>
            </InsetRow>
          {/if}

          <InsetRow
            label="章节标记"
            sublabel={chapterCount() ? `${chapterCount()} 个` : '暂无'}
          >
            <!--
              P4-6：换 `ui/ToggleSwitch`，**右边只留开关**。
              原来左边写「章节标记」、右边又写「☑ 写入章节标记」—— 同一句话说两遍。
            -->
            <ToggleSwitch
              size="sm"
              checked={exporter.writeChapters && chapterCount() > 0}
              disabled={!chapterCount() || exporter.running}
              ariaLabel="写入章节标记"
              title="按起点排序写入容器；IINA 等播放器可直接跳转"
              onclick={() => setExportChapters(!exporter.writeChapters)}
            />
          </InsetRow>

          <InsetRow label="随片字幕">
            <ToggleSwitch
              size="sm"
              checked={exporter.exportSrt}
              ariaLabel="同时导出 SRT"
              title="除成片外，另存一份与当前时间轴一致的 SRT 字幕文件"
              onclick={() => setExportSrt(!exporter.exportSrt)}
            />
          </InsetRow>
        </InsetGroup>

        <!--
          P4-7：原来右栏 12 行每行一个 ⓘ 圆圈问号，一屏一片问号。
          现在改成**段落级说明**（`InsetGroup.description`），行内只保留真需要
          单条解释的 1–2 个（构图填充、画质码率）。
        -->
        <InsetGroup
          title="画幅与画质"
          description="对标短视频平台发布规格；原比例会自动尊重 iPhone 竖屏旋转方向，绝不强拉横屏。分辨率按短边定档：9:16 竖屏选 1080p 输出 1080×1920。"
        >
          <div class:dim={exporter.mode === 'copy'}>
            <InsetRow label="画幅比例" nowrap>
              <SelectControl
                selectClass="insp-select"
                value={exporter.aspect}
                disabled={exporter.running || exporter.mode === 'copy'}
                onchange={(e) => setAspect((e.currentTarget as HTMLSelectElement).value)}
                ariaLabel="画幅比例"
              >
                {#each aspectList as item (item.key)}
                  <option value={item.key}>{item.label}</option>
                {/each}
              </SelectControl>
            </InsetRow>

            {#if showFitRow}
              <InsetRow
                label="构图填充"
                info="当目标画幅与原片不同时的适配方式：居中裁切满屏 / 原画模糊背景 / 黑边保留。"
              >
                <SegmentedControl
                  size="sm"
                  value={exporter.fitMode}
                  options={fitModeOptions}
                  ariaLabel="构图填充"
                  onchange={setFitMode}
                />
              </InsetRow>
            {/if}

            <InsetRow
              label="分辨率"
              nowrap
            >
              <SelectControl
                selectClass="insp-select"
                value={exporter.resolution}
                disabled={exporter.running || exporter.mode === 'copy'}
                onchange={(e) => setResolution((e.currentTarget as HTMLSelectElement).value)}
                ariaLabel="分辨率"
              >
                {#each resolutionList as res (res.key)}
                  <option value={res.key}>{res.label}</option>
                {/each}
              </SelectControl>
            </InsetRow>

            <InsetRow
              label="画质码率"
              info={exporter.mode === 'copy' ? '仅封装保持源画质' : activePresetHint}
              nowrap
            >
              <!--
                P4-5 ①：「画质码率」原来是一个 4 项的分段控件（轻量分享 / 平台推荐 /
                高画质 / 母版收藏），宽度把这一行挤成两行（锯齿）。改成**原生下拉**，
                与相邻的分辨率 / 画幅比例一致。
              -->
              <SelectControl
                selectClass="insp-select"
                value={exporter.preset}
                disabled={exporter.running || exporter.mode === 'copy'}
                onchange={(e) => setPreset((e.currentTarget as HTMLSelectElement).value)}
                ariaLabel="画质码率"
                title={activePresetHint}
              >
                {#each presetCards as preset (preset.key)}
                  <option value={preset.key}>{preset.label}</option>
                {/each}
              </SelectControl>
            </InsetRow>

            <InsetRow label="编码格式" info={activeCodecHint} nowrap>
              <SegmentedControl
                size="sm"
                value={exporter.codec}
                options={codecOptions}
                ariaLabel="视频编码格式"
                onchange={setCodec}
              />
            </InsetRow>

            <InsetRow
              label="色彩空间"
              sublabel={app.media?.is_hdr ? `检测到 ${app.media.hdr_format || 'HDR'}` : undefined}
              info={activeColorHint}
              nowrap
            >
              <!-- P4-5 ②：「自动（HDR 转 Rec.709）」收窄成「自动」（完整说明在 tooltip 里）。 -->
              <SelectControl
                selectClass="insp-select"
                value={exporter.colorSpace}
                disabled={exporter.running || exporter.mode === 'copy'}
                onchange={(e) => setColorSpace((e.currentTarget as HTMLSelectElement).value)}
                ariaLabel="色彩空间"
                title={activeColorHint}
              >
                {#each colorSpaceList as cs (cs.key)}
                  <option value={cs.key}>{shortLabel(cs.key, cs.label)}</option>
                {/each}
              </SelectControl>
            </InsetRow>
          </div>
        </InsetGroup>

        <InsetGroup
          title="性能与输出"
          description="CPU 档位决定编码占用的核心数：低档约 15%、平衡约 25–30%、高档全核冲刺。越高的档位越快，也越影响你同时做别的事。"
        >
          <div class:dim={exporter.mode === 'copy'}>
            <InsetRow label="CPU 占用" info={activePerfHint} nowrap>
              <!-- P4-5 ④：「后台流畅 / 平衡 / 性能拉满」收窄成「低 / 平衡 / 高」。 -->
              <SelectControl
                selectClass="insp-select"
                value={exporter.performance}
                disabled={exporter.running || exporter.mode === 'copy'}
                onchange={(e) => setPerformance((e.currentTarget as HTMLSelectElement).value)}
                ariaLabel="CPU 占用"
                title={activePerfHint}
              >
                {#each perfList as p (p.key)}
                  <option value={p.key}>{shortLabel(p.key, p.label)}</option>
                {/each}
              </SelectControl>
            </InsetRow>
          </div>

          <InsetRow label="目录">
            <span class="out-path mono" title={exporter.outDir}>{exporter.outDir || '—'}</span>
            <MacButton variant="secondary" size="sm" onclick={chooseOutDir} disabled={exporter.running}>
              更改
            </MacButton>
            <MacButton
              variant="ghost"
              size="sm"
              onclick={() => exporter.outDir && window.kikusub.openPath(exporter.outDir)}
            >
              打开
            </MacButton>
          </InsetRow>
        </InsetGroup>
      {:else if inspectorTab === 'style'}
        {#if !showStyleEditor}
          <InsetGroup>
            <div class="style-disabled-note">
              <span>当前成片模式不烧录字幕；切至「烧录硬字幕」或导出 ASS 即可调样式。</span>
              <MacButton variant="secondary" size="sm" onclick={() => setMode('burn')} disabled={exporter.running}>
                切至烧录硬字幕
              </MacButton>
            </div>
          </InsetGroup>
        {/if}

        <InsetGroup
          title="样式预设"
          description={burnMode ? '用于烧录硬字幕与 ASS 导出' : '用于 ASS 字幕导出（当前成片模式不烧录）'}
        >
          {#snippet headerAction()}
            <MacButton variant="ghost" size="sm" onclick={resetExportStyle} disabled={exporter.running}>
              恢复默认
            </MacButton>
          {/snippet}
          <div class="preset-grid">
            {#each stylePresets as preset (preset.key)}
              <button
                type="button"
                class="style-preset"
                class:on={matchedPreset === preset.key}
                onclick={() => applyExportStylePreset(preset.key)}
                disabled={exporter.running}
                title={preset.hint}
              >
                {preset.label}
              </button>
            {/each}
          </div>
        </InsetGroup>

        <InsetGroup title="字体与排版">
          <InsetRow label="字体" compact nowrap>
            <SelectControl
              selectClass="insp-select"
              value={exporter.style.font}
              onchange={(e) => updateExportStyle({ font: (e.currentTarget as HTMLSelectElement).value })}
              disabled={exporter.running}
              ariaLabel="字幕字体"
            >
              {#each styleFonts as font (font.key)}
                <option value={font.key} disabled={!font.available}>
                  {font.label}{font.available ? '' : '（不可用）'}
                </option>
              {/each}
            </SelectControl>
          </InsetRow>

          <InsetRow label="字重" compact>
            <SegmentedControl
              size="sm"
              value={exporter.style.weight}
              options={weightOptions}
              ariaLabel="字重"
              onchange={setWeight}
            />
          </InsetRow>

          <InsetRow label="字号" compact>
            <input
              class="slider"
              type="range"
              min={styleRanges.size[0]}
              max={styleRanges.size[1]}
              step="0.02"
              value={exporter.style.size}
              oninput={(e) => updateExportStyle({ size: Number(e.currentTarget.value) })}
              disabled={exporter.running}
            />
            <span class="num mono">{Math.round(exporter.style.size * 100)}%</span>
          </InsetRow>

          <InsetRow label="描边" compact>
            <input
              class="slider"
              type="range"
              min={styleRanges.outline[0]}
              max={styleRanges.outline[1]}
              step="0.05"
              value={exporter.style.outline}
              oninput={(e) => updateExportStyle({ outline: Number(e.currentTarget.value) })}
              disabled={exporter.running}
            />
            <span class="num mono">{Math.round(exporter.style.outline * 100)}%</span>
          </InsetRow>

          <InsetRow label="位置" compact>
            <SegmentedControl
              size="sm"
              value={exporter.style.position}
              options={positionOptions}
              ariaLabel="字幕位置"
              onchange={(v) => setPosition(v as 'bottom' | 'top')}
            />
          </InsetRow>

          <InsetRow label="边距" compact>
            <input
              class="slider"
              type="range"
              min={styleRanges.margin[0]}
              max={styleRanges.margin[1]}
              step="0.1"
              value={exporter.style.margin}
              oninput={(e) => updateExportStyle({ margin: Number(e.currentTarget.value) })}
              disabled={exporter.running}
            />
            <span class="num mono">{exporter.style.margin.toFixed(1)}%</span>
          </InsetRow>

          <InsetRow label="阴影" compact>
            <label class="chk">
              <input
                type="checkbox"
                checked={exporter.style.shadow}
                onchange={(e) => updateExportStyle({ shadow: e.currentTarget.checked })}
                disabled={exporter.running}
              />
              <span class="chk-text">启用阴影</span>
            </label>
          </InsetRow>
        </InsetGroup>

        <InsetGroup title="颜色与双语">
          <InsetRow label="主行 / 描边色" compact>
            <input
              class="color"
              type="color"
              title="主行颜色"
              aria-label="主行颜色"
              value={exporter.style.fill}
              oninput={(e) => updateExportStyle({ fill: e.currentTarget.value.toUpperCase() })}
              disabled={exporter.running}
            />
            <input
              class="color"
              type="color"
              title="描边颜色"
              aria-label="描边颜色"
              value={exporter.style.outline_color}
              oninput={(e) => updateExportStyle({ outline_color: e.currentTarget.value.toUpperCase() })}
              disabled={exporter.running}
            />
          </InsetRow>

          {#if showBilingualStyle}
            <InsetRow label="原文比例" compact>
              <input
                class="slider"
                type="range"
                min={secScaleRange[0]}
                max={secScaleRange[1]}
                step="0.02"
                value={exporter.style.secondary_scale ?? 0.78}
                oninput={(e) =>
                  updateExportStyle({ secondary_scale: Number(e.currentTarget.value) })}
                disabled={exporter.running}
              />
              <span class="num mono">{Math.round((exporter.style.secondary_scale ?? 0.78) * 100)}%</span>
            </InsetRow>

            <InsetRow label="原文颜色" compact>
              <input
                class="color"
                type="color"
                aria-label="原文颜色"
                value={exporter.style.secondary_fill ?? '#E6E6E6'}
                oninput={(e) =>
                  updateExportStyle({ secondary_fill: e.currentTarget.value.toUpperCase() })}
                disabled={exporter.running}
              />
            </InsetRow>
          {/if}
        </InsetGroup>

        {#if exporter.styles && !exporter.styles.fonts_ok}
          <div class="warn-text">{exporter.styles.font_error}</div>
        {:else if exporter.styleError}
          <div class="warn-text">{exporter.styleError}</div>
        {/if}
      {:else}
        <InsetGroup
          title="独立字幕导出"
          description={subFormat === 'ASS'
            ? 'ASS 保留字体、字号、描边与双语独立主副行样式，IINA / mpv / Aegisub 原生可读。'
            : '双语按官方双语 SRT 写法，同一时间轴下原文与译文各一条，译文缺失不留空行。'}
        >
          <InsetRow label="字幕轨">
            <SegmentedControl
              size="sm"
              value={subTrack}
              options={subTrackOptions}
              ariaLabel="字幕文件轨道"
              onchange={(v) => (subTrack = v as 'source' | 'target' | 'both')}
            />
          </InsetRow>

          <InsetRow label="文件格式">
            <SegmentedControl
              size="sm"
              value={subFormat}
              options={subFormatOptions}
              ariaLabel="字幕格式"
              onchange={(v) => (subFormat = v as 'SRT' | 'ASS' | 'VTT' | 'TXT')}
            />
          </InsetRow>

          {#if subTrack !== 'source'}
            <InsetRow label="译文语种" nowrap>
              <SelectControl
                selectClass="insp-select"
                bind:value={subLang}
                ariaLabel="字幕译文语种"
                title="字幕译文语种"
              >
                {#each translationLangs as lang (lang)}
                  <option value={lang}>{lang}</option>
                {/each}
              </SelectControl>
            </InsetRow>
          {/if}

          {#if lastSubtitle}
            <InsetRow label="最近导出">
              <MacButton
                variant="ghost"
                size="sm"
                class="path-link mono"
                title={lastSubtitle}
                onclick={() => window.kikusub.revealInFinder(lastSubtitle)}
              >
                {lastSubtitle.split('/').pop()}
              </MacButton>
            </InsetRow>
          {/if}
        </InsetGroup>
      {/if}
    </div>

    <div class="inspector-foot">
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
            {exporter.running ? '导出中…' : exporter.result ? '再导一份' : '开始导出'}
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
    gap: var(--sp-3);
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
