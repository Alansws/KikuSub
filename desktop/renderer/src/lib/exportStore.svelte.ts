/**
 * 成片导出面板的响应式状态与动作（2026-12-14 从 store.svelte.ts 抽出，红线 11）。
 *
 * `exporter` 的写入规则不变：只有 store 本体与 layering 白名单里的 setter 模块可以
 * 直接写字段；`store.svelte.ts` 通过 bridge 注入 `app/aiBridge/applyHistoryMeta/watchJob/toast`
 * 并原样再导出全部导出动作，组件与外部 `from '../lib/store.svelte'` 不变。
 */

import {
  api,
  type ExportAspect,
  type ExportCodec,
  type ExportColorSpace,
  type ExportEncoderEngine,
  type ExportFitMode,
  type ExportOptionsPayload,
  type ExportPerformance,
  type ExportPreset,
  type ExportPlan,
  type ExportRateControl,
  type ExportResult,
  type ExportStyleOptions,
  type SubtitleStylePayload,
} from './api';
import { clipCaption, isFullClip, normalizeClip, type ClipScope } from './clipRange';
import { invalidateEstimate } from './estimateState.svelte';
import {
  buildExportJobPayload,
  describeStyleChange,
  exportStylePresetLabel,
  exportUiStatesEqual,
  patchExportFromServer,
  type ExportUiState,
} from './exportHelpers';
import {
  exportAspectLabel,
  exportColorSpaceLabel,
  exportFitModeLabel,
  exportModeLabel,
  exportResolutionLabel,
  exportTrackLabel,
  shortPath,
} from './exportLabels';
import {
  DEFAULT_EXPORT_STYLE,
  readSavedExportStyle,
  resolveDefaultStyle,
  saveExportStyleLocal,
} from './exportStorage';
import {
  deriveExportFlags,
  transitionExportPhase,
  type ExportPhase,
  type ExportPhaseEvent,
} from './exportPhase';
import { emptyTelemetry, type ExportTelemetry } from './exportProgress';

export interface ExportBridge {
  app: any;
  aiBridge: { currentDraft: () => Record<string, any> | undefined };
  applyHistoryMeta: (data: any) => void;
  watchJob: (job: any, kind: 'transcribe' | 'proxy' | 'export') => void;
  toast: (...args: any[]) => void;
}

let bridge: ExportBridge | null = null;

export function registerExportBridge(next: ExportBridge): void {
  bridge = next;
}

function deps(): ExportBridge {
  if (!bridge) throw new Error('export bridge 尚未注册（应由 store.svelte.ts 初始化）');
  return bridge;
}
export const initialExportStyle = readSavedExportStyle();

export const exporter = $state({
  options: null as null | ExportOptionsPayload,
  mode: 'burn' as 'burn' | 'soft' | 'copy',
  track: 'source' as 'source' | 'target' | 'both' | 'none',
  lang: 'zh-Hans',
  resolution: '1080p' as 'source' | '2160p' | '1440p' | '1080p' | '720p' | '480p',
  /** 感知画质档位（Wave 5 的 5 档；旧 small/balanced/high/ultra 由 store 归一）。 */
  preset: 'standard' as ExportPreset,
  /** 码控两态：quality = 恒定质量（默认）；bitrate = 平均码率。 */
  rateControl: 'quality' as ExportRateControl,
  /** 统一画质刻度 0–100（高 = 好）。38 = standard ≈ RF 21.5 ≈ 硬编 CQ 66。 */
  quality: 38,
  /** 平均码率（kbps）；0 = 按档位阶梯自动。 */
  bitrateKbps: 0,
  /** 编码引擎策略：auto = 智能推荐（默认）；hardware / software 强制指定。 */
  engine: 'auto' as ExportEncoderEngine,
  aspect: 'source' as ExportAspect,
  fitMode: 'cover' as ExportFitMode,
  codec: 'h264' as ExportCodec,
  colorSpace: 'auto' as ExportColorSpace,
  performance: 'balanced' as ExportPerformance,
  outDir: '',
  exportSrt: true,
  /** 有章节 / 时刻点标记时是否写进输出容器（默认开启）。 */
  writeChapters: true,
  /** 导出章节时是否一并包含时刻点（默认开启）。 */
  includeChapterPoints: true,
  splitByChapter: false,
  outputName: '', // 输出文件名（E5）；留空 = 默认模板
  fpsMode: 'source', // 帧率策略（E8）
  cfr: false,
  container: 'auto', // 容器（E9）：auto / mp4 / mkv
  audioTrack: 'auto', // 音轨（E9）：auto / all / none / 流序号
  audioCodec: 'auto', // 音频编码（E9）：auto / aac192 / aac128 / none
  /** 处理 / 导出范围（`end <= 0` = 全片）：润色、翻译、导出三处共用同一份。 */
  clip: { start: 0, end: 0, label: '' } as ClipScope,
  /** 烧录样式（仅 mode='burn' 生效）。 */
  style: initialExportStyle.style,
  styles: null as ExportStyleOptions | null,
  stylesLoaded: false,
  styleError: '',
  plan: null as ExportPlan | null,
  planLoading: false,
  planError: '',
  phase: 'idle' as ExportPhase,
  running: false,
  progress: 0,
  speed: '',
  stage: '',
  outS: 0,
  /** 进度卡的附加读数：剩余秒数与拆章批次（后端 extras 透传）。 */
  run: { etaS: null as number | null, batchIndex: 0, batchTotal: 0, batchLabel: '' },
  telemetry: emptyTelemetry() as ExportTelemetry,
  result: null as ExportResult | null,
  error: '',
  jobId: '',
  optionsLoaded: false,
});


