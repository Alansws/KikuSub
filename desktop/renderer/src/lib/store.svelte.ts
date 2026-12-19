/**
 * 应用状态与动作。
 *
 * 放在 `.svelte.ts` 里用 runes，组件只负责渲染 —— 这样「握手 → 载入 → 转写 → 报告」
 * 这条链路只有一份实现，不会散落在各个组件里。
 */

import {
  api,
  logEvent,
  setEndpoint,
  type AppSettings,
  type Cue,
  type CueHistoryItem,
  type CueSnapshot,
  type EngineInfo,
  type ExportResult,
  type DraftInfo,
  type JobSnapshot,
  type MediaInfo,
  type ParamSpec,
  type ReportData,
  type ReviewBookmark,
  type ReviewSource,
  type SettingsPayload,
  type TrackMode,
  type TranslationTrack,
  type UncertainFlag,
  type CueExportOptions,
} from './api';
import { aiBridge } from './aiBridge';
import { vocalSeparation } from './vocalSeparation.svelte';
import { vocalSeparationFields } from './transcribeDefaults';
import { applyRebasedBases } from './translationBase';
import { cleanToastText, createToast, toastClearTimer, toastSetTimer } from './toast';
import { escapeRe } from './findMatches';
import { applyJobProgress } from './dockTask';
import { clampSelectedIndex } from './selection';
import {
  exporter,
  resetExportProgress,
  resetExportCoalesce,
  loadExportOptions,
  loadExportStyles,
  saveExportStyle,
  applyExportStylePreset,
  updateExportStyle,
  resetExportStyle,
  currentExportUiState,
  applyServerExportUi,
  syncClientState,
  editExportUi,
  setExportMode,
  setExportTrack,
  setExportLang,
  setExportResolution,
  setExportChapters,
  setExportSplitByChapter,
  setExportClip,
  syncExportClipSilent,
  setExportSrt,
  setExportOutDir,
  setExportAspect,
  setExportFitMode,
  setExportColorSpace,
  scheduleExportPlan,
  refreshExportPlan,
  resetExportPanel,
  startExport,
  cancelExport,
  applyExportPhase,
  registerExportBridge,
} from './exportStore.svelte';
export {
  exporter,
  loadExportOptions,
  loadExportStyles,
  saveExportStyle,
  applyExportStylePreset,
  updateExportStyle,
  resetExportStyle,
  currentExportUiState,
  syncClientState,
  editExportUi,
  setExportMode,
  setExportTrack,
  setExportLang,
  setExportResolution,
  setExportChapters,
  setExportSplitByChapter,
  setExportClip,
  syncExportClipSilent,
  setExportSrt,
  setExportOutDir,
  setExportAspect,
  setExportFitMode,
  setExportColorSpace,
  scheduleExportPlan,
  refreshExportPlan,
  resetExportPanel,
  startExport,
  cancelExport,
};
import {
  tts,
  stopTts,
  ttsVoice,
  cloneEngineReady,
  loadTtsVoices,
  setTtsVoiceId,
  setTtsDefaultKind,
  setTtsDefaultVoiceId,
  setTtsSpeed,
  speakCue,
  previewTtsVoice,
  speakTextTagged,
  downloadTtsModel,
  uploadTtsVoice,
  uploadTtsVoices,
  extractTtsVoiceFromCue,
  renameTtsVoice,
  updateTtsRefText,
  deleteTtsVoice,
  registerTtsBridge,
} from './ttsStore.svelte';
export {
  tts,
  stopTts,
  ttsVoice,
  cloneEngineReady,
  loadTtsVoices,
  setTtsVoiceId,
  setTtsDefaultKind,
  setTtsDefaultVoiceId,
  setTtsSpeed,
  speakCue,
  previewTtsVoice,
  speakTextTagged,
  downloadTtsModel,
  uploadTtsVoice,
  uploadTtsVoices,
  extractTtsVoiceFromCue,
  renameTtsVoice,
  updateTtsRefText,
  deleteTtsVoice,
};
import {
  loadTranslations, setTrackMode, setTrackLang, translationAt, isTranslationStale,
  translationPendingCounts, undoTranslation, deleteTranslation, updateTranslation,
  registerTranslationsBridge,
} from './translations.svelte';
export { loadTranslations, setTrackMode, setTrackLang, translationAt, isTranslationStale, translationPendingCounts, undoTranslation, deleteTranslation, updateTranslation };
import { leaveView, recordViewVisit } from './viewHistory.svelte';
import * as styleBridge from './styleBridge.svelte';
import { describeRestoreReport, makeOfflineRecord } from './sessionResume';
import type { SliceRequest } from './transcribeSlice';
import {
  dualSelectionError,
  type TranscribeOptions,
} from './transcribeOptions';
import {
  beginDownload,
  failedDownload,
  reduceDownload,
  type DownloadProgress,
} from './downloadState';
import { cuesWithIds, type ReplaceAllCue } from './replaceAllCues';
export type { ExportUiState } from './exportHelpers';
import { optimisticTranscribeJob, rangeDoneText } from './transcribeJob';
import type { ThemeId } from './themes';
import { changedParamValues, mergeParamValues, readSavedTuning } from './tuning';
import { applyProgressEvent, telemetryOf, terminalPatch } from './exportProgress';
import { markExplicitJump } from './reviewViewport';
import { isSubtitlePath, pickSubtitleStartDir, pickVideoExportDir } from './mediaPath';
import {
  LAST_MEDIA_KEY,
  readLastMedia,
  readMediaTrackPref,
  rememberLastMedia,
  rememberLastSubtitle,
  resolveRestoredTrack,
  savedLastSubtitle,
  writeMediaTrackPref,
} from './mediaTrackPrefs';

export type View =
  | 'import'
  | 'transcribe'
  | 'review'
  | 'dual'
  | 'polish'
  | 'reshape'
  | 'translate'
  | 'prompts'
  | 'export'
  | 'report'
  | 'settings' | 'lexicon' | 'style' | 'glossary';

export interface AppConfig {
  version: string;
  device: string; total_ram_gb?: number;
  models_dir: string;
  output_dir: string;
  export_dir: string;
  video_export_dir?: string;
  settings_path?: string;
  formats: string[];
  engines: EngineInfo[];
  settings?: AppSettings;
}

export const app = $state({
  // 连接
  connected: false,
  connecting: true,
  sidecarPid: 0,
  /** 主进程已开始退出：此后的内核断开是收尾，不是崩溃重启。 */
  quitting: false,

  // 界面
  view: 'import' as View,
  /** 解析后的外观（写进 `html[data-theme]`）：只有 'light' / 'dark'。 */
  theme: 'light' as ThemeId,
  inspectorOpen: true,
  /** 右侧检查器当前页签：当前条目 / 质检待核。 */
  inspectorTab: 'cue' as 'cue' | 'qa' | 'chapters',
  /** 紧凑模式（≤900px CSS 视口）：检查器是抽屉，切页/换片时默认收起。 */
  compact: false,
  /** 当前识别引擎；工具栏切换时同步，核对台局部重转与质检补录都读它。 */
  engine: 'whisper',
  /** 质检「补录」正在等哪一条：局部转写完成后自动把它标为 filled。 */
  qaFillId: '' as string,

  // 数据
  config: null as AppConfig | null,
  settings: null as AppSettings | null,
  media: null as MediaInfo | null,
  /** 上次工程打不开（盘拔出 / NAS 掉线）：不删记录，导入页给「离线」卡片（K-1 §3.2-5）。 */
  lastSessionOffline: null as { path: string; at: number } | null,
  cues: [] as Cue[],
  /** 每次服务端字幕快照落地都自增：检查器据此刷新编辑框（撤销后不会停在旧文本）。 */
  cuesRevision: 0,
  /** 译文轨每次重新加载都自增：检查器据此刷新译文编辑框。 */
  translationsRevision: 0,
  /**
   * 当前核对表的来源。`import` / `draft` 时右侧检查器不能再用最近一次转写的
   * 质检与参数——那份报告对应的是另一版字幕。
   */
  reviewSource: null as ReviewSource | null,
  canUndo: false,
  canRedo: false,
  /** 下一步 ⌘Z / ⇧⌘Z 会做什么（服务端历史标签，用于按钮提示）。 */
  undoLabel: '',
  redoLabel: '',
  /** 服务端「下一步撤销/重做」那一步的记录时间（显示用）。 */
  undoAt: 0,
  redoAt: 0,
  /** 核对台显示哪条轨：原文 / 译文 / 双语（双语 = 每行两行文字） */
  track: ((typeof localStorage !== 'undefined' && localStorage.getItem('kikusub.track')) ||
    'source') as TrackMode,
  trackLang: ((typeof localStorage !== 'undefined' && localStorage.getItem('kikusub.trackLang')) ||
    'zh-Hans') as string,
  /** lang -> 译文轨（含 stale 下标） */
  translations: {} as Record<string, TranslationTrack>,
  report: null as ReportData | null,
  /** 校对断点（全片唯一的水位线）。随每次字幕快照一起回滚，⌘Z 能退回上一处。 */
  bookmark: null as ReviewBookmark | null,
  /** 疑难句标记（人工「待回听 / 低把握」）。随 50 步历史一起回滚。 */
  uncertain: [] as UncertainFlag[],
  /** 最近一次转写自动落盘的字幕路径；转写页/详情页据此提供「打开导出文件夹」。 */
  lastSavedPath: '' as string,
  /** 最近一次从核对台导出的交付文件；侧栏与详情页共用。 */
  lastExportPath: '' as string,

  // 任务
  job: null as JobSnapshot | null,
  jobKind: '' as '' | 'transcribe' | 'proxy' | 'export',
  /** 本次转写的意图：整片还是某个区间，决定完成后的落点与提示。 */
  jobMeta: null as null | {
    scope: 'full' | 'range';
    apply: 'replace' | 'append' | 'replace_range';
    /** 谁发起的：转写页的区间任务完成后跳核对台，核对台的原地修正停在原处。 */
    origin: 'transcribe' | 'review';
    start: number;
    end: number;
    label: string;
  },

  /** 从核对台「同步到转写页」带过去的区间；nonce 变一次，转写页就填一次。 */
  slice: null as null | SliceRequest,

  // 提示
  toast: '',
  toastKind: 'info' as 'info' | 'warn' | 'error',
  /** toast 上的可选动作按钮（例如「在访达中显示」）。空 = 纯文字提示。 */
  toastAction: null as null | { label: string; run: () => void },
  busy: false,
});

