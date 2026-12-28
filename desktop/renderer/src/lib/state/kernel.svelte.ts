/**
 * Layer 0 · 零依赖响应原子核（Package 2A）。
 *
 * 只依赖 `api`、`viewHistory.svelte` 与纯 `.ts` 工具模块；**严禁** import 任何子 Store。
 * 把 `app / play / qa / reviewDraft / tuning / settings / findState` 与横切基础能力
 * （`toast`、`setView`、`refreshConfig`、`schedulePlayheadSync`、草稿保存、工程钩子表、
 * `notifyHistoryDirty`）集中在这里，彻底消除全部 5 个 `register*Bridge`。
 */

import {
  api,
  logEvent,
  type AppSettings,
  type Cue,
  type CueSnapshot,
  type DraftInfo,
  type EngineInfo,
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
} from '../api';
import type { DownloadProgress } from '../downloadState';
import { writeMediaTrackPref } from '../mediaTrackPrefs';
import { markExplicitJump } from '../reviewViewport';
import type { ThemeId } from '../themes';
import { cleanToastText, createToast, toastClearTimer, toastSetTimer } from '../toast';
import type { SliceRequest } from '../transcribeSlice';
import { leaveView, recordViewVisit } from '../viewHistory.svelte';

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
  | 'settings'
  | 'lexicon'
  | 'style'
  | 'glossary';

export interface AppConfig {
  version: string;
  device: string;
  total_ram_gb?: number;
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
  /** 工程隐私模式：standard / sensitive。 */
  mode: 'standard' as 'standard' | 'sensitive',

  // 数据
  config: null as AppConfig | null,
  settings: null as AppSettings | null,
  media: null as MediaInfo | null,
  /** 上次工程打不开（盘拔出 / NAS 掉线）：不删记录，导入页给「离线」卡片。 */
  lastSessionOffline: null as { path: string; at: number } | null,
  cues: [] as Cue[],
  /** 每次服务端字幕快照落地都自增：检查器据此刷新编辑框。 */
  cuesRevision: 0,
  /** 译文轨每次重新加载都自增：检查器据此刷新译文编辑框。 */
  translationsRevision: 0,
  reviewSource: null as ReviewSource | null,
  canUndo: false,
  canRedo: false,
  undoLabel: '',
  redoLabel: '',
  undoAt: 0,
  redoAt: 0,
  track: ((typeof localStorage !== 'undefined' && localStorage.getItem('kikusub.track')) ||
    'source') as TrackMode,
  trackLang: ((typeof localStorage !== 'undefined' && localStorage.getItem('kikusub.trackLang')) ||
    'zh-Hans') as string,
  translations: {} as Record<string, TranslationTrack>,
  report: null as ReportData | null,
  bookmark: null as ReviewBookmark | null,
  uncertain: [] as UncertainFlag[],
  lastSavedPath: '' as string,
  lastExportPath: '' as string,

  // 任务
  job: null as JobSnapshot | null,
  jobKind: '' as '' | 'transcribe' | 'proxy' | 'export',
  jobMeta: null as null | {
    scope: 'full' | 'range';
    apply: 'replace' | 'append' | 'replace_range';
    origin: 'transcribe' | 'review';
    start: number;
    end: number;
    label: string;
  },
  slice: null as null | SliceRequest,

  // 提示
  toast: '',
  toastKind: 'info' as 'info' | 'warn' | 'error',
  toastAction: null as null | { label: string; run: () => void },
  busy: false,
});

export const play = $state({
  time: 0,
  playing: false,
  stalled: false,
  selected: 0,
  duration: 0,
  seekNonce: 0,
  focus: null as { start: number; end: number; nonce: number } | null,
  stopAt: 0,
  playAfterSeek: false,
  selectNonce: 0,
  editNonce: 0,
});

export const findState = $state({
  open: false,
  query: '',
  replacement: '',
  caseSensitive: false,
  pos: 0,
  focusNonce: 0,
});