export function applyExportPhase(event: ExportPhaseEvent) {
  const next = transitionExportPhase(
    {
      phase: exporter.phase,
      optionsLoaded: exporter.optionsLoaded,
      stylesLoaded: exporter.stylesLoaded,
      hasPlan: exporter.plan !== null,
      error: exporter.error,
    },
    event,
  );
  Object.assign(exporter, deriveExportFlags(next));
}

export function resetExportProgress() {
  Object.assign(exporter, {
    progress: 0,
    outS: 0,
    speed: '',
    run: { etaS: null, batchIndex: 0, batchTotal: 0, batchLabel: '' },
    telemetry: emptyTelemetry(),
  });
}


let exportPlanTimer: number | undefined;
let exportPlanSeq = 0;

export async function loadExportOptions(force = false) {
  if (!deps().app.connected) return;
  if (exporter.optionsLoaded && !force) return;
  applyExportPhase({ type: 'LOAD_META_START' });
  try {
    exporter.options = await api.exportOptions();
    applyExportPhase({ type: 'OPTIONS_LOADED' });
  } catch (err) {
    const msg = (err as Error).message;
    exporter.planError = msg;
    applyExportPhase({ type: 'META_ERROR', error: msg });
  }
}

/** 样式预设与可用字体（字体是否可用必须由后端探测）。 */
export async function loadExportStyles(force = false) {
  if (!deps().app.connected) return;
  if (exporter.stylesLoaded && !force) return;
  applyExportPhase({ type: 'LOAD_META_START' });
  try {
    const data = await api.exportStyles();
    exporter.styles = data;
    exporter.styleError = '';
    applyExportPhase({ type: 'STYLES_LOADED' });
    if (!initialExportStyle.saved && data.default) {
      exporter.style = { ...data.default };
    }
    const font = data.fonts.find((item) => item.key === exporter.style.font);
    if (!font?.available) {
      const fallback = data.fonts.find((item) => item.available);
      if (fallback) exporter.style.font = fallback.key;
    }
    // 样式默认值来自后端（字体可用性 / 预设），让服务端基线也知道当前值，
    // 第一次调字号时 ⌘Z 才能退回正确的起点。
    syncClientState(false);
  } catch (err) {
    const msg = (err as Error).message;
    exporter.styleError = msg;
    applyExportPhase({ type: 'META_ERROR', error: msg });
  }
}

export function saveExportStyle() {
  saveExportStyleLocal(exporter.style);
}

export function applyExportStylePreset(key: string) {
  const preset = exporter.styles?.presets.find((item) => item.key === key);
  if (!preset) return;
  editExportUi(
    'style.preset',
    (_from, to) => `套用样式「${exportStylePresetLabel(to.style.preset, exporter.styles)}」`,
    () => {
      exporter.style = { ...preset.style };
      saveExportStyle();
    },
  );
}

/** 手动微调任意样式字段；不再等同于任何预设。 */
export function updateExportStyle(patch: Partial<SubtitleStylePayload>) {
  const keys = Object.keys(patch) as (keyof SubtitleStylePayload)[];
  editExportUi(
    keys.length === 1 ? `style.${keys[0]}` : 'style.multi',
    (from, to) => describeStyleChange(from.style, to.style, keys, exporter.styles),
    () => {
      exporter.style = { ...exporter.style, ...patch, preset: patch.preset ?? 'custom' };
      saveExportStyle();
    },
  );
}