/** 播放状态。核对屏与检查器共享：播放头位置、是否在播、当前选中行。 */
export const play = $state({
  time: 0,
  playing: false,
  /** 正在播但还没解出画面（`readyState < 2`）：只用于舞台角标/日志，不新增第二个播放按钮。 */
  stalled: false,
  selected: 0,
  duration: 0,
  /** 每次「请求跳到某处」自增，核对屏据此真正设置 video.currentTime。 */
  seekNonce: 0,
  /** 请求把波形视窗聚焦到某个区间（质检定位 / 选区聚焦）。 */
  focus: null as { start: number; end: number; nonce: number } | null,
  /** 只播一段（选中句 / 组合区），到 end 自动停。 */
  stopAt: 0,
  /** 跳转后是否立即播放（试听）。由核对屏消费后复位。 */
  playAfterSeek: false,
  /**
   * 「强制把某条字幕滚进视窗」的序号。转写选区完成后新句可能就在原下标上，
   * 只改 selected 会被 lastRevealed 的去重挡掉，必须靠这个非零变化强制同步。
   */
  selectNonce: 0,
  /** 请求右侧检查器把光标放进「当前条目」文本框（右键新建空字幕用）。 */
  editNonce: 0,
});

/** 跳到某个时间点。所有「定位」入口都走这里，视频与播放头才不会各走各的。 */
export function seekTo(time: number, opts: { stopAt?: number; play?: boolean } = {}) {
  play.time = Math.max(0, time);
  play.stopAt = opts.stopAt ?? 0;
  play.playAfterSeek = Boolean(opts.play);
  play.seekNonce += 1;
}

/** 聚焦并框选一个时间区间（不自动播放）。 */
export function focusRange(start: number, end: number) {
  const s = Math.max(0, Math.min(start, end));
  const e = Math.max(s + 0.05, Math.max(start, end));
  // 双引擎复核 / 质检面板 / 报告页点时间码 = 显式跳转：核对台的「上次现场」
  // 恢复必须让位，否则会被旧位置盖掉（lib/reviewViewport.ts 的 takeExplicitJump）。
  markExplicitJump(app.media?.path ?? '');
  play.focus = { start: s, end: e, nonce: (play.focus?.nonce ?? 0) + 1 };
  seekTo(s);
}

/** 试听某一句：从 start 播到 end。 */
export function previewRange(start: number, end: number) {
  seekTo(start + 0.02, { stopAt: end, play: true });
}

export function applyHistoryMeta(data: CueSnapshot) {
  app.canUndo = data.can_undo;
  app.canRedo = data.can_redo;
  if (data.undo_label !== undefined) app.undoLabel = data.undo_label;
  if (data.redo_label !== undefined) app.redoLabel = data.redo_label;
  if (data.undo_at !== undefined) app.undoAt = data.undo_at;
  if (data.redo_at !== undefined) app.redoAt = data.redo_at;
  if (cueHistory.open) void loadCueHistory();
}

/** 把服务端返回的字幕快照统一写回状态（含撤销/重做按钮的说明）。 */
export function applyCueSnapshot(data: CueSnapshot, opts: { applyClientState?: boolean } = {}) {
  app.cues = data.cues;
  app.cuesRevision += 1;
  // 只动句读的改动：服务端已对齐译文 base，本地就地跟着改（不 bump revision）。
  applyRebasedBases(app.translations, app.cues, data.rebased);
  app.canUndo = data.can_undo;
  app.canRedo = data.can_redo;
  // 来源与字幕一起回滚：导入字幕 / 撤销 / 历史跳转都会带新的来源。
  if (data.review_source !== undefined) app.reviewSource = data.review_source;
  // 断点跟字幕 / 译文 / 质检同一条时间线：撤销一次编辑时它也要跟着回去。
  if (data.bookmark !== undefined) app.bookmark = data.bookmark ?? null;
  // 疑难标记与 cues 同一条时间线：撤销 / 导入 / 切割都会带着新的一份回来。
  if (data.uncertain !== undefined) app.uncertain = data.uncertain ?? [];
  // 不是每个接口都返回标签（例如旧版 QA 响应）：缺省时保留上一次的值，
  // 不要用空串把工具栏提示抹掉。
  if (data.undo_label !== undefined) app.undoLabel = data.undo_label;
  if (data.redo_label !== undefined) app.redoLabel = data.redo_label;
  if (data.undo_at !== undefined) app.undoAt = data.undo_at;
  if (data.redo_at !== undefined) app.redoAt = data.redo_at;
  // 只有撤销 / 重做 / 历史跳转的回包带本地状态；普通编辑不能用稍旧的快照
  // 覆盖用户刚在导出面板 / 润色页改好的值。
  if (opts.applyClientState) {
    if (data.export_ui) applyServerExportUi(data.export_ui);
    if (data.ai_draft) aiBridge.applyDraft(data.ai_draft);
  }
  if (cueHistory.open) void loadCueHistory();
}

/**
 * 定位到某一条字幕，并强制表格滚过去。
 *
 * 只设 `play.selected` 不够：`lastRevealed` 会认为「还是这一句」而跳过滚动，
 * 局部转写完成后正是这种情况（新句落在同一个下标上）。
 */
export function jumpToCue(index: number, opts: { seek?: boolean } = {}) {
  const cue = app.cues[index];
  if (!cue) return;
  play.selected = index;
  if (opts.seek !== false) seekTo(cue.start + 0.02);
  play.selectNonce += 1;
}


/** 50 步可回溯历史列表（工具栏下拉用）。 */
export const cueHistory = $state({
  open: false,
  items: [] as CueHistoryItem[],
  cursor: -1,
  loading: false,
  error: '',
});

export async function loadCueHistory() {
  if (!app.connected) return;
  cueHistory.loading = true;
  cueHistory.error = '';
  try {
    const data = await api.getCueHistory();
    cueHistory.items = data.items;
    cueHistory.cursor = data.cursor;
    app.canUndo = data.can_undo;
    app.canRedo = data.can_redo;
    app.undoLabel = data.undo_label;
    app.redoLabel = data.redo_label;
    app.undoAt = data.undo_at;
    app.redoAt = data.redo_at;
  } catch (err) {
    cueHistory.error = (err as Error).message;
  } finally {
    cueHistory.loading = false;
  }
}

export async function toggleCueHistory(open?: boolean) {
  const next = open ?? !cueHistory.open;
  cueHistory.open = next;
  if (next) await loadCueHistory();
}

/** 点历史里的任意一步，直接回到那个状态。 */
export async function jumpCueHistory(index: number) {
  resetExportCoalesce();
  try {
    const data = await api.jumpCueHistory(index);
    applyCueSnapshot(data, { applyClientState: true });
    await loadTranslations();
    // 历史里可能从「导入字幕」跳回「转写结果」：质检队列的可用性跟着来源变。
    await refreshQa();
    scheduleDraftSave();
    play.selected = clampSelectedIndex(play.selected, app.cues.length);
    // 时间线里条数可能变了：强制表格滚到当前选中行，别让它停在旧位置
    play.selectNonce += 1;
    toast(`已回到：${data.label}`);
  } catch (err) {
    toast((err as Error).message, 'error');
  }
}

/**
 * 查找与替换的界面状态。匹配计算放在 ReviewView（它要按原文渲染高亮），
 * 批量替换放这里（一次整表提交，只压一步历史）。
 */
export const findState = $state({
  open: false,
  query: '',
  replacement: '',
  caseSensitive: false,
  /** 当前匹配在 matches 数组里的位置 */
  pos: 0,
  /** 每按一次 ⌘F 自增：已经打开时也能把焦点拉回查找框 */
  focusNonce: 0,
});

export function openFind() {
  if (app.view !== 'review') setView('review');
  findState.open = true;
  findState.focusNonce += 1;
}

export function closeFind() {
  findState.open = false;
  findState.pos = 0;
}

/**
 * 只替换某一条里的**当前**匹配。
 *
 * `at` 是 ReviewView 算出来的匹配起点；没有它时退回替换该条的第一处。
 * 一条字幕里出现两次同样的词时，按位置替换才不会总是改第一处。
 */
export async function replaceInCue(
  index: number,
  query: string,
  replacement: string,
  caseSensitive: boolean,
  at = -1,
): Promise<boolean> {
  const cue = app.cues[index];
  if (!cue || !query) return false;
  let text: string;
  if (at >= 0 && at + query.length <= cue.text.length) {
    const hitText = cue.text.slice(at, at + query.length);
    if (caseSensitive ? hitText !== query : hitText.toLowerCase() !== query.toLowerCase()) {
      return false;
    }
    text = cue.text.slice(0, at) + replacement + cue.text.slice(at + query.length);
  } else {
    const pattern = new RegExp(escapeRe(query), caseSensitive ? '' : 'i');
    if (!pattern.test(cue.text)) return false;
    // 用函数替换：替换文本里的 $& / $1 不能被当成正则替换模式
    text = cue.text.replace(pattern, () => replacement);
  }
  try {
    const data = await api.patchCue(index, { text });
    applyCueSnapshot(data);
    scheduleDraftSave();
    return true;
  } catch (err) {
    toast((err as Error).message, 'error');
    return false;
  }
}

/** 把服务端返回的单条 / 整轨译文写回当前语种。 */
function applyTranslationTrack(track: TranslationTrack) {
  app.translations = { ...app.translations, [track.lang]: track };
  app.translationsRevision += 1;
  // 每次写译文都会在服务端压一步统一历史；刷新撤销按钮的标签。
  void loadCueHistory();
}

/** 当前语种下第 i 条译文（不受「原文 / 译文 / 双语」显示模式影响，查找用）。 */
export function translationTextAt(index: number): string {
  return app.translations[app.trackLang]?.texts[index] ?? '';
}

