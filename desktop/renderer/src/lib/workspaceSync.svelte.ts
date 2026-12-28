/**
 * 工作区实时同步观察器（Phase 0 · Step 0.3 + Phase 4 · Step 4.2）：
 *
 * 附着模式下，外部 CLI / Agent 直接修改后端 Session（字幕、译文、QA、章节、词表、
 * 第二版或安全模式）或发起转写 / 本地批处理任务时，前端以 1.5 秒轻量轮询
 * `/api/workspace/status` 感知版本号推进、任务遥测与 500 条环形活动时间线。
 *
 * 三条交互底线：
 * 1. 窗口不可见时自动暂停轮询，回到前台或获焦时立刻拉一次；
 * 2. 若用户此刻正在文本框内打字，绝不强行覆盖当前输入，改为在底栏展示非阻塞
 *    「外部已更新 · 刷新」按钮，由用户点一下或离开编辑态后手动拉齐；
 * 3. Agent 实时进度与时间线常驻底栏胶囊 + 可折叠监视抽屉，绝不主动弹窗、绝不抢焦点；
 *    运行中任务永不因 45 秒计时自动隐藏。
 */

import {
  api,
  SID,
  type ActiveJobTelemetry,
  type ActiveLocalBatchTelemetry,
  type ActiveScope,
  type AgentActivity,
  type AgentTimelineEntry,
  type TranslationTrack,
  type WorkspaceRevisions,
  type WorkspaceStatus,
} from './api';
import type { GlobalAgentFeed } from './opsApi';
import { getActiveProjectId } from './projectApi';
import {
  removeBackgroundJob,
  syncBackgroundJobsFromStatus,
  upsertBackgroundJob,
} from './backgroundJobs.svelte';
import { loadChapters, refreshChapterCoverage } from './chapters.svelte';
import { coverageSyncPlan, type CueSyncOutcome } from './chapterCoverage';
import { refreshAltReview } from './dualReview.svelte';
import { loadGlossary } from './glossary.svelte';
import { refreshGarble } from './garble.svelte';
import { refreshHandoff } from './handoff.svelte';
import { registerProjectHydrateHook, registerProjectResetHook } from './projectLifecycle.svelte';
import { registerHistorySyncCallback } from './historyStore.svelte';
import {
  app,
  applyCueSnapshot,
  jumpToCue,
  loadTranslations,
  refreshDraftInfo,
  refreshQa,
  reviewDraft,
  seekTo,
  setView,
  toast,
} from './store.svelte';
import {
  cueMetaEqual,
  cuesEqual,
  mergeAgentTimeline,
  mergeGlobalAgentFeed,
  translationsEqual,
} from './workspaceSyncHelpers';
import {
  acquireWorkspaceSocket,
  ensureWorkspaceSocket,
  onWorkspaceEvent,
  reconnectWorkspaceSocket,
  releaseWorkspaceSocket,
  workspaceSocket,
} from './workspaceSocket.svelte';

/** WS 断连时的降级轮询间隔（正常连通时不触发定时轮询）。 */
const FALLBACK_POLL_MS = 8000;
/** 窗口不可见但仍有外部 CLI / 本地批处理任务时的低频保活间隔（省电，同时让 Dock 持续刷新）。 */
const BACKGROUND_POLL_MS = 8000;
const TIMELINE_CAP = 500;

function loadSavedDrawerScope(): 'current' | 'all' {
  try {
    return typeof localStorage !== 'undefined' &&
      localStorage.getItem('kikusub.agentDrawerScope') === 'all'
      ? 'all'
      : 'current';
  } catch {
    return 'current';
  }
}

export const workspaceSync = $state({
  mode: 'standard' as 'standard' | 'sensitive',
  sensitive: false,
  revision: 0,
  activity: null as AgentActivity | null,
  activityVisible: false,
  activeScope: null as ActiveScope | null,
  activeJob: null as ActiveJobTelemetry | null,
  activeJobs: [] as ActiveJobTelemetry[],
  activeLocalBatch: null as ActiveLocalBatchTelemetry | null,
  timeline: [] as AgentTimelineEntry[],
  drawerOpen: false,
  drawerScope: loadSavedDrawerScope(),
  globalTimeline: [] as AgentTimelineEntry[],
  globalActiveJobs: [] as Array<Record<string, any>>,
  otherProjectsActivityCount: 0,
  latestTraceHtml: '',
  cancelling: false,
  cancellingIds: {} as Record<string, boolean>,
  deferredRefresh: false,
  deferredDomains: [] as string[],
  lastSyncedAt: 0,
  historyCursor: -1,
  historySeq: 0,
  historyLimit: 500,
  milestoneCount: 0,
});

