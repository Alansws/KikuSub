/**
 * 工作区实时同步观察器（Phase 0 · Step 0.3）：
 *
 * 附着模式下，外部 CLI / Agent 直接修改后端 Session（字幕、译文、QA、章节、词表、
 * 第二版或安全模式）时，前端以 1.5 秒轻量轮询 `/api/workspace/status` 感知版本号
 * 推进，并按域增量拉取最新快照，实现「开着应用就能实时看到 Agent 改片」。
 *
 * 三条交互底线：
 * 1. 窗口不可见时自动暂停轮询，回到前台或获焦时立刻拉一次；
 * 2. 若用户此刻正在文本框内打字，绝不强行覆盖当前输入，改为在底栏展示非阻塞
 *    「外部已更新 · 刷新」按钮，由用户点一下或离开编辑态后手动拉齐；
 * 3. Agent 活动态只以底栏轻量提示条呈现（含操作摘要与可撤回提示），绝不弹窗、
 *    绝不抢焦点；点击可按需跳转到对应句或时间点。
 */

import {
  api,
  type AgentActivity,
  type Cue,
  type WorkspaceRevisions,
  type WorkspaceStatus,
} from './api';
import { loadChapters } from './chapters.svelte';
import { refreshAltReview } from './dualReview.svelte';
import { loadGlossary } from './glossary.svelte';
import {
  app,
  applyCueSnapshot,
  jumpToCue,
  loadTranslations,
  refreshQa,
  seekTo,
  toast,
} from './store.svelte';

const POLL_MS = 1500;
const ACTIVITY_TTL_MS = 45_000;

export const workspaceSync = $state({
  mode: 'standard' as 'standard' | 'sensitive',
  sensitive: false,
  revision: 0,
  activity: null as AgentActivity | null,
  activityVisible: false,
  deferredRefresh: false,
  deferredDomains: [] as string[],
  lastSyncedAt: 0,
});

let timer: number | undefined;
let hideTimer: number | undefined;
let started = false;
let polling = false;
let seenRevs: WorkspaceRevisions | null = null;
let seenMediaId: string | null = null;
let seenActivityAt = 0;

function isUserEditingText(): boolean {
  const el = document.activeElement as HTMLElement | null;
  if (!el || el === document.body) return false;
  if (el.isContentEditable) return true;
  if (el.tagName === 'TEXTAREA') {
    const area = el as HTMLTextAreaElement;
    return !area.readOnly && !area.disabled;
  }
  if (el.tagName === 'INPUT') {
    const input = el as HTMLInputElement;
    if (input.readOnly || input.disabled) return false;
    return ['text', 'search', 'email', 'number', 'password', 'url'].includes(input.type);
  }
  return false;
}

function cuesEqual(a: Cue[], b: Cue[]): boolean {
  if (a.length !== b.length) return false;
  for (let i = 0; i < a.length; i += 1) {
    if (a[i].start !== b[i].start || a[i].end !== b[i].end || a[i].text !== b[i].text) {
      return false;
    }
  }
  return true;
}

function scheduleHideActivity(): void {
  if (hideTimer !== undefined) window.clearTimeout(hideTimer);
  hideTimer = window.setTimeout(() => {
    workspaceSync.activityVisible = false;
  }, ACTIVITY_TTL_MS);
}

function recordActivity(activity: AgentActivity | null): void {
  if (!activity || !activity.at) return;
  if (activity.at <= seenActivityAt) return;
  seenActivityAt = activity.at;
  workspaceSync.activity = activity;
  workspaceSync.activityVisible = true;
  scheduleHideActivity();
}

async function syncCuesIfChanged(editing: boolean): Promise<boolean> {
  const snap = await api.getCues();
  const sameContent =
    cuesEqual(app.cues, snap.cues) &&
    app.canUndo === snap.can_undo &&
    app.canRedo === snap.can_redo &&
    app.undoLabel === (snap.undo_label ?? app.undoLabel) &&
    app.redoLabel === (snap.redo_label ?? app.redoLabel);
  if (sameContent) return false;
  if (editing) {
    if (!workspaceSync.deferredDomains.includes('cues')) {
      workspaceSync.deferredDomains = [...workspaceSync.deferredDomains, 'cues'];
    }
    workspaceSync.deferredRefresh = true;
    return false;
  }
  applyCueSnapshot(snap);
  return true;
}

async function syncMediaSwitch(mediaId: string): Promise<void> {
  try {
    app.media = await api.getMedia(mediaId);
  } catch {
    return;
  }
  const snap = await api.getCues();
  applyCueSnapshot(snap);
  await Promise.allSettled([
    loadTranslations({ keepPref: true }),
    refreshQa(),
    loadChapters(true),
    loadGlossary(app.media?.path ?? '', true),
    refreshAltReview(),
  ]);
}