/**
 * 替换某一条译文里的**当前**匹配（核对台「译文 / 双语」下的查找替换）。
 *
 * 与原文替换分开：译文不写进 review_cues，改的是 `translations[lang].texts`；
 * `at` 用于一条译文里出现多次同一词时只替换当前那一处。
 */
export async function replaceInTranslation(
  index: number,
  query: string,
  replacement: string,
  caseSensitive: boolean,
  at = -1,
): Promise<boolean> {
  const lang = app.trackLang;
  const track = app.translations[lang];
  const text = track?.texts[index] ?? '';
  if (!track || !query) return false;
  let nextText: string;
  if (at >= 0 && at + query.length <= text.length) {
    const hitText = text.slice(at, at + query.length);
    if (caseSensitive ? hitText !== query : hitText.toLowerCase() !== query.toLowerCase()) {
      return false;
    }
    nextText = text.slice(0, at) + replacement + text.slice(at + query.length);
  } else {
    const pattern = new RegExp(escapeRe(query), caseSensitive ? '' : 'i');
    if (!pattern.test(text)) return false;
    nextText = text.replace(pattern, () => replacement);
  }
  try {
    applyTranslationTrack(await api.patchTranslation(lang, index, nextText));
    scheduleDraftSave();
    return true;
  } catch (err) {
    toast((err as Error).message, 'error');
    return false;
  }
}

/**
 * 双语「全部批量替换」：原文与译文一次提交。
 *
 * 拆成两次请求时，双语模式下一次「全部替换」会压两步历史，用户要按两次 ⌘Z
 * 才退干净；这里把两份完整数组交给 `/api/cues/replace-all`，服务端只记一步。
 *
 * `skip` 是查找栏「本轮已跳过」的命中（键为 `cue:track:start`）。给了它以后
 * 只替换未跳过的命中——用户明确标了「这一轮不动它」的字符必须原样保留。
 */
export async function replaceAllInTracks(
  query: string,
  replacement: string,
  caseSensitive: boolean,
  tracks: ('source' | 'target')[],
  skip?: Set<string>,
): Promise<{ source: number; target: number }> {
  const empty = { source: 0, target: 0 };
  if (!query) return empty;
  const pattern = () => new RegExp(escapeRe(query), caseSensitive ? 'g' : 'gi');
  /** 正则 replacer 的倒数第二个参数是本次命中的起点（无捕获组时就是第 2 个）。 */
  const matchStart = (args: unknown[]) => Number(args[args.length - 2]);
  let sourceCount = 0;
  let nextCues: ReplaceAllCue[] | undefined;
  if (tracks.includes('source')) {
    const texts = app.cues.map((cue, index) =>
      cue.text.replace(pattern(), (match, ...args) => {
        if (skip?.has(`${index}:source:${matchStart(args)}`)) return match;
        sourceCount += 1;
        return replacement;
      }),
    );
    nextCues = sourceCount ? cuesWithIds(app.cues, texts) : undefined;  // id 必传，见 replaceAllCues.ts
  }
  let targetCount = 0;
  let nextTexts: string[] | undefined;
  const lang = app.trackLang;
  const track = app.translations[lang];
  if (track && tracks.includes('target')) {
    nextTexts = track.texts.map((text, index) =>
      text.replace(pattern(), (match, ...args) => {
        if (skip?.has(`${index}:target:${matchStart(args)}`)) return match;
        targetCount += 1;
        return replacement;
      }),
    );
    if (!targetCount) nextTexts = undefined;
  }
  if (!sourceCount && !targetCount) return empty;
  const total = sourceCount + targetCount;
  try {
    const data = await api.replaceAll({
      label: `查找替换（${total} 处）`,
      cues: nextCues,
      lang: nextTexts ? lang : '',
      texts: nextTexts,
    });
    applyCueSnapshot(data);
    await loadTranslations();
    void loadCueHistory();
    scheduleDraftSave();
    return { source: sourceCount, target: targetCount };
  } catch (err) {
    toast((err as Error).message, 'error');
    return empty;
  }
}

// 「添加空字幕」的动作搬到了独立文件（落点判定 + 请求 + 焦点），这里只再导出，
// 既有调用方（App.svelte 的 ⌘↩、右键菜单）不必改 import 路径。


// TTS 状态与动作在 `lib/ttsStore.svelte.ts`，这里统一再导出。

/** 调参状态：schema 来自 /api/params，values 按引擎分开存并落 localStorage。 */
export const tuning = $state({
  schema: null as { key: string; groups: { group: string; params: ParamSpec[] }[]; defaults: Record<string, number | boolean | string> }[] | null,
  values: {} as Record<string, Record<string, number | boolean | string>>,
  presets: [] as { name: string; engine: string | null }[],
  activePreset: '',
  activePresetEngine: '', // 属于哪个引擎；切引擎时清掉，避免拿 A 的预设删 B
  loading: false,
});

/** 设置页 / 引擎配置。 */
export const settings = $state({
  data: null as SettingsPayload | null,
  loading: false,
  error: '',
  download: null as DownloadProgress | null,
});

/** 成片导出面板状态。 */

/** 清空进度相关字段（续跑 / 重置 / 新建任务三处共用，别各写一遍）。 */
/** 质检队列（浮标面板用）。 */
export const qa = $state({
  open: false,
  /** false = 停靠在右侧检查器「质检待核」页签；true = 独立浮窗。 */
  floating:
    typeof localStorage !== 'undefined' && localStorage.getItem('kikusub.qaFloating') === '1',
  payload: null as Record<string, any> | null,
  loading: false,
});

/**
 * 核对工作草稿（临时全量保存）。
 *
 * 与「导出」是两件事：草稿写在运行数据目录的 `{stem}.autosave_draft.srt`，
 * 只在核对期间防丢；导出写的是设置里的交付目录。编辑后会自动暂存，按钮只是
 * 让用户不等待防抖、立刻把当前全量写盘并得到确认。
 */
export const reviewDraft = $state({
  exists: false,
  path: '',
  count: 0,
  saved_at: 0,
  saving: false,
  restoring: false,
});

// 核对草稿的防抖/串行写入状态（saveDraft / scheduleDraftSave 共用）
let draftTimer: number | undefined;
let draftInFlight: Promise<void> | null = null;
let draftAgain = false;
// 读取草稿状态的请求序号：避免较早发出的 GET 在保存完成之后才回来，把新状态盖掉
let draftInfoSeq = 0;

// 提示状态机、计时器适配与文案净化都在 `lib/toast.ts`。
const toastCtl = createToast(app, toastSetTimer, toastClearTimer, cleanToastText);

/** 一条一次性提示；`action` = 可选按钮（「在访达中显示」这类一次性动作）。 */
export const toast = (
  message: string,
  kind: 'info' | 'warn' | 'error' = 'info',
  action: { label: string; run: () => void } | null = null,
) => toastCtl.show(message, kind, action);

/** 点了 toast 上的动作按钮：先执行动作，再立刻收掉提示。 */
export const runToastAction = () => toastCtl.runAction();

// ---------------------------------------------------------------------------
// 启动
// ---------------------------------------------------------------------------

export async function boot(port: number, token: string) {
  setEndpoint(port, token);
  app.connecting = true;
  try {
    app.config = await api.config();
    app.settings = app.config.settings ?? null;
    app.connected = true;
    logEvent('info', 'app-boot', `version=${app.config.version} device=${app.config.device}`, {
      engines: app.config.engines.map((e) => `${e.key}:${e.enabled ? 'on' : 'off'}:${e.installed ? 'ready' : 'missing'}`),
      settings: app.config.settings,
    });
    await loadTuning();
    void loadExportOptions();
    void loadExportStyles();
    // 设备探测在 sidecar 的后台预热线程里；先让界面出来，再补一次配置
    scheduleDeviceRefresh();
    // 外观已在 main.ts 挂载前应用（lib/appearanceState.svelte.ts），这里不再重算
    // 双击文件/拖到 Dock 启动时，open-file 可能早于内核就绪；这里补做导入。
    const pending = pendingMediaPath;
    pendingMediaPath = '';
    if (pending) await openMedia(pending);
  } catch (err) {
    app.connected = false;
    toast(`连接内核失败：${(err as Error).message}`, 'error');
  } finally {
    app.connecting = false;
  }
}

let deviceTimer: number | undefined;
let deviceTries = 0;

function scheduleDeviceRefresh() {
  clearTimeout(deviceTimer);
  deviceTries = 0;
  const tick = async () => {
    deviceTries += 1;
    if (!app.connected) return;
    if (app.config?.device === 'unknown' && deviceTries <= 6) {
      await refreshConfig().catch(() => {});
      deviceTimer = window.setTimeout(tick, 1500);
    }
  };
  deviceTimer = window.setTimeout(tick, 1500);
}

/** 重新拉取 /api/config：设备名、引擎启用状态、最近设置都以服务端为准。 */
export async function refreshConfig() {
  try {
    app.config = await api.config();
    app.settings = app.config.settings ?? app.settings;
  } catch (err) {
    logEvent('warn', 'config-refresh', String(err));
  }
}

/** 主进程开始退出：随后到来的 `sidecar:down` 是收尾不是崩溃，别弹重启遮罩。 */
export function markQuitting() {
  app.quitting = true;
}