let timer: number | undefined;
let wsPollTimer: number | undefined;
let postSwitchTimer: number | undefined;
let globalFeedTimer: number | undefined;
let unsubWs: (() => void) | null = null;
let kickHandler: (() => void) | null = null;
let started = false;
let polling = false;
let pollEpoch = 0;
let pollQueued = false;
let globalFeedInFlight = false;
let globalFeedQueued = false;
let seenRevs: WorkspaceRevisions | null = null;
let seenMediaId: string | null = null;
let seenActivityAt = 0;
let devOverride = false;

export function formatDurationShort(seconds: number | null | undefined): string {
  if (typeof seconds !== 'number' || !Number.isFinite(seconds) || seconds < 0) return '';
  const s = Math.round(seconds);
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  const rem = s % 60;
  if (m < 60) return rem > 0 ? `${m}m${String(rem).padStart(2, '0')}s` : `${m}m`;
  const h = Math.floor(m / 60);
  const rm = m % 60;
  return `${h}h${String(rm).padStart(2, '0')}m`;
}

export function agentTaskLabel(kind: string): string {
  switch (kind) {
    case 'local_translate':
      return '本地翻译';
    case 'local_polish':
      return '本地润色';
    case 'local_arbitrate':
      return '本地仲裁';
    case 'local_anomaly_scan':
      return '本地巡检';
    case 'dual':
      return '双引擎转写';
    case 'transcribe':
      return '转写';
    case 'export':
      return '导出成片';
    case 'proxy':
      return '压制代理';
    case 'compare':
      return '另一引擎复核';
    case 'ai-polish':
      return 'AI 润色';
    case 'ai-translate':
      return 'AI 翻译';
    case 'download':
      return '下载模型/资源';
    case 'script-align':
      return '台本对齐';
    default:
      return kind || '后台任务';
  }
}

export function isAgentTaskRunning(): boolean {
  const lb = workspaceSync.activeLocalBatch;
  if (lb && (lb.status === 'running' || lb.status === 'cancelling')) return true;
  if (workspaceSync.activeJobs.some((j) => j.status === 'running' || j.status === 'queued' || j.status === 'cancelling')) {
    return true;
  }
  const job = workspaceSync.activeJob;
  if (job && (job.status === 'running' || job.status === 'queued' || job.status === 'cancelling')) {
    return true;
  }
  return false;
}

function setCancellingId(id: string, on: boolean): void {
  const next = { ...workspaceSync.cancellingIds };
  if (on) next[id] = true;
  else delete next[id];
  workspaceSync.cancellingIds = next;
  workspaceSync.cancelling = Object.keys(next).length > 0;
}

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

function mergeTimeline(incoming: AgentTimelineEntry[] | undefined): void {
  const next = mergeAgentTimeline(workspaceSync.timeline, incoming, TIMELINE_CAP);
  if (next !== workspaceSync.timeline) {
    workspaceSync.timeline = next;
  }
}

function recordActivity(activity: AgentActivity | null): void {
  if (!activity || !activity.at) return;
  if (activity.at > seenActivityAt || !workspaceSync.activity) {
    seenActivityAt = Math.max(seenActivityAt, activity.at);
    workspaceSync.activity = activity;
    workspaceSync.activityVisible = true;
  }
}

/** 把一个域记进「待用户确认后拉齐」的队列，并点亮底栏提示。 */
function markDeferred(domain: string): void {
  if (!workspaceSync.deferredDomains.includes(domain)) {
    workspaceSync.deferredDomains = [...workspaceSync.deferredDomains, domain];
  }
  workspaceSync.deferredRefresh = true;
}

/**
 * 拉一次字幕并与本地比对。
 *
 * 返回值是三态而不是布尔：调用方（覆盖率刷新）必须能区分「内容真的来自外部、被我推迟了」
 * 与「内容和本地一样、这次只是用户自己在文本框里改的」——后者绝不能弹「外部已更新 · 刷新」。
 */
async function syncCuesIfChanged(editing: boolean, epoch: number): Promise<CueSyncOutcome> {
  const snap = await api.getCues();
  if (epoch !== pollEpoch) return 'stale';
  const sameContent =
    cuesEqual(app.cues, snap.cues) &&
    cueMetaEqual(
      { uncertain: app.uncertain, bookmark: app.bookmark, reviewSource: app.reviewSource },
      {
        uncertain: snap.uncertain ?? [],
        bookmark: snap.bookmark ?? null,
        reviewSource: snap.review_source ?? null,
      },
    ) &&
    app.canUndo === snap.can_undo &&
    app.canRedo === snap.can_redo &&
    app.undoLabel === (snap.undo_label ?? app.undoLabel) &&
    app.redoLabel === (snap.redo_label ?? app.redoLabel);
  if (sameContent) return 'unchanged';
  if (editing) {
    markDeferred('cues');
    return 'deferred';
  }
  applyCueSnapshot(snap, { skipDraft: true });
  return 'applied';
}