/** 恢复出厂样式（预设优先，缺省回后端给的 default）。 */
export function resetExportStyle() {
  const next = resolveDefaultStyle(exporter.styles);
  if (!next) return;
  editExportUi('style.reset', () => '恢复默认样式', () => {
    exporter.style = next;
    saveExportStyle();
  });
}

/** 同一根滑杆 / 颜色盘连续输入多久算「一次调整」。 */
const UI_COALESCE_SECONDS = 1.2;

let exportCoalesce: { kind: string; base: ExportUiState; at: number } | null = null;

export function resetExportCoalesce() {
  exportCoalesce = null;
}

export function currentExportUiState(): ExportUiState {
  return {
    mode: exporter.mode,
    track: exporter.track,
    lang: exporter.lang,
    resolution: exporter.resolution,
    preset: exporter.preset,
    rateControl: exporter.rateControl,
    quality: exporter.quality,
    bitrateKbps: exporter.bitrateKbps,
    engine: exporter.engine,
    aspect: exporter.aspect,
    fitMode: exporter.fitMode,
    codec: exporter.codec,
    colorSpace: exporter.colorSpace,
    performance: exporter.performance,
    exportSrt: exporter.exportSrt,
    writeChapters: exporter.writeChapters,
    includeChapterPoints: exporter.includeChapterPoints,
    splitByChapter: exporter.splitByChapter,
    outputName: exporter.outputName,
    fpsMode: exporter.fpsMode,
    cfr: exporter.cfr,
    container: exporter.container,
    audioTrack: exporter.audioTrack,
    audioCodec: exporter.audioCodec,
    outDir: exporter.outDir,
    style: { ...exporter.style },
    clip: { ...exporter.clip },
  };
}

/** 撤销 / 重做 / 历史跳转时恢复导出面板；只写状态，不再压历史。 */
export function applyServerExportUi(raw: Record<string, any> | null | undefined) {
  if (!patchExportFromServer(exporter, raw, deps().app.media?.duration || 0)) return;
  exportCoalesce = null;
  saveExportStyle();
}

/** 静默同步渲染层本地状态（导出设置 / AI 草稿）到服务端，不产生历史步骤。 */
export function syncClientState(record = false, label = "同步工作区状态") {
  if (!deps().app.connected) return;
  void api
    .historyCheckpoint({
      label,
      export_ui: currentExportUiState(),
      ai_draft: deps().aiBridge.currentDraft(),
      record,
    })
    .catch(() => {
      /* 同步失败不影响本地编辑；下一次动作会再带上完整状态 */
    });
}

/** 把一次导出设置改动记进统一历史。请求不阻塞界面；服务端负责合并连续滑动。 */
function checkpointExportUi(label: string, kind: string) {
  void api
    .historyCheckpoint({
      label,
      export_ui: currentExportUiState(),
      ai_draft: deps().aiBridge.currentDraft(),
      coalesce: kind,
    })
    .then(deps().applyHistoryMeta)
    .catch(() => {
      /* 历史提交失败不挡住导出设置本身；下一动会再提交一次完整状态 */
    });
}

/**
 * 执行一次导出设置改动并记入统一历史。
 *
 * `labeler(from, to)` 用改动前后的完整快照生成「这一步做了什么」。同一根滑杆的
 * 连续 `input` 事件会在 1.2 秒内合并成一步，否则拖一次字号会塞进二三十条历史。
 */
export function editExportUi(
  kind: string,
  labeler: (from: ExportUiState, to: ExportUiState) => string,
  mutate: () => void,
) {
  const before = currentExportUiState();
  mutate();
  const after = currentExportUiState();
  // 没有实际变化（例如重复点同一个预设）不压历史
  if (exportUiStatesEqual(before, after)) return;

  const now = Date.now() / 1000;
  if (
    !exportCoalesce ||
    exportCoalesce.kind !== kind ||
    now - exportCoalesce.at > UI_COALESCE_SECONDS
  ) {
    exportCoalesce = { kind, base: before, at: now };
  } else {
    exportCoalesce.at = now;
  }
  checkpointExportUi(labeler(exportCoalesce.base, after), kind);
}

// ---- 导出交付参数（全部走历史，界面不得直接改 exporter.xxx） ----------------