export function markSidecarDown() {
  if (app.quitting) {
    // 用户已经要退出了：不显示重启遮罩，不清会话，也不弹“内核已断开”toast。
    app.connected = false;
    app.connecting = false;
    return;
  }
  const wasConnected = app.connected;
  app.connected = false;
  // 已连上过 → 显示“正在重启”，等下一次 ready；从未连上 → 直接显示“内核未连接”，
  // 避免启动就失败时一直转圈。
  app.connecting = wasConnected;
  // sidecar 的 SessionStore 是进程内的：内核一重启，媒体绑定、字幕表与撤回栈
  // 就全没了。继续显示旧界面只会让后续操作对着空会话报错，所以这里同步清空。
  const hadSession = Boolean(app.media || app.cues.length);
  app.media = null;
  app.cues = [];
  app.reviewSource = null;
  app.canUndo = false;
  app.canRedo = false;
  app.undoLabel = '';
  app.redoLabel = '';
  cueHistory.items = [];
  cueHistory.cursor = -1;
  cueHistory.open = false;
  findState.open = false;
  findState.query = '';
  findState.replacement = '';
  stopTts();
  app.report = null;
  app.lastSavedPath = '';
  app.lastExportPath = '';
  app.job = null;
  app.jobMeta = null;
  app.jobKind = '';
  app.qaFillId = '';
  // 导出任务跟着 sidecar 一起没了：不能让进度条永远停在某个百分比。
  if (exporter.running) {
    exporter.error = '内核已重启，导出已中断';
    exporter.stage = '导出已中断';
    applyExportPhase({ type: 'EXPORT_ERROR', error: exporter.error });
  }
  exporter.jobId = '';
  resetExportProgress();
  play.time = 0;
  play.playing = false;
  play.selected = 0;
  play.stopAt = 0;
  play.focus = null;
  qa.payload = null;
  qa.open = false;
  reviewDraft.exists = false;
  reviewDraft.path = '';
  reviewDraft.count = 0;
  reviewDraft.saved_at = 0;
  reviewDraft.saving = false;
  reviewDraft.restoring = false;
  clearTimeout(draftTimer);
  draftAgain = false;
  // 只有原本在工作区里才跳回导入；改模型目录时用户通常停在设置页，不要把他弹走。
  if (hadSession) setView('import');
  // 内核重启后设置页必须重新拉一次：模型目录/设备/引擎状态都可能变了。
  settings.data = null;
  settings.loading = true;
  toast(
    hadSession
      ? '内核已断开，当前会话已重置；重启后请重新导入媒体'
      : '内核已断开，正在自动重启…',
    'warn',
  );
}

/**
 * 切页的唯一入口（全仓库不许再直写 `app.view = ...`）。三件事必须一起做：
 * 同页自指直接返回（否则 ⌥Q 原地不动）→ 离开前落盘草稿并交还焦点（`leaveView`）
 * → 记录 MRU（`recordHistory: false` 给冷启动自动跳转，不制造用户没去过的假历史）。
 */
export function setView(view: View, opts: { recordHistory?: boolean } = {}) {
  if (view === app.view) return;
  leaveView(app.view);
  app.view = view;
  recordViewVisit(view, opts);
  // 检查器只属于「核对」屏（已确认的设计决定）
  // 紧凑模式里检查器是抽屉：切到核对屏不主动盖住画面，由用户点开关打开
  app.inspectorOpen = view === 'review' && !app.compact;
  // 停靠的质检面板属于核对屏：离开时关掉，状态栏的开关与看不见的面板
  // 才不会互相矛盾；浮窗模式例外，切页后仍然保留。
  if (view !== 'review' && !qa.floating) {
    qa.open = false;
    app.inspectorTab = 'cue';
  }
}

// ---------------------------------------------------------------------------
// 媒体
// ---------------------------------------------------------------------------


/** 内核未就绪时双击/拖入的媒体：握手完成后自动补导入，不丢用户的操作。 */
let pendingMediaPath = '';

/** 换片前把轨偏好写回、把未落盘的草稿刷一次（服务端也有自动保存，这里只是快一步）。 */
async function flushDraftBeforeSwitch(nextPath: string) {
  const prevPath = app.media?.path || '';
  if (prevPath && prevPath !== nextPath) {
    writeMediaTrackPref(prevPath, { track: app.track, lang: app.trackLang });
    if (app.cues.length > 0 && (draftTimer || draftInFlight || draftAgain)) {
      await saveDraft({ silent: true });
    }
  }
  clearTimeout(draftTimer);
  draftTimer = undefined;
  draftAgain = false;
}

/**
 * 启动时恢复上一次的视频 / 字幕 / 播放头。
 *
 * 不把字幕快照塞进 localStorage：重新走 `openMedia` → `restoreDraft` /
 * `openSubtitle` 的真实链路，服务端的来源、质检解耦与 ⌘Z 才能保持一致。
 */
export async function restoreLastSession() {
  if (!app.connected || app.media) return;
  const path = readLastMedia();
  if (!path) return;
  // 冷启动自动跳转**不进 MRU**（坑 4）：用户从没进过导入页，第一次按 ⌥Q
  // 不该被弹回一个空的导入页。
  await openMedia(path, { restoreDraft: true, recordHistory: false });
  // 不删指针（K-1 §3.2-5）：盘接回来还能续接，导入页给「上次工程离线」卡片。
  if (!app.media) app.lastSessionOffline = makeOfflineRecord(path);
}

/** 用户重新定位了离线工程的文件：清掉离线态并照常导入。 */
export async function relinkOfflineSession(newPath: string) {
  const offline = app.lastSessionOffline;
  if (!offline || !newPath) return;
  try {
    await api.relinkMedia(offline.path, newPath);
  } catch {
    // 迁移失败不挡住导入：老路径已经不可用时，能打开新文件才是用户要的。
  }
  app.lastSessionOffline = null;
  rememberLastMedia(newPath);
  await openMedia(newPath, { restoreDraft: true });
}

/** 工程重置或删除后同步清理当前渲染层会话状态，防止旧字幕/译文残留在内存里。 */
export async function syncAfterProjectPurge(
  path: string,
  mode: 'reset' | 'delete',
): Promise<void> {
  if (app.lastSessionOffline?.path === path) {
    app.lastSessionOffline = null;
  }
  if (!app.media || app.media.path !== path) return;
  clearTimeout(draftTimer);
  draftAgain = false;
  app.cues = [];
  app.translations = {};
  app.reviewSource = null;
  app.canUndo = false;
  app.canRedo = false;
  app.undoLabel = '';
  app.redoLabel = '';
  cueHistory.items = [];
  cueHistory.cursor = -1;
  cueHistory.open = false;
  qa.payload = null;
  qa.open = false;
  reviewDraft.exists = false;
  reviewDraft.path = '';
  reviewDraft.count = 0;
  reviewDraft.saved_at = 0;
  play.time = 0;
  play.playing = false;
  play.selected = 0;
  play.stopAt = 0;
  play.focus = null;
  if (mode === 'delete') {
    stopTts();
    app.media = null;
    app.report = null;
    app.lastSavedPath = '';
    app.lastExportPath = '';
    setView('import');
  } else {
    await Promise.all([refreshCues(), loadTranslations(), refreshQa(), refreshDraftInfo()]);
  }
}

export async function openMedia(
  path: string,
  opts: { restoreDraft?: boolean; recordHistory?: boolean } = {},
) {
  if (!app.connected) {
    pendingMediaPath = path;
    toast('正在启动内核，完成后会自动导入这个文件…');
    return;
  }
  if (isSubtitlePath(path)) {
    await openSubtitle(path);
    return;
  }
  const shouldRestore = opts.restoreDraft ?? true;
  await flushDraftBeforeSwitch(path);
  app.busy = true;
  try {
    const info = await api.importMedia(path);
    app.media = info;
    // 服务端 bind 时已恢复工作区快照；优先应用后端恢复的 export_ui，否则重置面板。
    const bindRes = await api.bindSession(info.id);
    const restored = bindRes.workspace;
    const restoreNote = describeRestoreReport(restored);
    if (restoreNote) toast(`已恢复上次工程${restoreNote}`, 'warn');
    const savedExportUi = bindRes.export_ui ?? restored?.export_ui;
    if (savedExportUi && Object.keys(savedExportUi).length) applyServerExportUi(savedExportUi);
    else resetExportPanel({ record: false });
    exporter.outDir = pickVideoExportDir(app.config);
    void syncClientState(false);
    // 走 setView 收口：MRU 与「离开页落盘」只在这一处发生。
    // `recordHistory` 由调用方决定：冷启动接上次会话时传 false（不制造假历史）。
    setView('review', { recordHistory: opts.recordHistory });
    app.inspectorTab = 'cue'; app.report = null; app.lastSavedPath = ''; app.lastExportPath = '';
    app.job = null; app.jobMeta = null; app.qaFillId = ''; app.reviewSource = null;
    await refreshCues();
    await loadTranslations({ keepPref: true });
    await refreshQa();
    await refreshDraftInfo();
    const savedPlayhead = Number(bindRes.playhead ?? restored?.playhead ?? 0);
    play.time = Number.isFinite(savedPlayhead) && savedPlayhead > 0 && (!info.duration || savedPlayhead < info.duration) ? savedPlayhead : 0;
    play.selected = 0;
    play.focus = null;
    rememberLastMedia(info.path);

    // 服务端已恢复出字幕时不要再走「回退上次导入的字幕」，否则会拿旧稿覆盖无损快照。
    const restoredCues = Boolean(restored?.restored && app.cues.length);

    if (!app.cues.length) setView('transcribe', { recordHistory: opts.recordHistory });
    if (shouldRestore && !app.cues.length && !restoredCues) {
      if (reviewDraft.exists) await restoreDraft({ auto: true });
      if (!app.cues.length) {
        const saved = savedLastSubtitle();
        if (saved?.mediaPath === info.path) {
          await openSubtitle(saved.path, { remember: false, silent: true });
          if (!app.cues.length) {
            try { localStorage.removeItem('kikusub.lastSubtitle'); } catch { /* 忽略 */ }
          }
        }
      }
      if (app.cues.length) setView('review');
    } else if (app.cues.length) {
      const resolved = resolveRestoredTrack(readMediaTrackPref(info.path), Object.keys(app.translations).sort(), app.trackLang);
      app.trackLang = resolved.lang;
      app.track = resolved.track;
    }

    logEvent('info', 'media-import', `${info.name} | ${info.duration.toFixed(2)}s | ${info.video_codec}/${info.audio_codec}`, {
      path: info.path,
      id: info.id,
      needs_proxy: info.needs_proxy,
      proxy_ready: info.proxy_ready,
      size: info.size,
    });

    // 代理只在用户点按钮时压（黑屏画面里的提示 / 工具栏「⋯」），导入不再自动开任务：
    // 高码率视频可能只是拖动卡，自动压会平白占一条重任务槽。
  } catch (err) {
    toast(`导入失败：${(err as Error).message}`, 'error');
  } finally {
    app.busy = false;
  }
}