/**
 * 拉一次平行译文并与本地比对，避免用户自改译文触发「外部已更新 · 刷新」。
 */
async function syncTranslationsIfChanged(editing: boolean, epoch: number): Promise<CueSyncOutcome> {
  const data = await api.getTranslations();
  if (epoch !== pollEpoch) return 'stale';
  if (translationsEqual(app.translations, data.items)) return 'unchanged';
  if (editing) {
    markDeferred('translations');
    return 'deferred';
  }
  const map: Record<string, TranslationTrack> = {};
  for (const item of data.items) map[item.lang] = item;
  app.translations = map;
  app.translationsRevision += 1;
  if (app.track !== 'source' && !map[app.trackLang]) app.track = 'source';
  return 'applied';
}

async function syncMediaSwitch(mediaId: string, epoch: number): Promise<void> {
  let media;
  try {
    media = await api.getMedia(mediaId);
  } catch {
    return;
  }
  if (epoch !== pollEpoch) return;
  app.media = media;
  workspaceSync.timeline = [];
  workspaceSync.activity = null;
  workspaceSync.activityVisible = false;
  workspaceSync.deferredRefresh = false;
  workspaceSync.deferredDomains = [];
  // 换片：上一部片的回放页路径必须丢掉，否则「打开最新回放」会指回上一部片。
  workspaceSync.latestTraceHtml = '';
  seenActivityAt = 0;
  const snap = await api.getCues();
  if (epoch !== pollEpoch) return;
  applyCueSnapshot(snap, { skipDraft: true });
  await Promise.allSettled([
    loadTranslations({ keepPref: true }),
    refreshQa(),
    refreshHandoff(),
    refreshGarble(),
    loadChapters(true),
    loadGlossary(true),
    refreshAltReview(),
  ]);
}

export function resetWorkspaceSyncForSwitch(): void {
  pollEpoch += 1;
  pollQueued = false;
  if (wsPollTimer !== undefined) {
    window.clearTimeout(wsPollTimer);
    wsPollTimer = undefined;
  }
  if (postSwitchTimer !== undefined) {
    window.clearTimeout(postSwitchTimer);
    postSwitchTimer = undefined;
  }
  seenMediaId = null;
  seenRevs = null;
  seenActivityAt = 0;
  workspaceSync.timeline = [];
  workspaceSync.activity = null;
  workspaceSync.activityVisible = false;
  workspaceSync.activeScope = null;
  workspaceSync.activeJob = null;
  workspaceSync.activeJobs = [];
  workspaceSync.activeLocalBatch = null;
  workspaceSync.cancellingIds = {};
  workspaceSync.cancelling = false;
  workspaceSync.latestTraceHtml = '';
  workspaceSync.deferredRefresh = false;
  workspaceSync.deferredDomains = [];
  workspaceSync.historyCursor = -1;
  workspaceSync.historySeq = 0;
  workspaceSync.milestoneCount = 0;
}

export function syncAfterProjectSwitch(): void {
  void pollWorkspaceOnce();
  void pollGlobalAgentFeed();
}

registerProjectResetHook(resetWorkspaceSyncForSwitch);
registerProjectHydrateHook(() => {
  syncAfterProjectSwitch();
});
registerHistorySyncCallback(() => pollWorkspaceOnce());

