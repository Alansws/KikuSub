/**
 * 工程生命周期编排（切工程 / 退出冲刷 / 删工程清理 / 播放头同步）。
 *
 * 零循环依赖设计（同 `exportStore.svelte.ts::registerExportBridge`）：
 * 只静态依赖底层零环模块（`./api`、`./cueDraftCommit`、`./mediaTrackPrefs`、`./aiBridge`），
 * 通过 `registerProjectLifecycleBridge` 由 `store.svelte.ts` 注入状态引用，
 * 通过 `registerProjectResetHook` 收集各子 Store 的重置回调。
 */

import { api } from './api';
import { setActiveProjectId } from './projectApi';
import { aiBridge } from './aiBridge';
import { flushCueDraft } from './cueDraftCommit';
import { writeMediaTrackPref } from './mediaTrackPrefs';

export interface ProjectLifecycleBridge {
  app: any;
  play: any;
  qa: any;
  cueHistory: any;
  reviewDraft: any;
  clearDraftTimer: () => void;
  hasPendingDraft: () => boolean;
  saveDraft: (opts?: { silent?: boolean }) => Promise<unknown>;
  stopTts: () => void;
  setView: (v: 'import' | 'transcribe' | 'review' | 'export' | 'lexicon' | 'settings') => void;
  refreshCues: () => Promise<unknown>;
  loadTranslations: () => Promise<unknown>;
  refreshQa: () => Promise<unknown>;
  refreshDraftInfo: () => Promise<unknown>;
  resetExportPanel: (options?: { record?: boolean; keepOutDir?: boolean }) => void;
}

const PLAYHEAD_SYNC_INTERVAL_MS = 2500;

let bridge: ProjectLifecycleBridge | null = null;
const resetHooks: Array<() => void> = [];
const hydrateHooks: Array<() => void> = [];
let lastSyncedPlayhead = -1;
let lastPlayheadSyncAt = 0;

export function registerProjectLifecycleBridge(next: ProjectLifecycleBridge): void {
  bridge = next;
}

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

export function deps(): ProjectLifecycleBridge {
  if (!bridge) {
    throw new Error('project lifecycle bridge 尚未注册（应由 store.svelte.ts 初始化）');
  }
  return bridge;
}

/** 切工程或退出前：冲刷未失焦字幕框、同步轨偏好与播放头到后端，并落地待保存草稿。 */
export async function prepareBeforeProjectSwitch(nextPath = ''): Promise<void> {
  const d = deps();
  await flushCueDraft();
  const prevPath = d.app.media?.path || '';
  if (prevPath) {
    const trackPref = { track: d.app.track, lang: d.app.trackLang };
    if (prevPath !== nextPath) {
      writeMediaTrackPref(prevPath, trackPref);
    }
    const curTime = Number.isFinite(d.play.time) ? Math.max(0, Number(d.play.time)) : 0;
    try {
      await api.setTrackPref({ track_pref: trackPref, playhead: curTime });
      lastSyncedPlayhead = curTime;
      lastPlayheadSyncAt = Date.now();
    } catch {
      // 忽略网络错误，不阻塞工程切换或退出
    }
    if (d.app.cues.length > 0 && d.hasPendingDraft()) {
      await d.saveDraft({ silent: true });
    }
  }
  d.clearDraftTimer();
}

export const flushDraftBeforeSwitch = prepareBeforeProjectSwitch;

/** 绑定新工程后：先清空上一部片的子 Store 残留，再恢复新工程的 AI 草稿/模式/播放头基线。 */
export function hydrateAfterProjectBind(bindRes: Record<string, any> | null | undefined): void {
  const d = deps();
  runProjectResetHooks();
  aiBridge.reset();
  const aiDraft = bindRes?.ai_draft ?? bindRes?.restored_ai_draft;
  if (aiDraft && typeof aiDraft === 'object' && Object.keys(aiDraft).length > 0) {
    aiBridge.applyDraft(aiDraft);
  }
  const mode = bindRes?.restored_mode ?? bindRes?.mode;
  if (mode === 'standard' || mode === 'sensitive') {
    d.app.mode = mode;
  }
  lastSyncedPlayhead = Number.isFinite(d.play.time) ? Math.max(0, Number(d.play.time)) : 0;
  lastPlayheadSyncAt = Date.now();
  runProjectHydrateHooks();
}

/** 节流同步播放头与轨偏好到后端（每 2.5s 最多一次，暂停/跳转时可 immediate 立即落盘）。 */
export function schedulePlayheadSync(
  timeSec: number,
  opts: { immediate?: boolean } = {},
): void {
  if (!bridge) return;
  const d = bridge;
  if (!d.app.media || !Number.isFinite(timeSec)) return;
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
      track_pref: { track: d.app.track, lang: d.app.trackLang },
      playhead: clamped,
    })
    .catch(() => {
      // 后台轻量同步失败不打扰用户
    });
}

/** 工程重置或删除后同步清理当前渲染层会话状态，防止旧字幕/译文残留在内存里。 */
export async function syncAfterProjectPurge(
  path: string,
  mode: 'reset' | 'delete',
): Promise<void> {
  const d = deps();
  if (d.app.lastSessionOffline?.path === path) {
    d.app.lastSessionOffline = null;
  }
  if (!d.app.media || d.app.media.path !== path) return;
  d.clearDraftTimer();
  runProjectResetHooks();
  aiBridge.reset();
  d.resetExportPanel({ record: false });
  d.app.bookmark = null;
  d.app.uncertain = [];
  d.app.cues = [];
  d.app.translations = {};
  d.app.reviewSource = null;
  d.app.canUndo = false;
  d.app.canRedo = false;
  d.app.undoLabel = '';
  d.app.redoLabel = '';
  d.cueHistory.items = [];
  d.cueHistory.cursor = -1;
  d.cueHistory.open = false;
  d.qa.payload = null;
  d.qa.open = false;
  d.reviewDraft.exists = false;
  d.reviewDraft.path = '';
  d.reviewDraft.count = 0;
  d.reviewDraft.saved_at = 0;
  d.play.time = 0;
  d.play.playing = false;
  d.play.selected = 0;
  d.play.stopAt = 0;
  d.play.focus = null;
  lastSyncedPlayhead = -1;
  lastPlayheadSyncAt = 0;
  if (mode === 'delete') {
    setActiveProjectId('');
    d.stopTts();
    d.app.media = null;
    d.app.report = null;
    d.app.lastSavedPath = '';
    d.app.lastExportPath = '';
    d.setView('import');
  } else {
    await Promise.all([
      d.refreshCues(),
      d.loadTranslations(),
      d.refreshQa(),
      d.refreshDraftInfo(),
    ]);
  }
}