/** 导入字幕：只换核对基线，不动当前媒体与画面。 */
export async function openSubtitle(
  path: string,
  opts: { remember?: boolean; silent?: boolean } = {},
) {
  // 导入是“换基线”，不是一次编辑：取消还在排队的自动暂存，避免立刻覆盖旧草稿，
  // 让用户仍有机会从「恢复上次暂存」取回导入前的内容。
  clearTimeout(draftTimer);
  draftAgain = false;
  app.busy = true;
  try {
    logEvent('info', 'subtitle-import', path);
    const res = await api.importCues(path);
    applyCueSnapshot(res);
    await loadTranslations();
    setView('review');
    play.selected = 0;
    play.time = 0;
    play.focus = null;
    if (res.translations?.length || res.bilingual_imported) {
      const lang = res.translation_lang || res.translations?.[0] || app.trackLang;
      setTrackLang(lang);
      setTrackMode('both');
      scheduleDraftSave();
    }
    // 只读草稿状态，方便用户发现上一次的暂存；不要自动覆盖它。
    await refreshDraftInfo();
    // 导入会换掉整张表：媒体同名的质检队列已经对不上，刷新成「已暂停」空态，
    // 状态栏的待核数字也不能再显示上一版的条数。
    await refreshQa();
    if (opts.remember !== false) {
      rememberLastSubtitle(path, app.media?.path || '');
    }
    if (!opts.silent) {
      toast(
        res.bilingual_imported
          ? `已导入双语字幕 ${res.count} 条（已切至双语模式，⌘Z 可撤回）`
          : res.translations?.length
            ? `已导入字幕 ${res.count} 条（含译文，⌘Z 可撤回）`
            : `已导入字幕 ${res.count} 条（可按 ⌘Z 撤回）`,
      );
    }
  } catch (err) {
    toast(`导入字幕失败：${(err as Error).message}`, 'error');
  } finally {
    app.busy = false;
  }
}

/** 从设置里的导出文件夹挑一个字幕导入核对台（换基线，不动当前媒体）。 */
export async function importSubtitleFromExport() {
  // 起始目录逐级回退：导出目录 → 当前媒体所在目录 → 运行数据目录（D5）。
  const dir = pickSubtitleStartDir(app.config, app.media?.path);
  const file = await window.kikusub.pickSubtitle(dir);
  if (file) await openSubtitle(file);
}

/**
 * 从导出文件夹挑一份译文 SRT / VTT，挂到当前原文的平行轨上。
 *
 * 与原文导入不同：**不动时间轴与 review_cues**，只换 `translations[lang]`；
 * 条数对不上时服务端按时间重叠对齐，仍挂不上就整批拒绝。
 */
export async function importTranslationFromExport(lang = app.trackLang) {
  if (!app.cues.length) {
    toast('请先导入或转写原文字幕，再挂译文', 'warn');
    return;
  }
  const dir = app.config?.export_dir || app.config?.output_dir || '';
  const file = await window.kikusub.pickSubtitle(dir);
  if (!file) return;
  app.busy = true;
  try {
    logEvent('info', 'translation-import', `${lang} | ${file}`);
    const res = await api.importTranslation(file, lang);
    await loadTranslations();
    setTrackLang(res.lang || lang);
    setTrackMode('both');
    // 导入译文本身会压一步统一历史；刷新 can_undo / undo_label。
    await refreshCues();
    scheduleDraftSave();
    toast(`已导入 ${res.count} 条译文（${res.lang || lang}）`);
  } catch (err) {
    toast(`导入译文失败：${(err as Error).message}`, 'error');
  } finally {
    app.busy = false;
  }
}

/**
 * 压制 480p 监看代理。
 *
 * 除了导入时自动触发，核对台也提供手动入口：高码率 H.264 在原格式里能播，
 * 但拖动会卡，自动判定难免遗漏；用户应该能自己决定要不要压。
 */
export async function startProxyJob(mediaId?: string, notify = true) {
  const id = mediaId || app.media?.id || '';
  if (!id) {
    if (notify) toast('请先导入媒体', 'warn');
    return false;
  }
  if (!mediaId && app.media?.monitor_kind === 'proxy') {
    if (notify) toast('当前媒体已经有代理，无需再压', 'warn');
    return false;
  }
  // 纯音频没有画面可压：代理链路只服务视频，这里直接拦住（否则会压出一份空 mp4）。
  if (!mediaId && app.media && !app.media.has_video) {
    if (notify) toast('纯音频不需要压制代理：画面可以用封面图', 'warn');
    return false;
  }
  if (app.job && (app.job.status === 'running' || app.job.status === 'queued')) {
    if (notify) toast('已有任务在运行，等它结束或先打断', 'warn');
    return false;
  }
  try {
    const job = await api.createProxyJob(id);
    if (notify) toast('正在后台压制 480p 监看代理…');
    watchJob(job, 'proxy');
    return true;
  } catch (err) {
    if (notify) toast(`压制代理失败：${(err as Error).message}`, 'error');
    return false;
  }
}

// ---------------------------------------------------------------------------
// 成片导出
// ---------------------------------------------------------------------------


// 成片导出动作在 `lib/exportStore.svelte.ts`，这里统一再导出。

// ---------------------------------------------------------------------------
// 字幕
// ---------------------------------------------------------------------------

export async function refreshMedia() {
  if (!app.media) return;
  try {
    app.media = await api.getMedia(app.media.id);
  } catch {
    /* 媒体被移走时忽略 */
  }
}

export async function refreshCues() {
  try {
    applyCueSnapshot(await api.getCues());
  } catch {
    /* 会话未绑定媒体时忽略 */
  }
}

/**
 * 菜单快捷键（main 进程的「编辑 → 撤回」）与渲染层 `App.svelte` 的 ⌘Z 兜底
 * 可能对同一次按键各触发一次。60ms 内只认第一次，避免一次 ⌘Z 退回两步；
 * macOS 的按键重复最快约 83ms，正常连按不会被吃掉。
 */
let lastUndoInvoke = 0;
let lastRedoInvoke = 0;
const UNDO_DEDUPE_SECONDS = 0.06;

/**
 * 全局撤销：**没有分域比较**。字幕、译文、质检、导出设置与 AI 草稿都在
 * 服务端同一条时间线上，⌘Z 永远退回最近一步。
 */
export async function undo() {
  const now = Date.now() / 1000;
  if (now - lastUndoInvoke < UNDO_DEDUPE_SECONDS) return;
  lastUndoInvoke = now;
  resetExportCoalesce();
  try {
    const data = await api.undo();
    applyCueSnapshot(data, { applyClientState: true });
    await loadTranslations();
    await refreshQa();
    play.selected = clampSelectedIndex(play.selected, app.cues.length);
    play.selectNonce += 1;
    scheduleDraftSave();
    toast(data.undone ? `已撤回：${data.undone}` : '已撤回');
  } catch (err) {
    toast((err as Error).message, 'warn');
  }
}

export async function redo() {
  const now = Date.now() / 1000;
  if (now - lastRedoInvoke < UNDO_DEDUPE_SECONDS) return;
  lastRedoInvoke = now;
  resetExportCoalesce();
  try {
    const data = await api.redo();
    applyCueSnapshot(data, { applyClientState: true });
    await loadTranslations();
    await refreshQa();
    play.selected = clampSelectedIndex(play.selected, app.cues.length);
    play.selectNonce += 1;
    scheduleDraftSave();
    toast(data.redone ? `已重做：${data.redone}` : '已重做');
  } catch (err) {
    toast((err as Error).message, 'warn');
  }
}

export async function updateCue(index: number, patch: Partial<Cue>, label = '') {
  const previousText = typeof patch.text === 'string' ? app.cues[index]?.text ?? '' : '';
  try {
    applyCueSnapshot(await api.patchCue(index, patch, label));
    scheduleDraftSave();
    // 改了原文 → 同句旧文本的风格样本会过时（继续当 Few-Shot 就是教模型照错听翻）。
    if (typeof patch.text === 'string' && previousText && patch.text !== previousText) {
      void styleBridge.notifyStyleSourceChanged(previousText, patch.text);
    }
  } catch (err) {
    toast((err as Error).message, 'error');
    await refreshCues();
  }
}



export async function deleteCue(index: number): Promise<boolean> {
  try {
    applyCueSnapshot(await api.deleteCue(index));
    // 服务端同时删掉了同位置的译文；不刷新的话双语行会整体错位。
    await loadTranslations();
    scheduleDraftSave();
    return true;
  } catch (err) {
    toast((err as Error).message, 'error');
    return false;
  }
}

/** 批量删除底部轨道上多选的字幕：一次历史、译文轨同步。 */
export async function deleteCues(indices: number[]) {
  const unique = [...new Set(indices)].filter((i) => i >= 0 && i < app.cues.length);
  if (!unique.length) return 0;
  try {
    const res = await api.deleteCues(unique);
    applyCueSnapshot(res);
    await loadTranslations();
    scheduleDraftSave();
    toast(`已删除 ${res.removed} 条字幕（⌘Z 可撤销）`);
    return res.removed;
  } catch (err) {
    toast((err as Error).message, 'error');
    return 0;
  }
}

/** 在音频时间轴当前位置把一条字幕切成两条；两段都先保留完整原文。 */
export async function splitCueAt(index: number, at: number) {
  try {
    const res = await api.splitCue(index, at);
    applyCueSnapshot(res);
    await loadTranslations();
    scheduleDraftSave();
    play.selected = res.index;
    play.selectNonce += 1;
    toast('已切成两句，两段都保留了原句；分别改掉多余部分即可（⌘Z 可撤销）');
    return res.index;
  } catch (err) {
    toast((err as Error).message, 'error');
    return -1;
  }
}

/** 合并连续多条字幕（双语时译文一起合并），一次历史。 */
export async function mergeCuesAt(indices: number[]) {
  try {
    const res = await api.mergeCues(indices);
    applyCueSnapshot(res);
    await loadTranslations();
    scheduleDraftSave();
    play.selected = res.index;
    play.selectNonce += 1;
    toast(`已合并 ${indices.length} 句字幕（⌘Z 可撤销）`);
    return res.index;
  } catch (err) {
    toast((err as Error).message, 'error');
    return -1;
  }
}