export const tuning = $state({
  schema: null as {
    key: string;
    groups: { group: string; params: ParamSpec[] }[];
    defaults: Record<string, number | boolean | string>;
  }[] | null,
  values: {} as Record<string, Record<string, number | boolean | string>>,
  presets: [] as { name: string; engine: string | null }[],
  activePreset: '',
  activePresetEngine: '',
  loading: false,
});

export const settings = $state({
  data: null as SettingsPayload | null,
  loading: false,
  error: '',
  download: null as DownloadProgress | null,
});

export const qa = $state({
  open: false,
  floating:
    typeof localStorage !== 'undefined' && localStorage.getItem('kikusub.qaFloating') === '1',
  payload: null as Record<string, any> | null,
  loading: false,
});

export const reviewDraft = $state({
  exists: false,
  path: '',
  count: 0,
  saved_at: 0,
  saving: false,
  restoring: false,
});

// ---------------------------------------------------------------- toast
const toastCtl = createToast(app, toastSetTimer, toastClearTimer, cleanToastText);

export const toast = (
  message: string,
  kind: 'info' | 'warn' | 'error' = 'info',
  action: { label: string; run: () => void } | null = null,
) => toastCtl.show(message, kind, action);

export const runToastAction = () => toastCtl.runAction();

// ---------------------------------------------------------------- 历史脏通知钩子（L3 historyStore 注册）
type HistoryDirtyFn = (force?: boolean) => void;
let historyDirtyListener: HistoryDirtyFn | null = null;

export function onHistoryDirty(fn: HistoryDirtyFn): void {
  historyDirtyListener = fn;
}

/** `force=true` 用于 patchTranslation 等不返回 CueSnapshot 的写操作，强制刷新 ⌘Z 标签。 */
export function notifyHistoryDirty(force = false): void {
  historyDirtyListener?.(force);
}

// ---------------------------------------------------------------- 工程重置/水合钩子表
const resetHooks: Array<() => void> = [];
const hydrateHooks: Array<() => void> = [];

export function registerProjectResetHook(fn: () => void): void {
  if (!resetHooks.includes(fn)) resetHooks.push(fn);
}

export function registerProjectHydrateHook(fn: () => void): void {
  if (!hydrateHooks.includes(fn)) hydrateHooks.push(fn);
}

export function runProjectResetHooks(): void {
  for (const fn of resetHooks) {
    try {
      fn();
    } catch {
      // 单个子 Store 清理异常不阻断后续状态重置
    }
  }
}

export function runProjectHydrateHooks(): void {
  for (const fn of hydrateHooks) {
    try {
      fn();
    } catch {
      // 单个子 Store 水合回调异常不阻断工程切换
    }
  }
}

// ---------------------------------------------------------------- 播放头同步
const PLAYHEAD_SYNC_INTERVAL_MS = 2500;
let lastSyncedPlayhead = -1;
let lastPlayheadSyncAt = 0;

export function markPlayheadSynced(timeSec: number): void {
  lastSyncedPlayhead = timeSec;
  lastPlayheadSyncAt = Date.now();
}

export function resetPlayheadSync(): void {
  lastSyncedPlayhead = -1;
  lastPlayheadSyncAt = 0;
}

export function schedulePlayheadSync(
  timeSec: number,
  opts: { immediate?: boolean } = {},
): void {
  if (!app.media || !Number.isFinite(timeSec)) return;
  const clamped = Math.max(0, timeSec);
  const now = Date.now();
  const delta = Math.abs(clamped - lastSyncedPlayhead);
  const minDelta = opts.immediate ? 0.1 : 0.5;
  if (lastSyncedPlayhead >= 0 && delta < minDelta) return;
  if (!opts.immediate && now - lastPlayheadSyncAt < PLAYHEAD_SYNC_INTERVAL_MS) return;

  lastSyncedPlayhead = clamped;
  lastPlayheadSyncAt = now;
  void api
    .setTrackPref({
      track_pref: { track: app.track, lang: app.trackLang },
      playhead: clamped,
    })
    .catch(() => {
      // 后台轻量同步失败不打扰用户
    });
}