async function applyStatus(status: WorkspaceStatus, epoch: number): Promise<void> {
  if (devOverride || epoch !== pollEpoch) return;
  if (typeof status.workspace_saved_at === 'number' && status.workspace_saved_at > 0 && status.cue_count > 0) {
    reviewDraft.exists = true;
    reviewDraft.count = status.cue_count;
    if (status.workspace_saved_at > reviewDraft.saved_at) {
      reviewDraft.saved_at = status.workspace_saved_at;
    }
  }
  workspaceSync.mode = status.mode;
  workspaceSync.sensitive = Boolean(status.sensitive);
  workspaceSync.revision = status.workspace_revision;
  workspaceSync.activeScope = status.active_scope ?? null;
  const jobs =
    Array.isArray(status.active_jobs) && status.active_jobs.length
      ? status.active_jobs
      : status.active_job
        ? [status.active_job]
        : [];
  workspaceSync.activeJobs = jobs;
  workspaceSync.activeJob = status.active_job ?? jobs[0] ?? null;
  workspaceSync.activeLocalBatch = status.active_local_batch ?? null;
  syncBackgroundJobsFromStatus(status.background_jobs);
  if (typeof status.history_cursor === 'number') workspaceSync.historyCursor = status.history_cursor;
  if (typeof status.history_seq === 'number') workspaceSync.historySeq = status.history_seq;
  if (typeof status.history_limit === 'number') workspaceSync.historyLimit = status.history_limit;
  if (typeof status.milestone_count === 'number') workspaceSync.milestoneCount = status.milestone_count;
  const activeRunIds = new Set(
    jobs
      .filter((j) => j.status === 'running' || j.status === 'queued')
      .map((j) => j.id)
      .filter(Boolean),
  );
  const nextCancelling: Record<string, boolean> = {};
  for (const id of Object.keys(workspaceSync.cancellingIds)) {
    if (activeRunIds.has(id)) nextCancelling[id] = true;
  }
  workspaceSync.cancellingIds = nextCancelling;
  workspaceSync.cancelling = Object.keys(nextCancelling).length > 0;
  // 以服务端为准，**允许清空**：服务端没有可打开的场次时必须把本地旧路径丢掉，
  // 否则换片 / 清理留痕后按钮仍指向上一部片（或已删除的目录）。
  const traceHtml = typeof status.trace_html === 'string' ? status.trace_html : '';
  workspaceSync.latestTraceHtml = traceHtml || status.active_local_batch?.trace_html || '';
  if (Array.isArray(status.agent_timeline)) {
    if (status.agent_timeline.length === 0 && !status.agent_activity) {
      workspaceSync.timeline = [];
    } else {
      mergeTimeline(status.agent_timeline);
    }
  }

  if (seenRevs === null) {
    if (status.agent_activity) {
      recordActivity(status.agent_activity);
    }
    if (isAgentTaskRunning() || workspaceSync.timeline.length > 0 || workspaceSync.activeScope) {
      workspaceSync.activityVisible = true;
    }
    if (app.busy) {
      if (postSwitchTimer !== undefined) window.clearTimeout(postSwitchTimer);
      postSwitchTimer = window.setTimeout(() => {
        postSwitchTimer = undefined;
        void pollWorkspaceOnce();
      }, 250);
      return;
    }
    seenRevs = { ...status.revisions };
    seenMediaId = status.media_id ?? null;
    // 首次同步时若服务端字幕条数与本地不同（例如打开前 CLI 已经写入），立即对齐一次。
    if (status.cue_count !== app.cues.length && !isUserEditingText()) {
      const outcome = await syncCuesIfChanged(false, epoch);
      if (epoch !== pollEpoch || outcome === 'stale') return;
      // 覆盖率是字幕的派生量：字幕刚被外部对齐，章节徽标也得跟上，
      // 否则首屏就是「字幕 12 句、章节 0 句」（章节还没加载时这里是空操作）。
      await refreshChapterCoverage();
      if (epoch !== pollEpoch) return;
    } else if (
      // 条数对得上，覆盖率仍可能是旧的：典型是「先建章 → 再转写落库」（章节表首轮只有 0 句）
      // 或「先转写 → 再粘外部译稿」（待译 / 已译计数）。这时 `cues_rev` 早就涨过了，
      // 首轮不补这一次，下一轮 `seenRevs` 一推进就再也不会刷。
      // 有内容才刷：空片不必为 0 句 0 译去打一次请求。
      !isUserEditingText() &&
      (status.cue_count > 0 || (status.revisions?.translations ?? 0) > 0)
    ) {
      await refreshChapterCoverage();
      if (epoch !== pollEpoch) return;
    }
    if (app.media) void refreshHandoff();
    return;
  }

  recordActivity(status.agent_activity);
  if (isAgentTaskRunning()) {
    workspaceSync.activityVisible = true;
  }

  const prev = seenRevs;
  const next = status.revisions;
  const mediaChanged = Boolean(status.media_id && status.media_id !== (app.media?.id ?? seenMediaId));
  if (epoch !== pollEpoch) return;
  seenRevs = { ...next };
  seenMediaId = status.media_id ?? null;

  if (mediaChanged && status.media_id) {
    await syncMediaSwitch(status.media_id, epoch);
    if (epoch !== pollEpoch) return;
    workspaceSync.lastSyncedAt = Date.now();
    return;
  }

  const editing = isUserEditingText();
  const tasks: Promise<unknown>[] = [];
  let touched = false;

  const cuesAdvanced = next.cues > prev.cues;
  const translationsAdvanced = next.translations > prev.translations;
  const qaAdvanced = next.qa > prev.qa;
  const chaptersAdvanced = next.chapters > prev.chapters;

  // 字幕这一路要先把「到底是不是外部改动」问清楚，覆盖率才能决定跟着刷新还是跟着推迟。
  // 收成一个可等待的 promise 挂到 tasks 里，不额外增加往返，也不阻塞其它域。
  let cuesOutcome: CueSyncOutcome = 'unchanged';
  const cuesTask: Promise<void> = cuesAdvanced
    ? syncCuesIfChanged(editing, epoch).then((outcome) => {
        if (epoch !== pollEpoch || outcome === 'stale') {
          cuesOutcome = 'stale';
          return;
        }
        cuesOutcome = outcome;
        if (outcome === 'applied') {
          touched = true;
          void refreshDraftInfo();
          void refreshGarble();
        }
      })
    : Promise.resolve();
  if (cuesAdvanced) tasks.push(cuesTask);

  let translationsOutcome: CueSyncOutcome = 'unchanged';
  const translationsTask: Promise<void> = translationsAdvanced
    ? syncTranslationsIfChanged(editing, epoch).then((outcome) => {
        if (epoch !== pollEpoch || outcome === 'stale') {
          translationsOutcome = 'stale';
          return;
        }
        translationsOutcome = outcome;
        if (outcome === 'applied') touched = true;
      })
    : Promise.resolve();
  if (translationsAdvanced) tasks.push(translationsTask);
  if (qaAdvanced) {
    tasks.push(
      Promise.allSettled([refreshQa(), refreshHandoff(), refreshGarble()]).then(() => {
        touched = true;
      }),
    );
  }
  if (chaptersAdvanced) {
    tasks.push(
      loadChapters(true).then(() => {
        touched = true;
      }),
    );
  }
  // 覆盖率是 cues 的派生量（后端每次 GET /api/chapters 现算，不缓存）：字幕 / 译文 / 质检
  // 推进时章节修订号并不动，所以这里必须单独触发一次「只合并 coverage」的刷新，
  // 否则 Agent 分章转录完成后章节徽标永远停在「0 句」。
  // 判断放在 cuesTask / translationsTask 之后：只有字幕或译文**真的因外部改动**被推迟时
  // 才连覆盖率一起推迟；用户自己在输入框里改内容（unchanged）只刷新派生字段，绝不弹「外部已更新」。
  if (!chaptersAdvanced && (cuesAdvanced || translationsAdvanced || qaAdvanced)) {
    tasks.push(
      Promise.all([cuesTask, translationsTask]).then(() => {
        const plan = coverageSyncPlan({
          cuesAdvanced,
          translationsAdvanced,
          qaAdvanced,
          chaptersAdvanced,
          editing,
          cuesOutcome,
          translationsOutcome,
        });
        if (plan === 'defer') markDeferred('chapters');
        else if (plan === 'refresh') return refreshChapterCoverage();
        return undefined;
      }),
    );
  }
  if (next.glossary > prev.glossary) {
    tasks.push(
      loadGlossary(true).then(() => {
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
    if (epoch !== pollEpoch) return;
    if (touched) workspaceSync.lastSyncedAt = Date.now();
  }
  if (epoch !== pollEpoch) return;
  if (!editing && workspaceSync.deferredRefresh) {
    void flushDeferredSync({ silent: true });
  }
}

export async function pollWorkspaceOnce(): Promise<void> {
  if (!app.connected || devOverride) return;
  if (polling) {
    pollQueued = true;
    return;
  }
  polling = true;
  const epoch = pollEpoch;
  try {
    const status = await api.workspaceStatus({ timelineLimit: 500 });
    if (epoch !== pollEpoch) return;
    await applyStatus(status, epoch);
  } catch {
    /* 单次轮询失败静默跳过，下个周期重试 */
  } finally {
    polling = false;
    if (pollQueued && app.connected && !devOverride) {
      pollQueued = false;
      void pollWorkspaceOnce();
    }
  }
}

function scheduleWorkspacePoll(): void {
  if (wsPollTimer !== undefined) window.clearTimeout(wsPollTimer);
  wsPollTimer = window.setTimeout(() => {
    wsPollTimer = undefined;
    void pollWorkspaceOnce();
  }, 80);
}

export async function pollGlobalAgentFeed(): Promise<void> {
  if (!app.connected || devOverride) return;
  if (globalFeedInFlight) {
    globalFeedQueued = true;
    return;
  }
  globalFeedInFlight = true;
  try {
    const feed: GlobalAgentFeed = await api.globalAgentFeed(80);
    const next = mergeGlobalAgentFeed(workspaceSync.globalTimeline, feed.entries, 100);
    if (next !== workspaceSync.globalTimeline) {
      workspaceSync.globalTimeline = next;
    }
    workspaceSync.globalActiveJobs = Array.isArray(feed.active_jobs) ? feed.active_jobs : [];
  } catch {
    /* 全局动态拉取失败静默跳过 */
  } finally {
    globalFeedInFlight = false;
    if (globalFeedQueued && app.connected && !devOverride) {
      globalFeedQueued = false;
      void pollGlobalAgentFeed();
    }
  }
}

function scheduleGlobalFeedPoll(): void {
  if (globalFeedTimer !== undefined) window.clearTimeout(globalFeedTimer);
  globalFeedTimer = window.setTimeout(() => {
    globalFeedTimer = undefined;
    void pollGlobalAgentFeed();
  }, 250);
}

export function setAgentDrawerScope(scope: 'current' | 'all'): void {
  workspaceSync.drawerScope = scope;
  try {
    if (typeof localStorage !== 'undefined') {
      localStorage.setItem('kikusub.agentDrawerScope', scope);
    }
  } catch {
    /* ignore */
  }
  if (scope === 'all') {
    workspaceSync.otherProjectsActivityCount = 0;
    void pollGlobalAgentFeed();
  }
}

/** 用户在输入框编辑期间暂缓的外部更新，手动点击或离开编辑态后立即拉齐。 */
export async function flushDeferredSync(opts: { silent?: boolean } = {}): Promise<void> {
  const epoch = pollEpoch;
  const domains = [...workspaceSync.deferredDomains];
  workspaceSync.deferredRefresh = false;
  workspaceSync.deferredDomains = [];
  try {
    if (domains.includes('cues') || domains.length === 0) {
      const snap = await api.getCues();
      if (epoch !== pollEpoch) return;
      applyCueSnapshot(snap, { skipDraft: true });
      void refreshDraftInfo();
    }
    if (domains.includes('translations')) {
      await loadTranslations({ keepPref: true });
      if (epoch !== pollEpoch) return;
    }
    // 字幕 / 译文拉齐之后，章节覆盖率（派生量）也必须跟着拉一次，
    // 否则「外部已更新 · 刷新」只修好了表格、章节徽标还是旧的。
    if (domains.includes('chapters') || domains.includes('cues') || domains.includes('translations')) {
      await refreshChapterCoverage();
      if (epoch !== pollEpoch) return;
    }
    if (epoch !== pollEpoch) return;
    workspaceSync.lastSyncedAt = Date.now();
    if (!opts.silent) toast('已同步最新外部改动');
  } catch (err) {
    if (epoch !== pollEpoch) return;
    workspaceSync.deferredRefresh = true;
    workspaceSync.deferredDomains = domains;
    toast(`同步失败：${(err as Error).message}`, 'error');
  }
}

export function toggleAgentDrawer(open?: boolean): void {
  workspaceSync.drawerOpen = open ?? !workspaceSync.drawerOpen;
  if (workspaceSync.drawerOpen) {
    void pollWorkspaceOnce();
    void pollGlobalAgentFeed();
    if (workspaceSync.drawerScope === 'all') {
      workspaceSync.otherProjectsActivityCount = 0;
    }
  }
}

export function dismissAgentActivity(): void {
  if (!isAgentTaskRunning()) {
    workspaceSync.activityVisible = false;
  }
  workspaceSync.drawerOpen = false;
}

export function focusTimelineEntry(entry: {
  focus_index: number | null;
  focus_time: number | null;
}): void {
  if (entry.focus_index !== null && entry.focus_index >= 0 && entry.focus_index < app.cues.length) {
    setView('review');
    jumpToCue(entry.focus_index, { seek: true });
    return;
  }
  if (entry.focus_time !== null && entry.focus_time >= 0) {
    setView('review');
    seekTo(entry.focus_time);
  }
}

/** 点击底栏 Agent 动态芯片时跳转到其影响的句或时间点。 */
export function focusAgentActivity(): void {
  const act = workspaceSync.activity;
  if (!act) return;
  focusTimelineEntry(act);
}

/** 安全中断当前正在运行的本地模型短批或指定 ID 的任务。 */
export async function cancelActiveAgentTask(targetId?: string): Promise<boolean> {
  if (targetId ? Boolean(workspaceSync.cancellingIds[targetId]) : workspaceSync.cancelling) {
    return false;
  }
  const lb = workspaceSync.activeLocalBatch;
  let pick: ActiveJobTelemetry | null = null;
  if (targetId) {
    if (lb && lb.id === targetId) {
      pick = lb;
    } else {
      pick =
        workspaceSync.activeJobs.find((j) => j.id === targetId) ??
        (workspaceSync.activeJob?.id === targetId ? workspaceSync.activeJob : null);
    }
  } else {
    if (lb && lb.status === 'running') {
      pick = lb;
    } else {
      pick =
        workspaceSync.activeJobs.find((j) => j.status === 'running' || j.status === 'queued') ??
        workspaceSync.activeJob;
    }
  }
  if (!pick || !pick.id) return false;
  const isLocal = Boolean(lb && lb.id === pick.id) || String(pick.kind || '').startsWith('local_');
  setCancellingId(pick.id, true);
  try {
    if (isLocal) {
      if (pick.status !== 'running') {
        setCancellingId(pick.id, false);
        return false;
      }
      const res = await api.cancelLocalBatch();
      if (res.cancelled) {
        toast('已发出停止指令，将在当前批结束后保存已完成批次');
      } else {
        setCancellingId(pick.id, false);
        toast('当前没有正在运行的本地批处理任务');
      }
      void pollWorkspaceOnce();
      return Boolean(res.cancelled);
    }
    if (pick.status === 'running' || pick.status === 'queued') {
      const res = await api.cancelJob(pick.id);
      if (res.cancelled) {
        toast('已发出取消指令，正在安全收尾');
      } else {
        setCancellingId(pick.id, false);
        toast('任务已结束或不可取消');
      }
      void pollWorkspaceOnce();
      return Boolean(res.cancelled);
    }
    setCancellingId(pick.id, false);
    return false;
  } catch (err) {
    toast(`中断失败：${(err as Error).message}`, 'error');
    setCancellingId(pick.id, false);
    return false;
  }
}

export function openLatestTraceHtml(): void {
  const target = workspaceSync.latestTraceHtml;
  if (!target) {
    toast('当前还没有可打开的本地模型回放页');
    return;
  }
  // `shell:open` 失败时回的是错误字符串（成功为空串）：不接住就是「点了没反应」。
  Promise.resolve(window.kikusub?.openPath(target))
    .then((err) => {
      if (err) toast(`打不开回放页：${err}`, 'error');
    })
    .catch((err: unknown) => {
      toast(`打不开回放页：${(err as Error)?.message ?? err}`, 'error');
    });
}

/** 仅开发/无窗口视觉回归用：注入确定性驾驶舱态（不触碰产品轮询逻辑）。 */
export function applyDevAgentCockpit(seed: {
  sensitive?: boolean;
  activeScope?: ActiveScope | null;
  activeJob?: ActiveJobTelemetry | null;
  activeLocalBatch?: ActiveLocalBatchTelemetry | null;
  timeline?: AgentTimelineEntry[];
  drawerOpen?: boolean;
  latestTraceHtml?: string;
}): void {
  devOverride = true;
  if (typeof seed.sensitive === 'boolean') {
    workspaceSync.sensitive = seed.sensitive;
    workspaceSync.mode = seed.sensitive ? 'sensitive' : 'standard';
  }
  workspaceSync.activeScope = seed.activeScope ?? null;
  workspaceSync.activeLocalBatch = seed.activeLocalBatch ?? null;
  workspaceSync.activeJob = seed.activeJob ?? seed.activeLocalBatch ?? null;
  workspaceSync.activeJobs = seed.activeJob
    ? [seed.activeJob]
    : seed.activeLocalBatch
      ? [seed.activeLocalBatch]
      : [];
  workspaceSync.cancellingIds = {};
  workspaceSync.cancelling = false;
  workspaceSync.timeline = Array.isArray(seed.timeline) ? [...seed.timeline] : [];
  workspaceSync.activity = workspaceSync.timeline.length
    ? workspaceSync.timeline[workspaceSync.timeline.length - 1]
    : null;
  workspaceSync.activityVisible = true;
  workspaceSync.drawerOpen = Boolean(seed.drawerOpen);
  workspaceSync.latestTraceHtml = seed.latestTraceHtml ?? '';
}

export function startWorkspaceSync(): void {
  if (started) {
    reconnectWorkspaceSocket();
    void pollWorkspaceOnce();
    return;
  }
  started = true;
  let lastHiddenPoll = 0;
  acquireWorkspaceSocket();
  unsubWs = onWorkspaceEvent((ev) => {
    const evPid = String(ev.project_id || '');
    const activePid = getActiveProjectId();
    if (ev.type === 'job_progress') {
      if (evPid && evPid !== activePid) {
        const st = String(ev.status || 'running');
        if (st === 'done' || st === 'error' || st === 'cancelled') {
          removeBackgroundJob(String(ev.job_id || evPid));
        } else {
          upsertBackgroundJob({
            id: String(ev.job_id || ''),
            project_id: evPid,
            media_name: String(ev.media_name || ''),
            media_path: String(ev.media_path || ''),
            kind: String(ev.kind || ''),
            slot: ev.slot === 'io' ? 'io' : ev.slot === 'compute' ? 'compute' : undefined,
            status: st,
            percent: Number(ev.percent ?? 0),
            stage: String(ev.stage || ''),
            eta_s: typeof ev.eta_s === 'number' ? ev.eta_s : null,
          });
        }
        return;
      }
      if (!evPid && ev.session_id && ev.session_id !== SID) return;
      if (document.visibilityState === 'visible' || isAgentTaskRunning()) {
        void pollWorkspaceOnce();
      }
      return;
    }
    if (ev.type === 'agent_activity' || ev.type === 'workspace_changed') {
      if (evPid && evPid !== activePid) {
        if (ev.type === 'agent_activity') {
          scheduleGlobalFeedPoll();
          if (!workspaceSync.drawerOpen || workspaceSync.drawerScope !== 'all') {
            workspaceSync.otherProjectsActivityCount += 1;
          }
        } else if (workspaceSync.drawerOpen && workspaceSync.drawerScope === 'all') {
          scheduleGlobalFeedPoll();
        }
        return;
      }
      if (!evPid && ev.session_id && ev.session_id !== SID) return;
      if (document.visibilityState === 'visible' || isAgentTaskRunning()) {
        scheduleWorkspacePoll();
      }
      if (workspaceSync.drawerOpen && workspaceSync.drawerScope === 'all') {
        scheduleGlobalFeedPoll();
      }
      return;
    }
    if (ev.type === 'connected') {
      if (document.visibilityState === 'visible' || isAgentTaskRunning()) {
        void pollWorkspaceOnce();
      }
    }
  });
  const kick = () => {
    if (document.visibilityState === 'visible') {
      lastHiddenPoll = 0;
      ensureWorkspaceSocket();
      void pollWorkspaceOnce();
      return;
    }
    if (!isAgentTaskRunning()) return;
    const now = Date.now();
    if (now - lastHiddenPoll < BACKGROUND_POLL_MS) return;
    lastHiddenPoll = now;
    void pollWorkspaceOnce();
  };
  kickHandler = kick;
  timer = window.setInterval(() => {
    if (document.visibilityState === 'visible') {
      // WS 正常连通时关闭定时轮询；仅断连期间降级为 >=8s 慢速轮询
      if (!workspaceSocket.connected) void pollWorkspaceOnce();
      return;
    }
    if (isAgentTaskRunning()) void pollWorkspaceOnce();
  }, FALLBACK_POLL_MS);
  document.addEventListener('visibilitychange', kick);
  window.addEventListener('focus', kick);
  void pollWorkspaceOnce();
}

export function resetWorkspaceSync(): void {
  pollEpoch += 1;
  pollQueued = false;
  if (wsPollTimer !== undefined) {
    window.clearTimeout(wsPollTimer);
    wsPollTimer = undefined;
  }
  if (postSwitchTimer !== undefined) {
    window.clearTimeout(postSwitchTimer);
    postSwitchTimer = undefined;
  }
  if (globalFeedTimer !== undefined) {
    window.clearTimeout(globalFeedTimer);
    globalFeedTimer = undefined;
  }
  seenRevs = null;
  seenMediaId = null;
  seenActivityAt = 0;
  workspaceSync.mode = 'standard';
  workspaceSync.sensitive = false;
  workspaceSync.revision = 0;
  workspaceSync.activity = null;
  workspaceSync.activityVisible = false;
  workspaceSync.activeScope = null;
  workspaceSync.activeJob = null;
  workspaceSync.activeJobs = [];
  workspaceSync.activeLocalBatch = null;
  workspaceSync.timeline = [];
  workspaceSync.globalTimeline = [];
  workspaceSync.globalActiveJobs = [];
  workspaceSync.otherProjectsActivityCount = 0;
  workspaceSync.drawerOpen = false;
  workspaceSync.latestTraceHtml = '';
  workspaceSync.cancellingIds = {};
  workspaceSync.cancelling = false;
  workspaceSync.deferredRefresh = false;
  workspaceSync.deferredDomains = [];
  workspaceSync.lastSyncedAt = 0;
}

export function stopWorkspaceSync(): void {
  if (timer !== undefined) window.clearInterval(timer);
  timer = undefined;
  if (unsubWs) {
    unsubWs();
    unsubWs = null;
  }
  if (kickHandler) {
    document.removeEventListener('visibilitychange', kickHandler);
    window.removeEventListener('focus', kickHandler);
    kickHandler = null;
  }
  releaseWorkspaceSocket();
  started = false;
  devOverride = false;
  resetWorkspaceSync();
}