/**
 * 一次提交多条时间戳修改。
 *
 * 双语字幕的日/中两行共享同一个 (start, end)，在波形上拖动字幕块时它们必须
 * 一起移动；如果逐条 PATCH，撤回栈会被拆成好几步，用户按一次 ⌘Z 只回退一行。
 * 这里走整表替换（服务端只压一次历史）；索引、文本与 `id` 都不变——id 是标记的唯一身份。
 */
export async function applyCueTimes(
  changes: { index: number; start: number; end: number }[],
  label = '',
) {
  if (!changes.length) return;
  try {
    const next = app.cues.map((c) => ({ id: c.id, start: c.start, end: c.end, text: c.text }));
    for (const ch of changes) {
      const target = next[ch.index];
      if (target) {
        target.start = ch.start;
        target.end = ch.end;
      }
    }
    const data = await api.replaceCues(
      next,
      label || `调整 ${changes.length} 条字幕时间`,
    );
    applyCueSnapshot(data);
    scheduleDraftSave();
  } catch (err) {
    toast((err as Error).message, 'error');
    await refreshCues();
  }
}

// ---------------------------------------------------------------------------
// 核对草稿（临时全量保存）与导出
// ---------------------------------------------------------------------------

function applyDraftInfo(info: DraftInfo) {
  reviewDraft.exists = info.exists;
  reviewDraft.path = info.path;
  reviewDraft.count = info.count;
  reviewDraft.saved_at = info.saved_at;
}

/** 读取当前媒体的草稿状态（是否存在、多少条、最后写入时间）。 */
export async function refreshDraftInfo() {
  if (!app.connected) return;
  const seq = ++draftInfoSeq;
  try {
    const info = await api.getDraft();
    if (seq === draftInfoSeq) applyDraftInfo(info);
  } catch {
    // 草稿状态是辅助信息：媒体尚未绑定或服务端版本较旧时静默失败
  }
}

/**
 * 编辑成功后延迟暂存。
 *
 * 旧 Gradio 核对台每次改表格都会写 `*.autosave_draft.srt`；桌面版也保持同样的
 * 兜底节奏，但用 0.9 秒防抖，避免拖一次字幕块就发一串请求。
 */
/** 兼容入口：**自 2026-12 起不再是持久化的必要条件**（主权归服务端 `Session.bump`）。
 *  保留是为了「改完立刻看到『已暂存』」；漏调不会丢数据。1.5s 让服务端先手。 */
export function scheduleDraftSave(delay = 1500) {
  if (!app.connected || !app.cues.length) return;
  clearTimeout(draftTimer);
  draftTimer = window.setTimeout(() => {
    void saveDraft({ silent: true });
  }, delay);
}

/**
 * 立即把核对台**全部**字幕 + 译文写进工作区快照（无损单文件，绝不覆盖导出交付文件）。
 * `silent` 用于自动暂存：失败不弹 toast，避免打断核对。
 */
export async function saveDraft(opts: { silent?: boolean } = {}) {
  if (!app.connected) {
    if (!opts.silent) toast('内核还没连接，暂时无法暂存', 'warn');
    return;
  }
  if (!app.cues.length) {
    if (!opts.silent) toast('当前没有可暂存的字幕', 'warn');
    return;
  }
  clearTimeout(draftTimer);
  if (draftInFlight) {
    draftAgain = true; // 上一次还在路上：落地后再补一次最新快照
    return;
  }
  reviewDraft.saving = true;
  draftInFlight = (async () => {
    try {
      const info = await api.saveDraft();
      draftInfoSeq += 1;
      applyDraftInfo(info);
      if (!opts.silent) {
        toast(`已暂存 ${info.count} 条到工作草稿（不覆盖导出文件）`);
      }
    } catch (err) {
      if (!opts.silent) toast(`暂存失败：${(err as Error).message}`, 'error');
    } finally {
      reviewDraft.saving = false;
      draftInFlight = null;
    }
  })();
  await draftInFlight;
  if (draftAgain) {
    draftAgain = false;
    scheduleDraftSave(0);
  }
}

/** 用工作草稿覆盖核对台；服务端会压一次撤回栈，⌘Z 一步退回。 */
export async function restoreDraft(opts: { auto?: boolean } = {}) {
  if (!reviewDraft.exists || reviewDraft.restoring) return;
  reviewDraft.restoring = true;
  try {
    const res = await api.restoreDraft();
    applyCueSnapshot(res);
    await loadTranslations({ keepPref: true });
    const langs = Object.keys(app.translations).sort();
    const resolved = resolveRestoredTrack(readMediaTrackPref(app.media?.path || ''), langs, app.trackLang);
    app.trackLang = resolved.lang;
    app.track = resolved.track;
    if (app.media?.path) writeMediaTrackPref(app.media.path, resolved);
    setView('review');
    if (play.selected >= app.cues.length) play.selected = Math.max(0, app.cues.length - 1);
    play.focus = null;
    await refreshDraftInfo();
    await refreshQa();
    const trTag = langs.length ? '（含译文）' : '';
    // 条数有偏差但按时间救回来的轨必须**说出来**（以前只在日志里打一行 warning）。
    const note = describeRestoreReport(res.workspace);
    const head = opts.auto
      ? `已恢复上次进度：${res.count} 条${trTag}`
      : `已恢复暂存草稿：${res.count} 条${trTag}（⌘Z 可撤回）`;
    toast(`${head}${note}`, note ? 'warn' : 'info');
  } catch (err) {
    toast(`恢复暂存失败：${(err as Error).message}`, 'error');
  } finally {
    reviewDraft.restoring = false;
  }
}

/**
 * 把核对台当前时间轴导出成交付文件（写进设置里的导出文件夹）。
 *
 * 侧栏与「详情与导出」共用这一个入口：即使没有任务报告（例如重开应用后手动
 * 导入了字幕），也能从核对台直接交付，不再被“没有任务”卡住。
 */
export async function exportCues(
  format: 'SRT' | 'ASS' | 'VTT' | 'TXT' = 'SRT',
  opts: CueExportOptions = {},
) {
  if (!app.cues.length) {
    toast('当前没有可导出的字幕', 'warn');
    return null;
  }
  try {
    const res = await api.exportCues(format, format === 'ASS' ? { ...opts, style: exporter.style } : opts);
    app.lastExportPath = res.path;
    logEvent('info', 'export', `${format} | ${res.count} 条`, { path: res.path });
    const label = res.track === 'both' ? '双语' : res.track === 'target' ? '译文' : '原文';
    const skipped = res.skipped ? `，跳过 ${res.skipped} 条空译文` : '';
    toast(`已导出${label} ${format}：${res.path.split('/').pop()}（${res.count} 条${skipped}）`);
    void styleBridge.recordPassRateQuietly(); // 交付即复利：记一次本片初译通过率
    return res;
  } catch (err) {
    toast((err as Error).message, 'error');
    return null;
  }
}

// ---------------------------------------------------------------------------
// 转写
// ---------------------------------------------------------------------------


function engineEnabled(key: string): boolean {
  const fromSettings = app.settings?.enabled_engines;
  if (Array.isArray(fromSettings)) return fromSettings.includes(key);
  return app.config?.engines.some((e) => e.key === key && e.enabled) ?? true;
}

export async function startTranscribe(
  opts: TranscribeOptions,
  parseTime: (s: string) => number | null,
) {
  if (!app.media) {
    toast('请先导入媒体', 'warn');
    return;
  }
  if (!engineEnabled(opts.engine)) {
    toast('这个引擎已停用：到「设置 → 引擎与模型」里重新启用', 'warn');
    return;
  }
  const dualEngine = String(opts.dualEngine || '').trim();
  const dualError = dualSelectionError(opts.engine, dualEngine, engineEnabled);
  if (dualError) {
    toast(dualError, 'warn');
    return;
  }
  const start = parseTime(opts.startText);
  const end = parseTime(opts.endText);
  if (start !== null && end !== null && end <= start) {
    toast('结束时间必须大于起始时间', 'warn');
    return;
  }
  // 手填 0 与完整时长也算整片覆盖（「全片」按钮已改成清空区间），
  // 不能因为「填了时间」就误判成区间追加。
  const duration = app.media.duration || 0;
  const coversFull =
    (start === null || start <= 0.001) && (end === null || end >= duration - 0.5);
  const isRange = !coversFull;
  // 区间默认「替换选区」（删旧、写新、其余不动）；以前默认 append，区间重听会叠字幕。
  const apply = opts.apply ?? (isRange ? 'replace_range' : 'replace');

  // 乐观态：请求本身可能因为服务端首次预热而慢一拍，
  // 但用户必须在 300ms 内看到反馈（规划 §5 指标 6）
  app.jobKind = 'transcribe';
  app.jobMeta = {
    scope: isRange ? 'range' : 'full',
    apply,
    origin: 'transcribe',
    start: start ?? 0,
    end: end ?? app.media.duration,
    label: isRange ? `${start ?? 0}s – ${end ?? '片尾'}` : '整片',
  };
  app.job = optimisticTranscribeJob('正在启动内核…');
  logEvent('info', 'transcribe-start', `${opts.engine} | ${isRange ? 'range' : 'full'} | ${apply}`, {
    start,
    end,
    output_format: opts.outputFormat,
    absolute_timeline: opts.absoluteTimeline,
    params: { ...(tuning.values[opts.engine] ?? {}) },
  });

  try {
    const job = await api.createTranscribeJob({
      // 人声分离的默认值来自全局勾选（传输层不再读界面偏好）；显式字段写在后面
      ...vocalSeparationFields(vocalSeparation),
      media_id: app.media.id,
      kind: dualEngine ? 'dual' : 'transcribe',
      engine: opts.engine,
      secondary_engine: dualEngine || undefined,
      secondary_params: dualEngine ? (tuning.values[dualEngine] ?? {}) : undefined,
      output_format: opts.outputFormat,
      start,
      end,
      keep_absolute_timeline: opts.absoluteTimeline,
      apply,
      // 第二版不再限定整片：服务端会按区间合并（逐章做双源的核心路径）。
      alt_review: !dualEngine && Boolean(opts.altReview),
      // 参数键就是 core.params 的规格键，服务端负责补默认 / 夹区间
      params: tuning.values[opts.engine] ?? {},
    });
    watchJob(job, 'transcribe');
  } catch (err) {
    app.job = null;
    app.jobMeta = null;
    toast((err as Error).message, 'error');
  }
}

