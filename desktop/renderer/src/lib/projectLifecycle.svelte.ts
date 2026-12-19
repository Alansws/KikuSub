/**
 * 工程生命周期编排（切工程 / 退出冲刷 / 删工程清理 / 播放头同步）。
 *
 * 零循环依赖设计（同 `exportStore.svelte.ts::registerExportBridge`）：
 * 只静态依赖底层零环模块（`./api`、`./cueDraftCommit`、`./recentProjects`、`./aiBridge`），
 * 通过 `registerProjectLifecycleBridge` 由 `store.svelte.ts` 注入状态引用，
 * 通过 `registerProjectResetHook` 收集各子 Store 的重置回调。
 */

import { api } from './api';
import { aiBridge } from './aiBridge';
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

let bridge: ProjectLifecycleBridge | null = null;
const resetHooks: Array<() => void> = [];

export function registerProjectLifecycleBridge(next: ProjectLifecycleBridge): void {
  bridge = next;
}

export function registerProjectResetHook(fn: () => void): void {
  if (!resetHooks.includes(fn)) resetHooks.push(fn);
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

export function deps(): ProjectLifecycleBridge {
  if (!bridge) {
    throw new Error('project lifecycle bridge 尚未注册（应由 store.svelte.ts 初始化）');
  }
  return bridge;
}

/** 换片前把轨偏好写回、把未落盘的草稿刷一次（服务端也有自动保存，这里只是快一步）。 */
export async function flushDraftBeforeSwitch(nextPath: string): Promise<void> {
  const d = deps();
  const prevPath = d.app.media?.path || '';
  if (prevPath && prevPath !== nextPath) {
    writeMediaTrackPref(prevPath, { track: d.app.track, lang: d.app.trackLang });
    if (d.app.cues.length > 0 && d.hasPendingDraft()) {
      await d.saveDraft({ silent: true });
    }
  }
  d.clearDraftTimer();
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
  if (mode === 'delete') {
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