export function setExportMode(mode: ExportUiState['mode']) {
  editExportUi(
    'mode',
    (from, to) => `导出形式 ${exportModeLabel(from.mode)} → ${exportModeLabel(to.mode)}`,
    () => {
      exporter.mode = mode;
    },
  );
}

export function setExportTrack(track: ExportUiState['track']) {
  editExportUi(
    'track',
    (from, to) => `字幕轨 ${exportTrackLabel(from.track)} → ${exportTrackLabel(to.track)}`,
    () => {
      exporter.track = track;
    },
  );
}

export function setExportLang(lang: string) {
  editExportUi(
    'lang',
    (from, to) => `译文语种 ${from.lang} → ${to.lang}`,
    () => {
      exporter.lang = lang;
    },
  );
}

export function setExportResolution(resolution: ExportUiState['resolution']) {
  editExportUi(
    'resolution',
    (from, to) => `分辨率 ${exportResolutionLabel(from.resolution)} → ${exportResolutionLabel(to.resolution)}`,
    () => {
      exporter.resolution = resolution;
      invalidateEstimate();
    },
  );
}

export function setExportChapters(enabled: boolean) {
  editExportUi(
    'chapters',
    (from, to) => `写入章节标记 ${from.writeChapters ? '开' : '关'} → ${to.writeChapters ? '开' : '关'}`,
    () => {
      exporter.writeChapters = enabled;
      scheduleExportPlan(0);
    },
  );
}

export function setExportChapterPoints(enabled: boolean) {
  editExportUi(
    'chapterPoints',
    (from, to) =>
      `包含时刻点 ${from.includeChapterPoints ? '开' : '关'} → ${to.includeChapterPoints ? '开' : '关'}`,
    () => {
      exporter.includeChapterPoints = enabled;
      scheduleExportPlan(0);
    },
  );
}

export function setExportSplitByChapter(enabled: boolean) {
  editExportUi(
    'splitByChapter',
    (from, to) => `按章拆分 ${from.splitByChapter ? '开' : '关'} → ${to.splitByChapter ? '开' : '关'}`,
    () => {
      exporter.splitByChapter = enabled;
    },
  );
}

/**
 * 处理 / 导出范围（全片 / 章节区间 / 自定义）。**润色、翻译、导出共用这一份**，
 * 所以它进统一历史：⌘Z 会把三处的范围一起退回上一步。
 */
export function setExportClip(scope: ClipScope) {
  const next = isFullClip(scope) ? { start: 0, end: 0, label: '' } : normalizeClip(scope, deps().app.media?.duration || 0);
  editExportUi(
    'clip',
    (from, to) => `处理范围 ${clipCaption(from.clip)} → ${clipCaption(to.clip)}`,
    () => {
      exporter.clip = next;
    },
  );
  // 范围变了，规格卡 / 时长 / 章节表 / 主按钮文案都要跟着重算：这里显式刷新，
  // 不依赖页面 `$effect`（导出页可能还没挂载完，或同一帧里连改两次）。
  scheduleExportPlan(0);
}

export function syncExportClipSilent(scope: ClipScope) {
  exporter.clip = isFullClip(scope) ? { start: 0, end: 0, label: '' } : normalizeClip(scope, deps().app.media?.duration || 0);
  void syncClientState(false);
}

export function setExportSrt(enabled: boolean) {
  editExportUi(
    'exportSrt',
    (from, to) => `同时导出 SRT ${from.exportSrt ? '开' : '关'} → ${to.exportSrt ? '开' : '关'}`,
    () => {
      exporter.exportSrt = enabled;
    },
  );
}

export function setExportOutDir(path: string) {
  editExportUi(
    'outDir',
    (from, to) => `导出位置 ${shortPath(from.outDir)} → ${shortPath(to.outDir)}`,
    () => {
      exporter.outDir = path;
    },
  );
}

export function setExportAspect(aspect: ExportAspect) {
  editExportUi(
    'aspect',
    (from, to) => `画幅比例 ${exportAspectLabel(from.aspect)} → ${exportAspectLabel(to.aspect)}`,
    () => {
      exporter.aspect = aspect;
    },
  );
}

export function setExportFitMode(fitMode: ExportFitMode) {
  editExportUi(
    'fitMode',
    (from, to) => `构图填充 ${exportFitModeLabel(from.fitMode)} → ${exportFitModeLabel(to.fitMode)}`,
    () => {
      exporter.fitMode = fitMode;
    },
  );
}