/**
 * 局部转写：核对台的「重转此句 / 转写选区」都走这里。
 *
 * 与整片转写共用同一个任务队列（单槽），但完成后**只替换该区间内的字幕**，
 * 自动定位回起点，并把质检队列刷新到最新——不会把用户已经核对过的整张表冲掉。
 */
export async function transcribeRange(args: {
  start: number;
  end: number;
  engine: string;
  label?: string;
  padStart?: number;
  padEnd?: number;
  /** 区间不得越过这个绝对时间（质检补录用 gap 边界兜底，避免切进下一句）。 */
  clampStart?: number;
  clampEnd?: number;
  apply?: 'replace_range' | 'append';
}) {
  if (!app.media) {
    toast('请先导入媒体', 'warn');
    return;
  }
  const duration = app.media.duration || 0;
  const startFloor = Math.max(0, Number(args.clampStart ?? 0));
  const endCeil = args.clampEnd != null ? Number(args.clampEnd) : (duration || args.end);
  const start = Math.max(startFloor, args.start - (args.padStart ?? 0.12));
  const end = Math.min(endCeil, args.end + (args.padEnd ?? 0.25));
  if (end - start < 0.2) {
    toast('选区太短，至少需要 0.2 秒', 'warn');
    return;
  }

  if (!engineEnabled(args.engine)) {
    toast('这个引擎已停用：到「设置 → 引擎与模型」里重新启用', 'warn');
    return;
  }
  const apply = args.apply ?? 'replace_range';
  app.jobKind = 'transcribe';
  app.jobMeta = {
    scope: 'range',
    apply,
    origin: 'review',
    start,
    end,
    label: args.label ?? `${start.toFixed(2)}s – ${end.toFixed(2)}s`,
  };
  app.job = optimisticTranscribeJob('正在识别选区…');
  logEvent('info', 'transcribe-range', `${args.engine} | ${start.toFixed(2)}-${end.toFixed(2)} | ${apply}`, {
    label: args.label,
    params: { ...(tuning.values[args.engine] ?? {}) },
  });

  try {
    // 与整片转写共用同一条默认值注入：只补一处会让选区重转的人声分离静默失效
    const job = await api.createTranscribeJob({
      ...vocalSeparationFields(vocalSeparation),
      media_id: app.media.id,
      engine: args.engine,
      start,
      end,
      keep_absolute_timeline: true,
      apply,
      params: tuning.values[args.engine] ?? {},
    });
    watchJob(job, 'transcribe');
  } catch (err) {
    app.job = null;
    app.jobMeta = null;
    toast((err as Error).message, 'error');
  }
}

export async function cancelJob() {
  // 乐观态还没有 job id（请求在途），此时没有可取消的东西
  if (!app.job?.id) return;
  try {
    await api.cancelJob(app.job.id);
    toast('已发送打断指令', 'warn');
  } catch (err) {
    toast((err as Error).message, 'error');
  }
}

function watchJob(initial: JobSnapshot, kind: 'transcribe' | 'proxy' | 'export') {
  app.job = initial;
  app.jobKind = kind;

  api.streamJob(
    initial.id,
    async (ev) => {
      if (ev.job) app.job = ev.job;
      if (ev.type === 'progress' && (kind === 'transcribe' || kind === 'proxy') && app.job) {
        app.job = applyJobProgress(app.job, ev);
      }
      if (kind === 'export') {
        // `exporter` 比 ExportProgressFields 多出很多东西：这里只取需要的字段，
        // 且必须带上 `telemetry`（漏传会让每条事件都从 EMPTY_TELEMETRY 重建）。
        const { progress, stage, outS, speed, run } = exporter;
        const prev = { percent: progress, stage, outS, speed, run, telemetry: telemetryOf(exporter) };
        const { percent, ...rest } = applyProgressEvent(prev, ev);
        Object.assign(exporter, { progress: percent, ...rest }, terminalPatch(ev, prev) ?? {});
        if (ev.type === 'done') applyExportPhase({ type: 'EXPORT_DONE' });
        else if (ev.type === 'error') applyExportPhase({ type: 'EXPORT_ERROR', error: ev.message || '导出失败' });
        else if (ev.type === 'cancelled') applyExportPhase({ type: 'EXPORT_CANCELLED' });
        if (ev.type === 'done') {
          toast(
            `成片已导出：${exporter.result?.name ?? ''}${exporter.result?.srt_path ? '（含 SRT）' : ''}`,
          );
        }
      }
      if (ev.type === 'done') {
        await onJobDone(ev.job!, kind);
      }
      if (ev.type === 'error') {
        // 质检补录失败不能把该条算成已处理
        app.qaFillId = '';
        toast(kind === 'transcribe' ? '转写引擎异常中断，详情见任务报告' : `处理失败：${ev.message || ''}`, 'error');
        logEvent('error', 'job-failed', `${kind} ${ev.job?.id ?? ''}`, ev.message);
      }
      if (ev.type === 'cancelled') {
        app.qaFillId = '';
        toast('任务已取消', 'warn');
        logEvent('warn', 'job-cancelled', `${kind} ${ev.job?.id ?? ''}`);
      }
      if (ev.type === 'done') {
        logEvent('info', 'job-done', `${kind} ${ev.job?.id ?? ''}`, {
          cue_count: ev.job?.result?.cue_count,
          applied: ev.job?.result?.applied,
          elapsed: ev.job?.elapsed,
        });
      }
    },
    () => {
      /* 连接关闭：终态已在 done/error 里处理过 */
    },
  );
}

async function onJobDone(job: JobSnapshot, kind: 'transcribe' | 'proxy' | 'export') {
  if (kind === 'export') {
    // 一条赋值（原五条）：腾出的行数给 E9 的容器 / 音轨状态。
    Object.assign(exporter, {
      running: false, progress: 100, stage: '成片已导出',
      result: (job.result ?? null) as ExportResult | null, error: '',
    });
    return;
  }
  if (kind === 'proxy') {
    // 刷新 media.proxy_ready —— 核对屏的 <video src> 由它派生，
    // 一变就会自动切到代理流，用户不用手动重开
    await refreshMedia();
    toast('480p 监看代理已就绪，画面已切换');
    return;
  }

  const meta = app.jobMeta;
  app.lastSavedPath = String(job.result?.out_path ?? '') || app.lastSavedPath;
  if (job.result?.alt_review) {
    // 第二版只进参考列：核对台一个字都没改，不要跳到核对屏，也不要重算质检。
    const { refreshAltReview } = await import('./dualReview.svelte');
    await refreshAltReview();
    const engineLabel =
      app.config?.engines.find((e) => e.key === String(job.result?.alt_engine ?? ''))?.label ??
      String(job.result?.alt_engine ?? '第二引擎');
    toast(
      `已放进双引擎复核（${engineLabel} · ${Number(job.result?.alt_count ?? 0)} 条），核对台未改动`,
    );
    return;
  }
  await refreshCues();
  await refreshQa();
  // 局部转写会搬动译文轨（新句留空待译）：不重拉的话双语行会整体错位一条。
  await loadTranslations();
  // 整片/区间转写都会改写核对表：写一份最新草稿，防丢
  scheduleDraftSave(0);

  if (job.result?.dual) {
    const { refreshAltReview: refreshAlt } = await import('./dualReview.svelte');
    await refreshAlt();
    app.report = await api.getReport(job.id).catch(() => null);
    toast(String(job.result?.summary || '双引擎完成'));
    return;
  }

  if (meta?.scope === 'range') {
    // 局部转写：停在核对屏原处，把播放头放到**这次新转出的第一句**上。
    //
    // 以前这里调 focusRange(meta.start, meta.end)：一是会把波形猛地放大（用户
    // 明确不希望「转写选区」改变聚焦状态），二是 meta.start 带了 padding，
    // 播放头落在新句之前，cueIndex=-1，底部表格与右侧检查器都不会同步。
    // 现在服务端返回 target_index，直接选中并强制滚动。
    const added = Number(job.result?.added ?? 0);
    const removed = Number(job.result?.removed ?? 0);
    const total = app.cues.length;
    const target = Number(job.result?.target_index ?? -1);
    if (Number.isInteger(target) && target >= 0 && target < app.cues.length) {
      jumpToCue(target);
    } else {
      seekTo(Math.max(0, meta.start), { play: false });
    }
    // 转写页的区间任务也是一次正式转写：报告要切到这次结果，才能与质检
    // 队列对得上。只有核对台的单句/选区修正才保留旧报告。
    if (meta.apply !== 'replace_range') {
      try {
        app.report = await api.getReport(job.id);
      } catch {
        /* 报告不是关键路径 */
      }
    }
    const fillId = app.qaFillId;
    if (fillId) {
      // 质检「补录」：转写成功后才允许把该条标成已处理（失败不得算完成）
      app.qaFillId = '';
      await qaAction({ id: fillId, action: 'mark', status: 'done', resolution: 'filled' });
    }
    toast(
      rangeDoneText({
        origin: meta.origin,
        added,
        removed,
        total,
        saved: Boolean(app.lastSavedPath),
      }),
    );
    // 转写页的区间任务要把用户带到核对台（结果只在那里）；核对台的原地修正不跳页。
    if (meta.origin === 'transcribe') setView('review');
    return;
  }

  try {
    app.report = await api.getReport(job.id);
  } catch {
    app.report = null;
  }
  const cues = app.cues.length;
  toast(`转写完成：${cues} 条字幕${app.lastSavedPath ? '，已自动保存到导出文件夹' : ''}`);
  if (cues > 0) {
    setView('review');
  }
}

// ---------------------------------------------------------------------------
// 报告
// ---------------------------------------------------------------------------

export async function loadReport(opts: { silent?: boolean } = {}) {
  try {
    app.report = await api.getReport();
  } catch (err) {
    // 没有任务报告是正常空态（例如重开应用后手动导入字幕）：
    // 自动进入详情页时不要弹「还没有完成过转写任务」，页面会给出可导出的空态说明。
    if (!opts.silent) toast((err as Error).message, 'warn');
  }
}