async function applyStatus(status: WorkspaceStatus): Promise<void> {
  workspaceSync.mode = status.mode;
  workspaceSync.sensitive = Boolean(status.sensitive);
  workspaceSync.revision = status.workspace_revision;

  if (seenRevs === null) {
    seenRevs = { ...status.revisions };
    seenMediaId = status.media_id ?? null;
    if (status.agent_activity && Date.now() / 1000 - status.agent_activity.at < 30) {
      recordActivity(status.agent_activity);
    }
    // 首次同步时若服务端字幕条数与本地不同（例如打开前 CLI 已经写入），立即对齐一次。
    if (status.cue_count !== app.cues.length && !isUserEditingText()) {
      await syncCuesIfChanged(false);
    }
    return;
  }

  recordActivity(status.agent_activity);

  const prev = seenRevs;
  const next = status.revisions;
  const mediaChanged = Boolean(status.media_id && status.media_id !== (app.media?.id ?? seenMediaId));
  seenRevs = { ...next };
  seenMediaId = status.media_id ?? null;

  if (mediaChanged && status.media_id) {
    await syncMediaSwitch(status.media_id);
    workspaceSync.lastSyncedAt = Date.now();
    return;
  }

  const editing = isUserEditingText();
  const tasks: Promise<unknown>[] = [];
  let touched = false;

  if (next.cues > prev.cues) {
    tasks.push(
      syncCuesIfChanged(editing).then((changed) => {
        if (changed) touched = true;
      }),
    );
  }
  if (next.translations > prev.translations) {
    if (editing) {
      if (!workspaceSync.deferredDomains.includes('translations')) {
        workspaceSync.deferredDomains = [...workspaceSync.deferredDomains, 'translations'];
      }
      workspaceSync.deferredRefresh = true;
    } else {
      tasks.push(
        loadTranslations({ keepPref: true }).then(() => {
          touched = true;
        }),
      );
    }
  }
  if (next.qa > prev.qa) {
    tasks.push(
      refreshQa().then(() => {
        touched = true;
      }),
    );
  }
  if (next.chapters > prev.chapters) {
    tasks.push(
      loadChapters(true).then(() => {
        touched = true;
      }),
    );
  }
  if (next.glossary > prev.glossary) {
    tasks.push(
      loadGlossary(app.media?.path ?? '', true).then(() => {
        touched = true;
      }),
    );
  }
  if (next.alt > prev.alt) {
    tasks.push(
      refreshAltReview().then(() => {
        touched = true;
      }),
    );
  }

  if (tasks.length) {
    await Promise.allSettled(tasks);
    if (touched) workspaceSync.lastSyncedAt = Date.now();
  }
}

export async function pollWorkspaceOnce(): Promise<void> {
  if (!app.connected || polling) return;
  polling = true;
  try {
    const status = await api.workspaceStatus();
    await applyStatus(status);
  } catch {
    /* 单次轮询失败静默跳过，下个周期重试 */
  } finally {
    polling = false;
  }
}

/** 用户在输入框编辑期间暂缓的外部更新，手动点击后立即拉齐。 */
export async function flushDeferredSync(): Promise<void> {
  const domains = [...workspaceSync.deferredDomains];
  workspaceSync.deferredRefresh = false;
  workspaceSync.deferredDomains = [];
  try {
    if (domains.includes('cues') || domains.length === 0) {
      applyCueSnapshot(await api.getCues());
    }
    if (domains.includes('translations')) {
      await loadTranslations({ keepPref: true });
    }
    workspaceSync.lastSyncedAt = Date.now();
    toast('已同步最新外部改动');
  } catch (err) {
    toast(`同步失败：${(err as Error).message}`, 'error');
  }
}

export function dismissAgentActivity(): void {
  workspaceSync.activityVisible = false;
  if (hideTimer !== undefined) window.clearTimeout(hideTimer);
  hideTimer = undefined;
}

/** 点击底栏 Agent 动态芯片时跳转到其影响的句或时间点。 */
export function focusAgentActivity(): void {
  const act = workspaceSync.activity;
  if (!act) return;
  if (act.focus_index !== null && act.focus_index >= 0 && act.focus_index < app.cues.length) {
    jumpToCue(act.focus_index, { seek: true });
    return;
  }
  if (act.focus_time !== null && act.focus_time >= 0) {
    seekTo(act.focus_time);
  }
}

export function startWorkspaceSync(): void {
  if (started) return;
  started = true;
  const kick = () => {
    if (document.visibilityState === 'visible') void pollWorkspaceOnce();
  };
  timer = window.setInterval(kick, POLL_MS);
  document.addEventListener('visibilitychange', kick);
  window.addEventListener('focus', kick);
  void pollWorkspaceOnce();
}

export function stopWorkspaceSync(): void {
  if (timer !== undefined) window.clearInterval(timer);
  if (hideTimer !== undefined) window.clearTimeout(hideTimer);
  timer = undefined;
  hideTimer = undefined;
  started = false;
  seenRevs = null;
  seenMediaId = null;
  seenActivityAt = 0;
}