export function setExportColorSpace(colorSpace: ExportColorSpace) {
  editExportUi(
    'colorSpace',
    (from, to) => `色彩空间 ${exportColorSpaceLabel(from.colorSpace)} → ${exportColorSpaceLabel(to.colorSpace)}`,
    () => {
      exporter.colorSpace = colorSpace;
    },
  );
}

export function scheduleExportPlan(delay = 220) {
  clearTimeout(exportPlanTimer);
  exportPlanTimer = window.setTimeout(() => {
    void refreshExportPlan();
  }, delay);
}

export async function refreshExportPlan() {
  if (!deps().app.connected || !deps().app.media) return;
  const seq = ++exportPlanSeq;
  applyExportPhase({ type: 'PLAN_START' });
  exporter.planError = '';
  try {
    const res = await api.exportPlan(buildExportJobPayload(deps().app.media.id, currentExportUiState()));
    if (seq !== exportPlanSeq) return;
    exporter.plan = res.plan;
    if (!exporter.outDir) exporter.outDir = res.out_dir;
    applyExportPhase({ type: 'PLAN_OK' });
  } catch (err) {
    if (seq !== exportPlanSeq) return;
    const msg = (err as Error).message;
    exporter.plan = null;
    exporter.planError = msg;
    applyExportPhase({ type: 'PLAN_ERROR', error: msg });
  }
}

export function resetExportPanel(options: { record?: boolean; keepOutDir?: boolean } = {}) {
  const previousOutDir = exporter.outDir;
  const restore = () => {
    clearTimeout(exportPlanTimer);
    // 一条赋值（原四条）：腾出的行数给 E8 的帧率状态，预算只许变短。
    Object.assign(exporter, { plan: null, result: null, error: '', stage: '' });
    resetExportProgress();
    exporter.jobId = '';
    applyExportPhase({ type: 'RESET' });
    Object.assign(exporter, {
      outDir: options.keepOutDir ? previousOutDir : '',
      track: 'source', mode: 'burn', fpsMode: 'source', cfr: false,
      container: 'auto', audioTrack: 'auto', audioCodec: 'auto',
    });
    invalidateEstimate();
    Object.assign(exporter, {
      resolution: '1080p', preset: 'standard', rateControl: 'quality', quality: 38,
      bitrateKbps: 0, engine: 'auto', aspect: 'source', fitMode: 'cover',
      codec: 'h264', colorSpace: 'auto', performance: 'balanced',
    });
    exporter.exportSrt = true;
    exporter.writeChapters = true;
    exporter.includeChapterPoints = true;
    Object.assign(exporter, { clip: { start: 0, end: 0, label: '' }, style: { ...DEFAULT_EXPORT_STYLE } });
  };
  if (!options.record) {
    restore();
    return;
  }
  // 「再导一份」会清掉面板上的全部设置：这本身也该能撤回
  editExportUi('panel.reset', () => '重置导出设置', restore);
}

export async function startExport() {
  if (!deps().app.media) {
    deps().toast('请先导入媒体', 'warn');
    return;
  }
  if (exporter.running) return;
  if (exporter.track !== 'none') {
    if (!deps().app.cues.length) {
      deps().toast('当前没有字幕可导出', 'warn');
      return;
    }
    if (exporter.track !== 'source' && !deps().app.translations[exporter.lang]?.texts.length) {
      deps().toast(`还没有 ${exporter.lang} 译文；先在翻译页生成并应用`, 'warn');
      return;
    }
  }
  Object.assign(exporter, { error: '', result: null, jobId: '' });
  applyExportPhase({ type: 'EXPORT_START' });
  resetExportProgress();
  exporter.stage = '正在创建导出任务…';
  try {
    const job = await api.createExport(buildExportJobPayload(deps().app.media.id, currentExportUiState()));
    exporter.jobId = job.id;
    deps().watchJob(job, 'export');
  } catch (err) {
    const msg = (err as Error).message;
    exporter.error = msg;
    applyExportPhase({ type: 'EXPORT_ERROR', error: msg });
    deps().toast(`导出失败：${msg}`, 'error');
  }
}

export async function cancelExport() {
  if (!exporter.jobId) return;
  if (exporter.stage === '正在停止导出…') return;
  try {
    await api.cancelJob(exporter.jobId);
    exporter.stage = '正在停止导出…';
    deps().toast('已发送取消指令，正在停止 ffmpeg', 'warn');
  } catch (err) {
    deps().toast((err as Error).message, 'error');
  }
}