// ---------------------------------------------------------------------------
// 调参与预设
// ---------------------------------------------------------------------------

// v2：只存「改过的键」，默认值跟着版本走（v1 存整份快照，默认值改了也不生效）
const TUNING_KEY = 'kikusub.tuning.v2';

export async function loadTuning() {
  tuning.loading = true;
  try {
    const schema = await api.getParams();
    tuning.schema = schema.engines;

    // 以默认值打底，再叠用户上次的调整；规格表里已删掉的键自然被丢掉
    tuning.values = mergeParamValues(schema.engines, readSavedTuning(TUNING_KEY));
    await refreshPresets();
  } catch (err) {
    toast(`加载参数失败：${(err as Error).message}`, 'error');
  } finally {
    tuning.loading = false;
  }
}

export function setParam(engine: string, key: string, value: number | boolean | string) {
  if (!tuning.values[engine]) tuning.values[engine] = {};
  tuning.values[engine][key] = value;
  tuning.activePreset = tuning.activePresetEngine = ''; // 手改之后就不再算「某个预设」了
  persistTuning();
}

export function resetParams(engine: string) {
  const entry = tuning.schema?.find((e) => e.key === engine);
  if (!entry) return;
  tuning.values[engine] = { ...entry.defaults };
  tuning.activePreset = tuning.activePresetEngine = '';
  persistTuning();
}

function persistTuning() {
  try {
    localStorage.setItem(
      TUNING_KEY,
      JSON.stringify(changedParamValues(tuning.values, tuning.schema ?? [])),
    );
  } catch {
    /* 隐私模式下写不了，忽略 */
  }
}

export async function refreshPresets(engine?: string) {
  try {
    const data = await api.listPresets(engine);
    tuning.presets = data.items;
    if (data.load_error) toast(`预设文件读取异常：${data.load_error}`, 'warn');
  } catch {
    tuning.presets = [];
  }
}

export async function applyPreset(name: string, engine: string): Promise<boolean> {
  if (!name || !engine) return false;
  try {
    const preset = await api.getPreset(name, engine);
    if (preset.engine !== engine) throw new Error(`预设「${name}」不属于当前引擎`); // 双保险
    tuning.values[engine] = { ...preset.values }; // 完整快照：替换而不是合并
    tuning.activePreset = tuning.activePresetEngine = name;
    persistTuning();
    toast(`已载入预设「${name}」`);
    return true;
  } catch (err) {
    toast((err as Error).message, 'error');
    return false;
  }
}

export async function savePresetAs(name: string, engine: string) {
  const trimmed = name.trim();
  if (!trimmed) {
    toast('请先填写预设名称', 'warn');
    return;
  }
  try {
    const values = tuning.values[engine] || {};
    await api.savePreset(trimmed, engine, values);
    tuning.activePreset = trimmed; tuning.activePresetEngine = engine; // 同名不同引擎由服务端拒绝
    await refreshPresets();
    toast(`已保存预设「${trimmed}」`);
  } catch (err) {
    toast((err as Error).message, 'error');
  }
}

export async function deletePreset(name: string) {
  if (!name) return;
  try {
    await api.deletePreset(name);
    if (tuning.activePreset === name) tuning.activePreset = tuning.activePresetEngine = '';
    await refreshPresets();
    toast(`已删除预设「${name}」`);
  } catch (err) {
    toast((err as Error).message, 'error');
  }
}

// ---------------------------------------------------------------------------
// 质检队列
// ---------------------------------------------------------------------------

export async function refreshQa() {
  qa.loading = true;
  try {
    qa.payload = await api.getQa();
  } catch {
    qa.payload = null;
  } finally {
    qa.loading = false;
  }
}

/** 切换右侧检查器的页签；切到「质检待核」会从浮窗模式收回。 */
export function setInspectorTab(tab: 'cue' | 'qa' | 'chapters') {
  if (tab === 'qa' && qa.floating) {
    qa.floating = false;
    try {
      localStorage.setItem('kikusub.qaFloating', '0');
    } catch {
      /* 忽略 */
    }
  }
  app.inspectorTab = tab;
  if (tab === 'qa') {
    qa.open = true;
    app.inspectorOpen = true;
    if (app.view !== 'review') setView('review');
    void refreshQa();
  } else {
    qa.open = false;
  }
}

/** 质检面板：停靠到检查器页签 / 弹出为独立浮窗。 */
export function setQaFloating(floating: boolean) {
  qa.floating = floating;
  try {
    localStorage.setItem('kikusub.qaFloating', floating ? '1' : '0');
  } catch {
    /* 忽略 */
  }
  qa.open = true;
  if (app.view !== 'review') setView('review');
  if (floating) {
    if (app.inspectorTab === 'qa') app.inspectorTab = 'cue';
    app.inspectorOpen = true;
  } else {
    app.inspectorTab = 'qa';
    app.inspectorOpen = true;
  }
  void refreshQa();
}

export async function toggleQaPanel(open?: boolean) {
  // 浮窗模式：只开关浮窗，不改变当前页签。
  if (qa.floating) {
    qa.open = open ?? !qa.open;
    if (qa.open) await refreshQa();
    return;
  }
  const dockedOpen = qa.open && app.inspectorTab === 'qa' && app.inspectorOpen;
  const next = open ?? !dockedOpen;
  if (next) {
    app.inspectorTab = 'qa';
    qa.open = true;
    if (app.view !== 'review') setView('review');
    app.inspectorOpen = true;
    await refreshQa();
  } else {
    qa.open = false;
    if (app.inspectorTab === 'qa') app.inspectorTab = 'cue';
  }
}

export async function qaAction(cmd: {
  id: string;
  action: string;
  status?: string;
  resolution?: string;
}) {
  try {
    logEvent('info', 'qa-action', `${cmd.action} | ${cmd.status ?? ''} | ${cmd.resolution ?? ''}`, { id: cmd.id });
    const res = await api.qaAction(cmd);
    if (res.warning) toast(res.warning, 'warn');
    else if (res.message) toast(res.message);
    // 即使只改了待核状态（没有动字幕），也要更新 can_undo / undo_label；
    // QA 响应带 cues 但不带 count，补一个避免在两个快照形状之间做类型断言。
    applyCueSnapshot({ ...res, count: res.cues.length });
    if (res.cues_changed) scheduleDraftSave();
    if (res.focus) {
      play.selected = Math.max(0, res.focus.index - 1);
      setView('review');
      toast(`已定位到第 ${res.focus.index} 条`);
    }
    await refreshQa();
  } catch (err) {
    toast((err as Error).message, 'error');
  }
}


// ---------------------------------------------------------------------------
// 设置 / 引擎配置
// ---------------------------------------------------------------------------

export async function loadSettings(force = false) {
  if (settings.data && !force) return settings.data;
  settings.loading = true;
  settings.error = '';
  try {
    settings.data = await api.getSettings();
    app.settings = settings.data.settings;
    return settings.data;
  } catch (err) {
    settings.error = (err as Error).message;
    logEvent('error', 'settings-load', settings.error);
    return null;
  } finally {
    settings.loading = false;
  }
}

export async function updateSettings(patch: Parameters<typeof api.patchSettings>[0]) {
  try {
    const data = await api.patchSettings(patch);
    settings.data = data;
    app.settings = data.settings;
    await refreshConfig();
    logEvent('info', 'settings-update', JSON.stringify(patch));
    toast('设置已保存');
    return data;
  } catch (err) {
    toast((err as Error).message, 'error');
    logEvent('error', 'settings-update', String(err), patch);
    return null;
  }
}

export async function toggleEngine(key: string, enabled: boolean) {
  const current = settings.data?.engines.find((e) => e.key === key);
  const keys = new Set(settings.data?.settings.enabled_engines ?? []);
  if (enabled) keys.add(key);
  else keys.delete(key);
  // 保持注册表顺序
  const ordered = (settings.data?.engines ?? []).map((e) => e.key).filter((k) => keys.has(k));
  const data = await updateSettings({ enabled_engines: ordered });
  if (data && current) {
    toast(enabled ? `已启用 ${current.label}` : `已停用 ${current.label}`);
  }
}

async function runDownload(
  key: string,
  label: string,
  start: () => Promise<{ id: string }>,
) {
  if (settings.download?.status === 'running') {
    toast('已有模型正在下载，请等它完成', 'warn');
    return;
  }
  settings.download = beginDownload(key, label);
  logEvent('info', 'engine-download-start', key);
  try {
    const job = await start();
    api.streamJob(job.id, (ev) => {
      const next = reduceDownload(settings.download, key, ev);
      if (!next) return;
      settings.download = next;
      if (ev.type === 'done') {
        toast(`${label} 已就绪`);
        logEvent('info', 'engine-download-done', key);
        void loadSettings(true);
        void refreshConfig();
      }
      if (ev.type === 'error') {
        toast(`下载失败：${next.stage}`, 'error');
        logEvent('error', 'engine-download-failed', key, ev.message);
      }
    });
  } catch (err) {
    settings.download = failedDownload(key, label, (err as Error).message);
    toast((err as Error).message, 'error');
    logEvent('error', 'engine-download-start', key, String(err));
  }
}

export async function downloadEngine(key: string) {
  const info = settings.data?.engines.find((e) => e.key === key);
  await runDownload(key, info?.label ?? key, () => api.downloadEngine(key));
}

/** 可选 VAD 切分器（WhisperSeg）预下载：与引擎下载共用同一条进度通道。 */
export async function downloadVadAsset(key: string) {
  const info = settings.data?.vad_assets?.find((a) => a.key === key);
  await runDownload(key, info?.label ?? key, () => api.downloadVadAsset(key));
}

registerTranslationsBridge({
  app,
  play,
  toast: (...args) => toast(...(args as [string, 'info' | 'warn' | 'error' | undefined, any])),
  refreshCues,
  loadCueHistory,
  scheduleDraftSave,
});

registerTtsBridge({
  app,
  play,
  toast: (...args) => toast(...(args as [string, 'info' | 'warn' | 'error' | undefined, any])),
});
registerExportBridge({
  app,
  aiBridge,
  applyHistoryMeta,
  watchJob,
  toast: (...args) => toast(...(args as [string, 'info' | 'warn' | 'error' | undefined, any])),
});