// ---------------------------------------------------------------- 导航与定位
export function setView(view: View, opts: { recordHistory?: boolean } = {}) {
  if (view === app.view) return;
  leaveView(app.view);
  app.view = view;
  recordViewVisit(view, opts);
  app.inspectorOpen = view === 'review' && !app.compact;
  if (view !== 'review' && !qa.floating) {
    qa.open = false;
    app.inspectorTab = 'cue';
  }
}

export function seekTo(time: number, opts: { stopAt?: number; play?: boolean } = {}) {
  play.time = Math.max(0, time);
  play.stopAt = opts.stopAt ?? 0;
  play.playAfterSeek = Boolean(opts.play);
  play.seekNonce += 1;
  schedulePlayheadSync(play.time);
}

export function focusRange(start: number, end: number) {
  const s = Math.max(0, Math.min(start, end));
  const e = Math.max(s + 0.05, Math.max(start, end));
  markExplicitJump(app.media?.path ?? '');
  play.focus = { start: s, end: e, nonce: (play.focus?.nonce ?? 0) + 1 };
  seekTo(s);
}

export function previewRange(start: number, end: number) {
  seekTo(start + 0.02, { stopAt: end, play: true });
}

export function jumpToCue(index: number, opts: { seek?: boolean } = {}) {
  const cue = app.cues[index];
  if (!cue) return;
  play.selected = index;
  if (opts.seek !== false) seekTo(cue.start + 0.02);
  play.selectNonce += 1;
}

export function applyHistoryMeta(data: CueSnapshot) {
  app.canUndo = data.can_undo;
  app.canRedo = data.can_redo;
  if (data.undo_label !== undefined) app.undoLabel = data.undo_label;
  if (data.redo_label !== undefined) app.redoLabel = data.redo_label;
  if (data.undo_at !== undefined) app.undoAt = data.undo_at;
  if (data.redo_at !== undefined) app.redoAt = data.redo_at;
  notifyHistoryDirty(false);
}

export async function refreshConfig() {
  try {
    app.config = await api.config();
    app.settings = app.config.settings ?? app.settings;
  } catch (err) {
    logEvent('warn', 'config-refresh', String(err));
  }
}

export function engineEnabled(key: string): boolean {
  const fromSettings = app.settings?.enabled_engines;
  if (Array.isArray(fromSettings)) return fromSettings.includes(key);
  return app.config?.engines.some((e) => e.key === key && e.enabled) ?? true;
}

// ---------------------------------------------------------------- 草稿暂存
let draftTimer: number | undefined;
let draftInFlight: Promise<void> | null = null;
let draftAgain = false;
let draftInfoSeq = 0;

export function clearDraftTimer(): void {
  clearTimeout(draftTimer);
  draftTimer = undefined;
  draftAgain = false;
}

export function hasPendingDraft(): boolean {
  return Boolean(draftTimer || draftInFlight || draftAgain);
}

function applyDraftInfo(info: DraftInfo) {
  reviewDraft.exists = info.exists;
  reviewDraft.path = info.path;
  reviewDraft.count = info.count;
  reviewDraft.saved_at = info.saved_at;
}

export async function refreshDraftInfo() {
  if (!app.connected) return;
  const seq = ++draftInfoSeq;
  try {
    const info = await api.getDraft();
    if (seq === draftInfoSeq) applyDraftInfo(info);
  } catch {
    // 草稿状态是辅助信息
  }
}

export function scheduleDraftSave(delay = 1500) {
  if (!app.connected || !app.cues.length) return;
  clearTimeout(draftTimer);
  draftTimer = window.setTimeout(() => {
    void saveDraft({ silent: true });
  }, delay);
}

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
    draftAgain = true;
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

export function persistTrackPref(path: string, pref: { track: TrackMode; lang: string }): void {
  writeMediaTrackPref(path, pref);
}

let historyChaptersListener: (() => Promise<unknown>) | null = null;
export function registerHistoryChaptersSync(fn: () => Promise<unknown>): void {
  historyChaptersListener = fn;
}
export async function refreshHistoryChapters(): Promise<void> {
  if (historyChaptersListener) await historyChaptersListener();
}
