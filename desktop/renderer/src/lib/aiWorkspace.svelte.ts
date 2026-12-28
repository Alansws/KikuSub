/**
 * AI 提案工作区（润色 / 翻译共用）。
 *
 * 从 `store.svelte.ts` 拆出来：那个文件有行数预算（只许变短），而提案状态与
 * 双源/分段逻辑只服务润色页、翻译页和提示词库。这里只依赖 store 暴露的
 * `app` / `toast` / 快照应用函数，不反向被 store 依赖。
 *
 * 三条不变量：
 * - 提案只认 `proposal.json` 契约（D-2），不关心是 in-app 还是外部 agent 生成；
 * - 应用 = 整批一次历史（D-5），走 `/api/ai/apply`，时间轴永远取自核对台（D-1）；
 * - 双源提案额外绑定第二版 digest（`digest_b`），B 变过就 409，字幕零改动。
 */

import { api, type AiProposal } from './api';
import { currentStyleProfile } from './styleMemory.svelte';
import { aiBridge } from './aiBridge';
import { getActiveProjectId } from './projectApi';
import {
  DEFAULT_CHUNK_SIZE,
  EMPTY_CHUNK_PLAN,
  buildChunkPlan,
  chunkStatus,
  clampChunkSize,
  countChars,
  countCuesInWindow,
  nextTodoChunk,
  shouldRecommendChunking,
  type Chunk,
  type ChunkPlan,
  type TimedCue,
} from './aiChunkPlan';
import { isLoopbackBaseUrl, resolveChannelView, type ChannelView } from './aiChannel';
import {
  appliedChunkCount,
  createLifecycle,
  emptyLifecycle,
  lifecycleContextKey,
  lifecycleFreezeKey,
  markOneToOneApplied,
  rebuildLifecyclePlan,
  reconcileLifecycle,
  replanLifecycleSize,
  restoreLifecycleSnapshot,
  type FrozenChunkLifecycle,
} from './aiPlanLifecycle';
import { clipSpan, formatRange, isFullClip } from './clipRange';
import { batchKey, rangeCount, type CueSpan } from './cueBatch';
import { dual } from './dualReview.svelte';
import {
  copyGapPrompt,
  gapFill,
  gapListNow,
  parseGapReplyText,
} from './gapFill.svelte';
import {
  applyCueSnapshot,
  applyHistoryMeta,
  app,
  currentExportUiState,
  exporter,
  loadCueHistory,
  loadTranslations,
  refreshCues,
  setTrackLang,
  setTrackMode,
  toast,
} from './store.svelte';
import {
  promptSelectedId,
  readProjectBackground,
  type PromptCategory,
} from './promptStore.svelte';

export type AiMode = 'single' | 'dual';

/**
 * 执行通道：`api` = 本机调用已配置的模型生成建议；`manual` = 复制提示词给外部
 * 网页版 / 聊天模型，再把回复粘回来。
 *
 * 这两条是**一选一**的工作流，不是同一条工具栏上并排的两组按钮（2026-11-21
 * 界面重构 Step 5）：顶部工作条按通道只显示一条动作链，空态引导也按通道给。
 */
export type AiChannel = 'api' | 'manual';

/**
 * 当前这轮提案的上下文。
 *
 * `accept` / `edits` 用普通对象而不是 Set/Map：Svelte 5 的 runes 只追踪对象属性
 * 读写，`Set.add()` 不会触发重渲染，界面会出现"勾了没反应"。
 */
/**
 * 发起前确认胶囊的内容：只给用户三个真正要做决定的信息。
 *
 * 清单 §2.1 要求「本次范围 / 条数、目标模型、预估请求批数」——多了没人看，
 * 少了等于没问。
 */
export interface AiPreflightConfirm {
  kind: 'polish' | 'translate';
  scopeLabel: string;
  count: number;
  model: string;
  chunks: number;
  /** 本机 loopback：不花钱。 */
  local: boolean;
  resolve: (ok: boolean) => void;
}

/** 本会话是否已经勾过「不再提示」（只有本机模型可勾）。 */
let confirmMuted = false;

/** 确认胶囊上的「开始 / 取消」。 */
export function settleAiConfirm(ok: boolean) {
  const pending = ai.confirm;
  ai.confirm = null;
  pending?.resolve(ok);
}

/** 用户勾了「本会话不再提示」（仅本机模型可勾）。 */
export function muteAiConfirm() {
  confirmMuted = true;
}

/**
 * 弹确认并等用户决定。`local=true` 且本会话已勾过「不再提示」时直接放行。
 *
 * 为什么放在**发请求之前**而不是做成「先发再问」：花钱的动作一旦发出去就已经
 * 计费了，确认必须在 socket 建立之前完成。
 */
async function confirmBeforeSpend(spec: {
  kind: 'polish' | 'translate';
  scopeLabel: string;
  count: number;
  model: string;
  chunks: number;
  local: boolean;
}): Promise<boolean> {
  if (spec.local && confirmMuted) return true;
  return new Promise<boolean>((resolve) => {
    ai.confirm = { ...spec, resolve };
  });
}

/** 这个 base_url 是否指向本机 loopback（不花钱，可免确认）。 */
export function isLoopbackBase(baseUrl: string): boolean {
  const raw = String(baseUrl || '').trim().toLowerCase();
  if (!raw) return false;
  try {
    const host = new URL(raw).hostname.toLowerCase();
    return host === 'localhost' || host === '127.0.0.1' || host === '::1' || host === '[::1]';
  } catch {
    return false;
  }
}

export const ai = $state({
  kind: 'polish' as 'polish' | 'translate',
  /** 润色页：single = 只吃 A；dual = 同时参考第二版 B。翻译恒为 single。 */
  mode: 'single' as AiMode,
  lang: 'zh-Hans',
  path: '',
  proposal: null as AiProposal | null,
  warnings: [] as string[],
  errors: [] as string[],
  digestMatch: true,
  /** i -> 是否采纳；默认全采纳 */
  accept: {} as Record<number, boolean>,
  /** i -> 人手工改过的文本（优先于提案原文） */
  edits: {} as Record<number, string>,
  changedOnly: true,
  loading: false,
  applying: false,
  saving: false,
  /** 手动粘贴通道：把网页版模型的回复解析成提案 */
  pasteOpen: false,
  pasteText: '',
  pasteError: '',
  parsing: false,
  /** 正在生成提案（后台任务） */
  generating: false,
  progress: 0,
  /** 浮点百分比（Dock 1 位小数用）与剩余秒数（未知为 null）。 */
  progressPct: 0,
  etaS: null as number | null,
  /** 最近一次生成任务失败的原因（供 Dock 终态通知；正常/取消为空串）。 */
  jobError: '',
  stage: '',
  jobId: '',
  /** 已点停止、正在断连（按钮置灰，防重复点击）。 */
  cancelling: false,
  /**
   * 发起前确认（K-2b）：任何**消耗外部付费 API** 的动作都要先过这一关。
   * 本地 loopback 模型不需要确认（不花钱、通常也更快）。
   */
  confirm: null as AiPreflightConfirm | null,
  /** 已经为哪一份上下文拉过提案，避免 $effect 反复请求 */
  loadedFor: '',
  /**
   * 唯一分批计划（`aiChunkPlan.ts`）。润色 / 翻译都走它，单源双源都适用。
   *
   * 2026-12-11 之前这里有 `segments` / `segmentIndex` / `longMode` / `batchFrom` /
   * `batchTo` / `batchManual` / `batchSize` / `segmentsOn` / `planIndex` / `plan` /
   * `planKey` 共 11 个字段、三套互相劫持的语义。现在只剩一个计划 + 一个批号。
   */
  chunkPlan: EMPTY_CHUNK_PLAN as ChunkPlan,
  /** 分批开关。 */
  chunkOn: false,
  /** 用户是否亲手点过开关（点过之后 Q3 默认值不再改写它）。 */
  chunkTouched: false,
  /** 每批目标条数。 */
  chunkSize: DEFAULT_CHUNK_SIZE,
  /** 1 基批号。 */
  chunkIndex: 1,
  /** 批 id → 已应用（写进核对台，批轨据此打勾）。 */
  chunkApplied: {} as Record<string, boolean>,
  /** 批 id → 已解析待应用（批轨显示琥珀点）。 */
  chunkDraft: {} as Record<string, boolean>,
  /** 批 id → 已复制提示词（Q1：驱动「粘贴结果」升级为 Primary）。 */
  chunkCopied: {} as Record<string, boolean>,
  /** 切计划时的表条数：条数变了就重建（润色 / 翻译是 1:1，正常不会变）。 */
  chunkCueCount: 0,
  /** 统一分批生命周期（P2-6）：已开工且条数/范围变化时挂 stale 横幅而非静默重切。 */
  chunkStale: false,
  chunkStaleReason: '',
  chunkAppliedCount: 0,
  chunkHasSnapshot: false,
  /** 翻译页：严格要求粘贴条数与复制出去的一致；默认关闭（按时间轴对齐）。 */
  strictCount: false,
  /** 粘贴解析时默认自动折叠口语单条内多余硬换行（>7s 多行视觉提示卡不受影响）。 */
  flattenNewlines: true,
  /**
   * 当前执行通道；`channelTouched` 记住用户是否自己选过（不再被自动改写）。
   * 初值取**永远可用**的外部手动：`loadAiSetup()` 探到本机 API 就绪时才切到自动。
   */
  channel: 'manual' as AiChannel,
  channelTouched: false,
});

/**
 * 本机 AI 配置的就绪状态（润色 / 翻译两页共用）。
 *
 * 之前两页各写一份「有没有 Key」的探测，顶栏、空态和按钮的禁用条件很容易
 * 各自漂移；这里只留一份，页面与工作条都读它。
 */
export const aiSetup = $state({
  loaded: false,
  enabled: false,
  keyReady: false,
  keyOptional: false,
  model: '',
  baseUrl: '',
});

export function aiApiReady(): boolean {
  return aiSetup.enabled && aiSetup.keyReady;
}

/** 统一通道有效态（修 `!apiReady` 死锁并区分本机模型 / 云端 API）。 */
export function aiChannelView(supportsApi = true): ChannelView {
  return resolveChannelView({
    apiReady: aiSetup.loaded && aiApiReady(),
    isLoopback: isLoopbackBaseUrl(aiSetup.baseUrl),
    preferred: ai.channel,
    supportsApi,
  });
}

export async function loadAiSetup(force = false): Promise<void> {
  if (aiSetup.loaded && !force) return;
  try {
    const cfg = await api.getAiConfig();
    aiSetup.enabled = Boolean(cfg.enabled);
    aiSetup.keyOptional = Boolean(cfg.key_optional);
    aiSetup.model = cfg.model || '';
    aiSetup.baseUrl = cfg.base_url || '';
    let keyReady = Boolean(cfg.key_optional);
    try {
      const state = await window.kikusub?.aiKey?.status?.();
      keyReady = keyReady || Boolean(state?.has);
    } catch {
      /* 主进程没暴露 Key 状态时按「没有」处理；本地服务（key_optional）不受影响 */
    }
    aiSetup.keyReady = keyReady;
  } catch {
    aiSetup.enabled = false;
    aiSetup.keyReady = false;
  } finally {
    aiSetup.loaded = true;
  }
  // 无条件防死锁：若 API 不可用，即使曾经切过 api 也强制回到 manual。
  if (!aiApiReady()) {
    ai.channel = 'manual';
  } else if (!ai.channelTouched) {
    ai.channel = 'api';
  }
}

/** 顶栏的分段开关：显式选择后不再被 `loadAiSetup` 改写。 */
export function setAiChannel(channel: AiChannel) {
  ai.channel = channel;
  ai.channelTouched = true;
}

/**
 * 提案来源的文案：`manual` 以前叫「外部粘贴」，和旁边的「粘贴回复」撞语义，
 * 让人以为是两个不同入口。现在统一说「回复来自外部模型」，动词留给按钮。
 */
export function aiEntryLabel(): string {
  const entry = ai.proposal?.entry;
  if (entry === 'manual') return '外部回复';
  if (entry === 'cli') return '命令行 Agent';
  if (entry === 'skill') return 'Agent 生成';
  return '本机生成';
}

function aiContextKey(): string {
  return `${app.media?.id ?? ''}:${ai.kind}:${ai.lang}:${ai.mode}`;
}

/**
 * 上下文切换（润色 ↔ 翻译、单源 ↔ 双源）时的本地编辑缓存。
 *
 * 切换上下文会重新从磁盘读提案；如果不缓存，用户刚勾掉的条目和双击改过的文本
 * 会在切到翻译页再回来时全部回到「全选 + 模型原文」。按上下文 key 记住即可，
 * 不参与磁盘提案（提案只存模型输出，人的编辑仍算 UI 草稿）。
 */
type AiDraftSnapshot = {
  accept: Record<number, boolean>;
  edits: Record<number, string>;
  changedOnly: boolean;
};

const aiDraftCache = new Map<string, AiDraftSnapshot>();

function takeDraftSnapshot(): AiDraftSnapshot {
  return {
    accept: { ...ai.accept },
    edits: { ...ai.edits },
    changedOnly: ai.changedOnly,
  };
}

function restoreDraftSnapshot(key: string) {
  if (!ai.proposal) return;
  const saved = aiDraftCache.get(key);
  if (!saved) return;
  ai.accept = { ...saved.accept };
  ai.edits = { ...saved.edits };
  ai.changedOnly = saved.changedOnly;
}

/**
 * 当前「处理范围」（全片 / 章节区间 / 自定义）对应的全片 1 基区间。
 *
 * 与核对台 / 导出页共用 `exporter.clip` 这一份状态：在润色页选了「章节1」，
 * 切到翻译页、导出页看到的还是它。全片时区间就是 1…n。
 */
export function aiScopeSpan(): { from: number; to: number; count: number } {
  return clipSpan(app.cues, exporter.clip);
}

export function aiScoped(): boolean {
  return !isFullClip(exporter.clip);
}

/** 处理范围的一句话（提示词 / 状态条 / toast 共用）。 */
export function aiScopeLabel(): string {
  return aiScoped() ? `${exporter.clip.label ? `${exporter.clip.label} · ` : ''}${formatRange(exporter.clip)}` : '';
}

/** 时间轴 + 文本（Q3 判定与切点吸附共用）。 */
function aiCuesA(): TimedCue[] {
  return app.cues.map((cue) => ({ start: cue.start, end: cue.end, text: cue.text }));
}

function aiCuesB(): TimedCue[] {
  if (ai.kind !== 'polish' || ai.mode !== 'dual' || !dual.exists) return [];
  return dual.cues.map((cue) => ({ start: cue.start, end: cue.end, text: cue.text }));
}

/** 当前批（按 1 基批号找）；未分批返回 null。 */
export function aiCurrentChunk(): Chunk | null {
  if (!ai.chunkPlan.enabled || !ai.chunkPlan.chunks.length) return null;
  return ai.chunkPlan.chunks.find((chunk) => chunk.index === ai.chunkIndex)
    ?? ai.chunkPlan.chunks[0];
}

/**
 * 本次处理区间 → 全片 1 基区间。
 *
 * 未分批时就是整个处理范围：界面显示与真实请求完全一致，用户不碰分批控件时
 * 行为与旧版没有区别。分批时永远夹在范围里，换章节只会让批跟着缩，不会越界。
 */
export function aiBatchSpan(): CueSpan {
  const span = aiScopeSpan();
  if (span.count <= 0) return { from: 0, to: 0, count: 0 };
  const chunk = aiCurrentChunk();
  if (!chunk) return { ...span };
  const from = Math.max(span.from, chunk.from);
  const to = Math.min(span.to, chunk.to);
  return { from, to, count: Math.max(0, to - from + 1) };
}

/** 复制 / 回填 / 应用真正绑定的区间。 */
export function aiRangeSpan(): CueSpan {
  return aiBatchSpan();
}

/** 分批是否生效：开关开着**且**真的切出了多批。 */
export function aiBatchActive(): boolean {
  return ai.chunkPlan.enabled && ai.chunkPlan.chunks.length > 1;
}

/** 批轨要的数据（与重排页共用 `ChunkRail`）。 */
export interface AiChunkView {
  id: string;
  index: number;
  from: number;
  to: number;
  count: number;
  start: number;
  end: number;
  status: 'todo' | 'copied' | 'draft' | 'applied';
}

export function aiChunkList(): AiChunkView[] {
  return ai.chunkPlan.chunks.map((chunk) => ({
    id: chunk.id,
    index: chunk.index,
    from: chunk.from,
    to: chunk.to,
    count: chunk.count,
    start: chunk.start,
    end: chunk.end,
    status: chunkStatus(chunk.id, {
      applied: ai.chunkApplied,
      draft: ai.chunkDraft,
      copied: ai.chunkCopied,
    }),
  }));
}

/** 浮层里的实时切分预览。 */
export function aiChunkPreview(): Chunk[] {
  return ai.chunkPlan.chunks;
}

/** Q3：进页时该不该默认打开分批（只在 `chunkTouched === false` 时问）。 */
function recommendAiChunking(scope: CueSpan): boolean {
  if (scope.count <= 0) return false;
  const listA = aiCuesA();
  const chars = countChars(listA, { from: scope.from, to: scope.to });
  const dualOn = ai.kind === 'polish' && ai.mode === 'dual' && dual.exists;
  let dualCount = 0;
  let dualChars = 0;
  if (dualOn) {
    const first = app.cues[scope.from - 1];
    const last = app.cues[scope.to - 1];
    const start = first?.start ?? 0;
    const end = last?.end ?? 0;
    dualCount = countCuesInWindow(dual.cues, start, end);
    for (const cue of dual.cues) {
      if (cue.end > start && cue.start < end) dualChars += cue.text?.length ?? 0;
    }
  }
  return shouldRecommendChunking({
    scopeCount: scope.count,
    dual: dualOn,
    dualCount,
    chars: chars + dualChars,
  });
}

/** 按车道上下文隔离的分批生命周期（`polish` / `translate:zh-Hans` / `translate:en`）。 */
let lifecycleSeq = 1;
const nextLifecycleId = () => lifecycleSeq++;
const lifecycles = new Map<string, FrozenChunkLifecycle>();

function currentLifecycleCtxKey(kind: 'polish' | 'translate' = ai.kind, lang: string = ai.lang): string {
  return lifecycleContextKey(kind, kind === 'translate' ? lang : '');
}

function getLifecycle(kind: 'polish' | 'translate' = ai.kind, lang: string = ai.lang): FrozenChunkLifecycle {
  const ctxKey = currentLifecycleCtxKey(kind, lang);
  let lc = lifecycles.get(ctxKey);
  if (!lc) {
    lc = emptyLifecycle(kind, ctxKey);
    lifecycles.set(ctxKey, lc);
  }
  return lc;
}

function appliedBooleans(lc: FrozenChunkLifecycle): Record<string, boolean> {
  const out: Record<string, boolean> = {};
  for (const key of Object.keys(lc.applied)) out[key] = true;
  return out;
}

function mirrorLifecycleToAi(lc: FrozenChunkLifecycle) {
  ai.chunkPlan = lc.plan;
  ai.chunkOn = lc.plan.enabled;
  ai.chunkCueCount = lc.baseTotal;
  ai.chunkApplied = appliedBooleans(lc);
  ai.chunkDraft = { ...lc.draft };
  ai.chunkCopied = { ...lc.copied };
  ai.chunkStale = lc.stale;
  ai.chunkStaleReason = lc.staleReason;
  ai.chunkAppliedCount = appliedChunkCount(lc);
  ai.chunkHasSnapshot = lc.history.some((snap) => snap.total === app.cues.length);
  ai.chunkIndex = Math.min(Math.max(1, ai.chunkIndex), Math.max(1, lc.plan.chunks.length));
}

function saveLifecycle(lc: FrozenChunkLifecycle, ctxKey = currentLifecycleCtxKey()) {
  lifecycles.set(ctxKey, lc);
  mirrorLifecycleToAi(lc);
}

function syncDraftCopiedIntoLifecycle() {
  const ctxKey = currentLifecycleCtxKey();
  const lc = getLifecycle();
  lifecycles.set(ctxKey, { ...lc, draft: { ...ai.chunkDraft }, copied: { ...ai.chunkCopied } });
}

/**
 * 重建分批计划（换片 / 换范围 / 改条数 / 显式开关时调）。
 *
 * `reason === 'size'` 且已有成果时走 `replanLifecycleSize()`：已应用的批按前缀
 * 原样保留，只重切剩余尾部 —— 这是「改每批条数」唯一允许的行为。
 */
export function rebuildAiChunkPlan(reason: 'init' | 'size' | 'scope' = 'init') {
  const span = aiScopeSpan();
  const listA = aiCuesA();
  const listB = aiCuesB();
  const on = ai.chunkTouched ? ai.chunkOn : recommendAiChunking(span);
  const ctxKey = currentLifecycleCtxKey();
  const key = lifecycleFreezeKey({
    mediaId: app.media?.id ?? '',
    contextKey: ctxKey,
    hasCues: app.cues.length > 0,
  });
  const current = getLifecycle();
  if (reason === 'size' && Object.keys(current.applied).length > 0 && current.plan.enabled) {
    saveLifecycle(
      replanLifecycleSize({
        lifecycle: { ...current, draft: { ...ai.chunkDraft }, copied: { ...ai.chunkCopied } },
        cuesA: listA,
        cuesB: listB,
        chunkSize: ai.chunkSize,
        nextPlanId: nextLifecycleId,
      }),
      ctxKey,
    );
    return;
  }
  const plan = buildChunkPlan(
    listA,
    listB,
    { from: span.from, to: span.to },
    ai.chunkSize,
    on && span.count > 0,
  );
  const nextLc = createLifecycle({
    planId: nextLifecycleId(),
    key,
    lane: ai.kind,
    scope: { from: span.from, to: span.to },
    plan,
    total: app.cues.length,
    revision: app.cuesRevision,
  });
  saveLifecycle(nextLc, ctxKey);
}

/** 用户显式在 stale 横幅点「重新分批」。 */
export function replanAiChunks(keepSafeApplied = true) {
  const span = aiScopeSpan();
  const ctxKey = currentLifecycleCtxKey();
  const current = getLifecycle();
  const nextLc = rebuildLifecyclePlan({
    lifecycle: current,
    scope: { from: span.from, to: span.to },
    total: app.cues.length,
    revision: app.cuesRevision,
    cuesA: aiCuesA(),
    cuesB: aiCuesB(),
    chunkSize: ai.chunkSize,
    chunkEnabled: ai.chunkOn && span.count > 0,
    nextPlanId: nextLifecycleId,
    keepSafeApplied,
  });
  saveLifecycle(nextLc, ctxKey);
  toast('已按当前字幕重新分批');
}

/** 用户显式在 stale 横幅点「恢复上一版」（例如 ⌘Z 回到原条数后）。 */
export function restoreAiChunkSnapshot(): boolean {
  const ctxKey = currentLifecycleCtxKey();
  const current = getLifecycle();
  const restored = restoreLifecycleSnapshot(current, app.cues.length, app.cuesRevision);
  if (!restored) return false;
  saveLifecycle(restored, ctxKey);
  toast('已恢复上一版分批进度');
  return true;
}

/**
 * 打开 / 关闭分批。
 *
 * **选即生效**：打开就直接切好批并落在第 1 批，不需要用户再去某个输入框敲回车。
 */
export function setAiChunkOn(on: boolean) {
  ai.chunkTouched = true;
  ai.chunkOn = on;
  const span = aiScopeSpan();
  const ctxKey = currentLifecycleCtxKey();
  const key = lifecycleFreezeKey({
    mediaId: app.media?.id ?? '',
    contextKey: ctxKey,
    hasCues: app.cues.length > 0,
  });
  const plan = buildChunkPlan(aiCuesA(), aiCuesB(), { from: span.from, to: span.to }, ai.chunkSize, on);
  const current = getLifecycle();
  saveLifecycle(
    {
      ...current,
      planId: nextLifecycleId(),
      key,
      scopeKey: `${span.from}-${span.to}`,
      plan,
      baseTotal: app.cues.length,
      expectedRevision: app.cuesRevision,
      stale: false,
      staleReason: '',
    },
    ctxKey,
  );
  ai.chunkIndex = 1;
  ai.pasteText = '';
  ai.pasteOpen = false;
}

/** 改每批条数：**绝不截断范围**，已应用的前缀原样保留。 */
export function setAiChunkSize(size: number) {
  const next = clampChunkSize(size);
  const before = ai.chunkSize;
  ai.chunkSize = next;
  ai.chunkTouched = true;
  rebuildAiChunkPlan('size');
  const chunks = ai.chunkPlan.chunks.length;
  if (before !== next) {
    toast(
      chunks > 1
        ? `每批 ${next} 条：切为 ${chunks} 批，覆盖全部 ${aiScopeSpan().count} 条`
        : `每批 ${next} 条：当前范围共 ${aiScopeSpan().count} 条，一批就能做完`,
    );
  }
}

/** 点批轨胶囊（1 基批号）。 */
export function selectAiChunk(index: number) {
  if (!aiBatchActive()) return;
  const target = ai.chunkPlan.chunks.find((chunk) => chunk.index === index);
  if (!target) return;
  ai.chunkIndex = target.index;
  ai.pasteText = '';
  ai.pasteOpen = false;
}

/** 上一批 / 下一批。 */
export function stepAiChunk(direction: 1 | -1) {
  if (!aiBatchActive()) return;
  const total = ai.chunkPlan.chunks.length;
  if (total <= 1) return;
  const next = Math.min(total, Math.max(1, ai.chunkIndex + direction));
  if (next !== ai.chunkIndex) selectAiChunk(next);
}

/** 确认胶囊上那句「这次要处理什么范围」：说人话，不暴露条号坐标。 */
export function aiBatchGateLabel(): string {
  if (ai.kind === 'translate' && gapFill.scopeMode === 'gap') {
    const base = aiScopeLabel() || '全片';
    return `${base} · 仅待译与过期`;
  }
  const span = aiBatchSpan();
  if (!span.count) return '当前范围里没有字幕';
  const base = aiScopeLabel() || '全片';
  if (!aiBatchActive()) return base;
  return `${base}，第 ${ai.chunkIndex}/${ai.chunkPlan.chunks.length} 批（第 ${span.from}–${span.to} 条）`;
}

/** 批次指纹（滚动位置记忆 / 判断是否同一批）；不含文本，改字不会换指纹。 */
export function aiBatchKey(extra = ''): string {
  return batchKey(app.media?.id ?? '', aiScopeSpan(), aiBatchSpan(), app.cues.length, extra);
}

/**
 * 处理范围变化时同步：清进度、重切批、清粘贴框（上一批回复不该贴到新范围）。
 * 只在范围身份真的变化时动作，所以不影响改文字 / 应用结果。
 */
let lastChunkScope = '';
export function syncAiChunkScope(): boolean {
  const key = `${exporter.clip.start.toFixed(2)}|${exporter.clip.end.toFixed(2)}|${exporter.clip.label}`;
  if (key === lastChunkScope) return false;
  lastChunkScope = key;
  ai.chunkIndex = 1;
  ai.pasteText = '';
  ai.pasteOpen = false;
  ensureAiChunkPlan();
  return true;
}

/**
 * 进页 / 换片 / 条数变化后核对计划（统一走 `reconcileLifecycle`，根治 P2-6）：
 * - 未开工 → 安静重建；
 * - ⌘Z 撤回自家批次 → 自动退勾；
 * - 1:1 车道仅改字（条数不变）→ 不标失效，只同步 revision；
 * - 结构变动（条数变了）或范围变了 → 标记 `stale` 并压快照，绝不静默清空！
 */
export function ensureAiChunkPlan() {
  const span = aiScopeSpan();
  const ctxKey = currentLifecycleCtxKey();
  const key = lifecycleFreezeKey({
    mediaId: app.media?.id ?? '',
    contextKey: ctxKey,
    hasCues: app.cues.length > 0,
  });
  const current = getLifecycle();
  if (!span.count) {
    const empty =
      ai.chunkPlan.scopeFrom === 0 && ai.chunkPlan.scopeTo === 0 && ai.chunkPlan.chunks.length === 0 && !ai.chunkOn;
    if (!empty) {
      saveLifecycle(emptyLifecycle(ai.kind, ctxKey), ctxKey);
    }
    return;
  }
  const on = ai.chunkTouched ? ai.chunkOn : recommendAiChunking(span);
  const { lifecycle, event } = reconcileLifecycle({
    lifecycle: current,
    key,
    scope: { from: span.from, to: span.to },
    total: app.cues.length,
    revision: app.cuesRevision,
    redoLabel: String(app.redoLabel ?? ''),
    cuesA: aiCuesA(),
    cuesB: aiCuesB(),
    chunkSize: ai.chunkSize,
    chunkEnabled: on && span.count > 0,
    nextPlanId: nextLifecycleId,
  });
  if (event === 'none') return;
  saveLifecycle(lifecycle, ctxKey);
  if (event === 'rewound') {
    toast('已撤回上一批应用，批轨标记已同步退回');
  }
}

/** 当前内容段：当前批（未分批时是整个处理范围）：`from`/`to` 为全片序号。 */
function aiContentSpan(): { from: number; to: number } {
  const batch = aiBatchSpan();
  if (aiBatchActive()) return { from: batch.from, to: batch.to };
  const span = aiScopeSpan();
  return { from: span.from || 1, to: span.to || Math.max(1, app.cues.length) };
}

export function resetAi() {
  if (aiStream) {
    aiStream();
    aiStream = null;
  }
  ai.generating = false;
  ai.cancelling = false;
  ai.jobId = '';
  ai.progress = 0;
  ai.progressPct = 0;
  ai.etaS = null;
  ai.stage = '';
  ai.jobError = '';
  ai.proposal = null;
  ai.path = '';
  ai.warnings = [];
  ai.errors = [];
  ai.accept = {};
  ai.edits = {};
  ai.digestMatch = true;
  ai.loadedFor = '';
  ai.mode = 'single';
  ai.chunkPlan = EMPTY_CHUNK_PLAN;
  ai.chunkOn = false;
  ai.chunkTouched = false;
  ai.chunkSize = DEFAULT_CHUNK_SIZE;
  ai.chunkIndex = 1;
  ai.chunkApplied = {};
  ai.chunkDraft = {};
  ai.chunkCopied = {};
  ai.chunkCueCount = 0;
  ai.chunkStale = false;
  ai.chunkStaleReason = '';
  ai.chunkAppliedCount = 0;
  ai.chunkHasSnapshot = false;
  lifecycles.clear();
}

let aiLoadPromise: Promise<void> | null = null;

/**
 * 拉取当前上下文的提案。
 *
 * 并发调用返回同一个 Promise：撤销 / 重做恢复 AI 草稿时，页面的 `$effect`
 * 可能同时触发一次加载，等待同一个任务才能保证 `.then` 写入的 edits 不被
 * 后完成的加载重置。
 */
export function loadAiProposal(force = false): Promise<void> {
  if (!app.connected) return Promise.resolve();
  if (aiLoadPromise) return aiLoadPromise;
  const key = aiContextKey();
  if (!force && ai.loadedFor === key) return Promise.resolve();
  ai.loading = true;
  const task = (async () => {
    try {
      const res = await api.getAiProposal(ai.kind, ai.kind === 'translate' ? ai.lang : '');
      ai.proposal = res.proposal;
      ai.path = res.path;
      ai.warnings = res.warnings ?? [];
      ai.errors = res.errors ?? [];
      ai.digestMatch = res.digest_match;
      ai.accept = {};
      ai.edits = {};
      for (const item of res.proposal.items) ai.accept[item.i] = true;
    } catch (err) {
      // "还没有提案"不是错误状态：界面给的是生成/导入的引导
      resetAiContextOnly();
      ai.errors = [(err as Error).message];
    } finally {
      ai.loadedFor = key;
      ai.loading = false;
    }
  })();
  aiLoadPromise = task;
  void task.finally(() => {
    if (aiLoadPromise === task) aiLoadPromise = null;
  });
  return task;
}

/** 只清提案内容，保留当前模式（切上下文失败时用，避免把 dual 打回 single）。 */
function resetAiContextOnly() {
  ai.proposal = null;
  ai.path = '';
  ai.warnings = [];
  ai.errors = [];
  ai.accept = {};
  ai.edits = {};
  ai.digestMatch = true;
}

function switchAiContext(kind: 'polish' | 'translate', lang: string, mode: AiMode) {
  const leavingKey = aiContextKey();
  if (ai.proposal) aiDraftCache.set(leavingKey, takeDraftSnapshot());
  // 离开前把当前上下文的草稿/复制标记落回其独立生命周期
  syncDraftCopiedIntoLifecycle();
  ai.kind = kind;
  ai.lang = lang;
  ai.mode = mode;
  const nextKey = aiContextKey();
  ai.loadedFor = '';
  ai.accept = {};
  ai.edits = {};
  // 恢复目标上下文自己的独立生命周期（彻底修复润色↔翻译批勾串台！）
  const targetLc = getLifecycle(kind, lang);
  mirrorLifecycleToAi(targetLc);
  ensureAiChunkPlan();
  void (async () => {
    if (aiLoadPromise) await aiLoadPromise;
    await loadAiProposal(true);
    // 同一个上下文的钩选/手改从缓存恢复；没有缓存时保持 loadAiProposal 的全选默认。
    restoreDraftSnapshot(nextKey);
  })();
}

export function setAiKind(kind: 'polish' | 'translate') {
  if (ai.kind === kind) return;
  switchAiContext(kind, ai.lang, kind === 'translate' ? 'single' : ai.mode);
}

export function setAiLang(lang: string) {
  if (ai.lang === lang) return;
  switchAiContext(ai.kind, lang, ai.mode);
}

/**
 * 润色页的「单源 / 双源」切换；没有第二版时不允许进入 dual。
 *
 * **B 的条数不要求等于 A**：两个引擎的断句本来就不同，双源只把 B 当参考，
 * 输出骨架永远取自 A。这里只检查第二版是否存在。
 */
export function setAiMode(mode: AiMode) {
  if (ai.mode === mode) return;
  if (mode === 'dual' && !dual.exists) {
    toast('还没有第二版字幕：先在转写页用另一个引擎转一次并放进双引擎复核', 'warn');
    return;
  }
  switchAiContext('polish', ai.lang, mode);
}

/** 当前 AI diff 草稿（人工编辑 + 采纳/拒绝）；随统一历史快照回滚。 */
export function currentAiDraft(): Record<string, any> {
  return {
    key: aiContextKey(),
    kind: ai.kind,
    mode: ai.mode,
    lang: ai.lang,
    edits: { ...ai.edits },
    accept: { ...ai.accept },
    changedOnly: ai.changedOnly,
  };
}

/** 撤销 / 重做 / 历史跳转时恢复 AI diff 草稿。 */
export function applyAiDraft(raw: Record<string, any> | null | undefined) {
  if (!raw || typeof raw !== 'object') return;
  const kind: 'polish' | 'translate' = raw.kind === 'translate' ? 'translate' : 'polish';
  const lang = typeof raw.lang === 'string' && raw.lang ? raw.lang : ai.lang;
  const mode: AiMode = raw.mode === 'dual' && dual.exists ? 'dual' : 'single';
  const contextChanged = kind !== ai.kind || lang !== ai.lang || mode !== ai.mode;
  const apply = () => {
    ai.edits = { ...(raw.edits ?? {}) };
    ai.accept = { ...(raw.accept ?? {}) };
    ai.changedOnly = raw.changedOnly ?? ai.changedOnly;
  };
  if (contextChanged) {
    void (async () => {
      // 先等掉可能还在飞的旧上下文请求，再切上下文强制重拉；否则旧请求的
      // finally 会用旧 key 覆盖 loadedFor，并把刚恢复的 edits 重置掉。
      if (aiLoadPromise) await aiLoadPromise;
      ai.kind = kind;
      ai.lang = lang;
      ai.mode = mode;
      ai.loadedFor = '';
      rebuildAiChunkPlan('scope');
      await loadAiProposal(true);
      apply();
    })();
  } else {
    apply();
  }
}

function checkpointAiDraft(label: string, coalesce: string) {
  void api
    .historyCheckpoint({
      label,
      export_ui: currentExportUiState(),
      ai_draft: currentAiDraft(),
      coalesce,
    })
    .then(applyHistoryMeta)
    .catch(() => {
      /* 历史提交失败不挡住 diff 编辑本身；下一次操作会再提交完整状态 */
    });
}

export function toggleAiAccept(i: number) {
  ai.accept[i] = ai.accept[i] === false;
  checkpointAiDraft(
    ai.accept[i] === false ? `AI 建议：取消采纳第 ${i} 条` : `AI 建议：采纳第 ${i} 条`,
    `ai.accept.${i}`,
  );
}

export function setAllAiAccept(value: boolean) {
  if (!ai.proposal) return;
  for (const item of ai.proposal.items) ai.accept[item.i] = value;
  checkpointAiDraft(value ? 'AI 建议：全选' : 'AI 建议：全不选', 'ai.accept.all');
}

export function setAiEdit(i: number, text: string) {
  const item = ai.proposal?.items.find((it) => it.i === i);
  if (!item) return;
  const previous = ai.edits[i];
  if (text === item.after) {
    if (previous === undefined) return;
    delete ai.edits[i];
  } else {
    if (previous === text) return;
    ai.edits[i] = text;
  }
  checkpointAiDraft(`AI 建议：修改第 ${i} 条`, `ai.edit.${i}`);
}

/** 第 3 栏最终文本（人工编辑优先）。 */
export function aiAfter(i: number): string {
  if (ai.edits[i] !== undefined) return ai.edits[i];
  return ai.proposal?.items.find((it) => it.i === i)?.after ?? app.cues[i - 1]?.text ?? '';
}

function changedIndexes(): number[] {
  const out: number[] = [];
  for (const item of ai.proposal?.items ?? []) {
    if (aiAfter(item.i) !== (item.before ?? app.cues[item.i - 1]?.text ?? '')) out.push(item.i);
  }
  return out;
}

/** 当前处理批次里的全片序号；整片且未切批次时返回 null（不额外过滤）。 */
function scopeIndexes(): Set<number> | null {
  const span = aiRangeSpan();
  if (!aiBatchActive() && !aiScoped()) return null;
  if (span.count <= 0) return new Set<number>();
  const set = new Set<number>();
  for (let i = span.from; i <= span.to; i += 1) set.add(i);
  return set;
}

/**
 * 应用前的范围过滤：即使磁盘上是一份**整片**提案，选了片段范围也只会写回这一段。
 * （片段提案本身由服务端按 source.range 兜底；这里保证整片提案也不会越界。）
 */
function withinScope(indices: number[]): number[] {
  const allowed = scopeIndexes();
  return allowed ? indices.filter((i) => allowed.has(i)) : indices;
}

async function applyPolishWith(accept: number[] | null, label: string) {
  if (!ai.proposal || ai.applying) return;
  if (ai.proposal.kind === 'translate') return applyAiTranslation();
  const edits: Record<number, string> = {};
  for (const [k, v] of Object.entries(ai.edits)) edits[Number(k)] = v;
  const chunk = aiBatchActive() ? aiCurrentChunk() : null;
  const totalChunks = Math.max(1, ai.chunkPlan.chunks.length);
  ai.applying = true;
  try {
    // 必须把当前提案一起带上：手动粘贴 / 外部粘贴的提案在磁盘上可能还没有文件，
    // 只传 kind 会让服务端退回“从磁盘读”，直接 409「找不到提案文件」。
    const res = await api.applyAiProposal({
      kind: ai.kind,
      lang: ai.lang,
      accept,
      edits,
      proposal: ai.proposal,
    });
    applyCueSnapshot(res);
    if (res.changed) {
      if (chunk) {
        // Q4：逐批闭环。写入成功后记账进当前上下文生命周期并清掉旧提案。
        const ctxKey = currentLifecycleCtxKey();
        const nextLc = markOneToOneApplied(
          getLifecycle(),
          chunk.id,
          { from: chunk.from, to: chunk.to },
          app.cuesRevision,
        );
        saveLifecycle(nextLc, ctxKey);
        ai.proposal = null;
        ai.path = '';
        ai.accept = {};
        ai.edits = {};
        ai.digestMatch = true;
        ai.warnings = [];
        ai.errors = [];
        ai.loadedFor = aiContextKey();
        const advanced = nextTodoChunk(nextLc.plan, (id) => Boolean(nextLc.applied[id]));
        if (advanced) ai.chunkIndex = advanced;
        toast(
          `${label}：第 ${chunk.index}/${totalChunks} 批 ${res.changed} 处修改（⌘Z 可整批撤回）${
            advanced ? `，已切到第 ${advanced}/${totalChunks} 批` : '，全部批次已完成'
          }`,
        );
      } else {
        toast(`${label}：${res.changed} 处修改（⌘Z 可整批撤回）`);
      }
    } else {
      toast('没有需要应用的修改', 'warn');
    }
    await refreshCues();
  } catch (err) {
    toast((err as Error).message, 'error');
  } finally {
    ai.applying = false;
  }
}

/** 默认：只应用「已采纳且确有差异」的条目。 */
export async function applyAiProposal() {
  const accepted = withinScope(changedIndexes().filter((i) => ai.accept[i] !== false));
  return applyPolishWith(accepted, accepted.length ? '已应用采纳的修改' : '没有需要应用的修改');
}

/** 仅应用已采纳的差异句（与默认一致，单独给按钮一个明确语义）。 */
export async function applyAiAcceptedDiffs() {
  return applyAiProposal();
}

/**
 * 「一键复制提示词」。
 *
 * Q1 定稿：复制成功**不自动弹粘贴遮罩**，只发 Toast（带批号）并把顶栏
 * 「粘贴结果」升级为 Primary。用户接下来要切到浏览器发给外部模型，切回来时
 * 不该被全屏弹窗挡脸，还得能一眼核对当前是第几批。
 */
export async function copyAiPrompt() {
  if (!app.cues.length) {
    toast(ai.kind === 'translate' ? '当前没有可翻译的字幕' : '当前没有可润色的字幕', 'warn');
    return false;
  }
  if (ai.kind === 'translate' && gapFill.scopeMode === 'gap') {
    const ok = await copyGapPrompt({
      lang: ai.lang,
      templateId: promptSelectedId('translate'),
      openAdvanced: false,
      includeStale: true,
    });
    if (ok) ai.pasteText = '';
    return ok;
  }
  if (ai.kind === 'polish' && ai.mode === 'dual' && !dual.exists) {
    toast('还没有第二版字幕：先在转写页用另一个引擎转一次', 'warn');
    return false;
  }
  ensureAiChunkPlan();
  const templateId = ai.kind === 'translate' ? promptSelectedId('translate') : '';
  const span = aiRangeSpan();
  const scoped = aiBatchActive() || aiScoped();
  if (scoped && !span.count) {
    toast(
      aiBatchActive()
        ? '这一批里没有字幕：调小每批条数或换一个处理范围'
        : '这个处理范围里没有字幕：换一个章节或时间点',
      'warn',
    );
    return false;
  }
  const content = aiContentSpan();
  const where = aiBatchActive()
    ? ` · 第 ${ai.chunkIndex}/${ai.chunkPlan.chunks.length} 批（第 ${content.from}–${content.to} 条）`
    : scoped
      ? ` · ${aiScopeLabel()}`
      : '';
  try {
    const res = await api.getAiPrompt(ai.kind, ai.lang, templateId, {
      mode: ai.kind === 'polish' ? ai.mode : 'single',
      from: content.from,
      to: content.to,
      rangeFrom: scoped ? span.from : undefined,
      rangeTo: scoped ? span.to : undefined,
      styleProfile: ai.kind === 'translate' ? currentStyleProfile() : '',
      background: readProjectBackground(app.media?.path ?? ''),
    });
    if (window.kikusub?.writeClipboard) {
      await window.kikusub.writeClipboard(res.prompt);
    } else if (navigator.clipboard) {
      await navigator.clipboard.writeText(res.prompt);
    }
    const chunk = aiCurrentChunk();
    if (chunk) {
      ai.chunkCopied = { ...ai.chunkCopied, [chunk.id]: true };
      syncDraftCopiedIntoLifecycle();
    }
    toast(
      aiBatchActive()
        ? `已复制第 ${ai.chunkIndex}/${ai.chunkPlan.chunks.length} 批提示词（${res.count} 条，${(res.chars / 1000).toFixed(1)}k 字符）：去外部模型处理后点「粘贴结果」`
        : `已复制「${res.template_name}」${where}：${res.count} 条字幕，${(res.chars / 1000).toFixed(1)}k 字符${
            res.style_count ? ` · 含 ${res.style_count} 条风格校准（${res.style_profile === 'default' ? '通用默认' : '当前分组'}）` : ''
          }`,
    );
    ai.pasteText = '';
    return true;
  } catch (err) {
    toast((err as Error).message, 'error');
    return false;
  }
}

/** 提示词库卡片上的「复制提示词」：按分类选择单源/双源/翻译。 */
export async function copyPromptTemplateForCategory(id: string, category: PromptCategory) {
  if (!app.cues.length) {
    toast('当前还没有字幕；导入并转写后再复制', 'warn');
    return false;
  }
  const kind = category === 'translate' ? 'translate' : 'polish';
  const mode: AiMode =
    category === 'polish_dual' || category === 'reshape_dual' ? 'dual' : 'single';
  if (mode === 'dual' && !dual.exists) {
    toast('双源模板需要第二版字幕：先把另一引擎的稿放进双引擎复核', 'warn');
    return false;
  }
  try {
    const background = readProjectBackground(app.media?.path ?? '');
    // 断句重排走自己的接口：它的提示词不是 1:1 提案，混用会把润色模板发出去。
    const res =
      category === 'reshape_single' || category === 'reshape_dual'
        ? await api.getReshapePrompt(mode, 1, null, id, background)
        : await api.getAiPrompt(kind, ai.lang, id, { mode, background });
    if (window.kikusub?.writeClipboard) {
      await window.kikusub.writeClipboard(res.prompt);
    } else if (navigator.clipboard) {
      await navigator.clipboard.writeText(res.prompt);
    }
    toast(`已复制「${res.template_name}」：${res.count} 条字幕`);
    return true;
  } catch (err) {
    toast((err as Error).message, 'error');
    return false;
  }
}

/**
 * 解析粘贴回来的 SRT。
 *
 * 服务端只取**文本**（按顺序），序号与时间戳一律丢弃、改用我们自己的时间码；
 * 条数对不上会整批拒绝，错误里带「本段期望第 k~m 条（共 X 条），实际解析到 Y 条」。
 * 长片分段时，新结果只覆盖当前段的序号区间，之前已回填的段保留。
 */
export async function parseAiPastedSrt() {
  ai.pasteError = '';
  const text = ai.pasteText.trim();
  if (!text) {
    toast('先把模型返回的 SRT 粘进来', 'warn');
    return;
  }
  if (ai.kind === 'translate' && gapFill.scopeMode === 'gap') {
    ai.parsing = true;
    try {
      const ok = await parseGapReplyText(text, ai.lang);
      if (ok) {
        ai.pasteOpen = false;
        ai.pasteText = '';
      }
    } finally {
      ai.parsing = false;
    }
    return;
  }
  ai.parsing = true;
  try {
    const span = aiRangeSpan();
    const scoped = aiBatchActive() || aiScoped();
    if (scoped && !span.count) {
      toast(
        aiBatchActive()
          ? '这个批次里没有字幕：调整起始 / 结束条号或分段'
          : '这个处理范围里没有字幕：换一个章节或时间点',
        'warn',
      );
      return;
    }
    const chunk = aiBatchActive() ? aiCurrentChunk() : null;
    const content = aiContentSpan();
    const res = await api.aiFromSrt({
      kind: ai.kind,
      lang: ai.kind === 'translate' ? ai.lang : '',
      text,
      from_index: content.from,
      to_index: content.to,
      range_from: scoped ? span.from : undefined,
      range_to: scoped ? span.to : undefined,
      mode: ai.kind === 'polish' ? ai.mode : 'single',
      // 润色恒为严格 1:1；翻译才允许按时间轴对齐（默认关闭严格模式）。
      strict_count: ai.kind === 'translate' ? ai.strictCount : true,
      flatten_newlines: ai.flattenNewlines,
    });
    let proposal = res.proposal;
    // Q4：分批时按**区间**合并 —— 粘第 2 批绝不能把第 1 批已回填的结果抹掉。
    if (chunk && ai.proposal && ai.proposal.items.length === proposal.items.length) {
      const previous = new Map(ai.proposal.items.map((it) => [it.i, it]));
      proposal = {
        ...proposal,
        items: proposal.items.map((it) => {
          if (it.i >= chunk.from && it.i <= chunk.to) return it;
          const old = previous.get(it.i);
          return old ? { ...it, after: old.after, note: old.note } : it;
        }),
      };
    }
    const previousAccept = chunk ? { ...ai.accept } : {};
    const previousEdits = chunk ? { ...ai.edits } : {};
    ai.proposal = proposal;
    ai.path = '';
    ai.errors = [];
    ai.warnings = res.warnings ?? [];
    ai.accept = {};
    ai.edits = {};
    for (const item of res.proposal.items) {
      if (chunk) {
        if (item.i >= chunk.from && item.i <= chunk.to) {
          ai.accept[item.i] = true;
        } else {
          // 批外的采纳 / 手改属于之前已回填的批，必须原样保留
          ai.accept[item.i] = previousAccept[item.i] !== false;
          if (previousEdits[item.i] !== undefined) ai.edits[item.i] = previousEdits[item.i];
        }
      } else {
        ai.accept[item.i] = true;
      }
    }
    // 解析结果立刻落盘：这份提案可能是「复制提示词 → 外部模型 → 粘回来」来的，
    // 磁盘上原本没有对应文件。不落盘的话，切到翻译页再回来（或重开页面）时
    // `loadAiProposal` 会读到 409，把刚解析好的整页内容清空。
    try {
      const saved = await api.saveAiProposal(proposal, ai.kind, ai.lang);
      ai.path = saved.path;
    } catch (err) {
      ai.path = '';
      ai.warnings = [
        ...ai.warnings,
        `解析成功，但没能写入提案文件：${(err as Error).message}（切页前请先点「另存」）`,
      ];
    }
    if (chunk) {
      ai.chunkDraft = { ...ai.chunkDraft, [chunk.id]: true };
      syncDraftCopiedIntoLifecycle();
    }
    ai.pasteOpen = false;
    ai.pasteText = '';
    ai.pasteError = '';
    const where = chunk
      ? `第 ${chunk.index}/${ai.chunkPlan.chunks.length} 批（第 ${content.from}–${content.to} 条）`
      : '';
    if (ai.kind === 'translate') {
      const counts = res.alignment?.counts;
      const pasted = res.alignment?.pasted ?? 0;
      const merged = counts?.merged ?? 0;
      const missing = counts?.missing ?? 0;
      const outOfRange = counts?.out_of_range ?? 0;
      const notes = [
        merged ? `${merged} 个槽位合并覆盖` : '',
        missing ? `${missing} 条原句空缺` : '',
        outOfRange ? `${outOfRange} 条落在范围外` : '',
      ].filter(Boolean);
      const how = [
        pasted && pasted !== res.count ? `粘贴 ${pasted} 条，按时间轴对齐` : '',
        ...notes,
      ].filter(Boolean).join('，');
      toast(
        `${where ? `${where} ` : ''}已解析 ${res.count} 条译文${how ? `（${how}）` : ''}，右侧就是待应用的建议`,
      );
    } else {
      toast(
        `${where ? `${where} ` : ''}已解析 ${res.count} 条修改，右侧就是待应用的建议`,
      );
    }
    // 标记成"已加载"，避免 $effect 又去拉磁盘上的旧提案把它顶掉
    ai.loadedFor = aiContextKey();
  } catch (err) {
    ai.pasteError = (err as Error).message;
    toast((err as Error).message, 'error');
  } finally {
    ai.parsing = false;
  }
}

/**
 * 应用译文：写进平行轨，**不动 review_cues**（D-3）。
 *
 * 应用后自动切到「双语」，让用户立刻看到原文 + 译文叠在一起。
 */
export async function applyAiTranslation() {
  if (!ai.proposal || ai.applying) return;
  const track = ai.proposal.kind === 'translate' ? ai.proposal : null;
  if (!track) {
    toast('这不是一份翻译建议', 'warn');
    return;
  }
  const lang = (track.dst_lang || ai.lang || '').trim();
  if (!lang) {
    toast('建议里没有目标语种', 'error');
    return;
  }
  ai.applying = true;
  try {
    const items = ai.proposal.items.map((it) => ({ ...it, after: ai.edits[it.i] ?? it.after }));
    // 逐条取消采纳必须生效：只写勾选的条目，未勾选的保持原译文。
    const accept = items.filter((it) => ai.accept[it.i] !== false).map((it) => it.i);
    if (!accept.length) {
      toast('一条都没有勾选：先勾选要写入的条目再应用', 'warn');
      return;
    }
    const res = await api.applyTranslation({
      lang,
      proposal: { ...ai.proposal, items },
      accept,
    });
    await loadTranslations({ markDirty: true });
    await loadCueHistory();
    const chunk = aiBatchActive() ? aiCurrentChunk() : null;
    const totalChunks = Math.max(1, ai.chunkPlan.chunks.length);
    setTrackLang(lang);
    setTrackMode('both');
    const keptNote = res.kept_empty ? ` · ${res.kept_empty} 个空槽位保留原译文` : '';
    if (chunk) {
      // Q4：翻译页与润色页同一条闭环 —— 记账进当前上下文生命周期、清旧提案、进下一批。
      const ctxKey = currentLifecycleCtxKey();
      const nextLc = markOneToOneApplied(
        getLifecycle(),
        chunk.id,
        { from: chunk.from, to: chunk.to },
        app.cuesRevision,
      );
      saveLifecycle(nextLc, ctxKey);
      ai.proposal = null;
      ai.path = '';
      ai.accept = {};
      ai.edits = {};
      ai.digestMatch = true;
      ai.warnings = [];
      ai.errors = [];
      ai.loadedFor = aiContextKey();
      const advanced = nextTodoChunk(nextLc.plan, (id) => Boolean(nextLc.applied[id]));
      if (advanced) ai.chunkIndex = advanced;
      toast(
        `已应用第 ${chunk.index}/${totalChunks} 批 ${accept.length} 条译文${keptNote}（⌘Z 可整批撤回）${
          advanced ? `，已切到第 ${advanced}/${totalChunks} 批` : '，全部批次已完成'
        }`,
      );
    } else {
      toast(
        res.partial && res.range
          ? `已局部应用第 ${res.range.from}–${res.range.to} 条译文（范围外保留原样）${keptNote}，核对台已切到双语`
          : `已应用 ${accept.length} 条译文${keptNote}，核对台已切到双语`,
      );
    }
  } catch (err) {
    toast((err as Error).message, 'error');
  } finally {
    ai.applying = false;
  }
}

/** 另存当前（含人工编辑的）提案，供 agent 复用或留档。 */
export async function saveAiProposalAs() {
  if (!ai.proposal || ai.saving) return;
  ai.saving = true;
  try {
    const items = ai.proposal.items.map((it) => ({
      ...it,
      after: ai.edits[it.i] ?? it.after,
    }));
    const res = await api.saveAiProposal({ ...ai.proposal, items }, ai.kind, ai.lang);
    ai.path = res.path;
    toast(`已保存建议：${res.path.split('/').pop()}`);
  } catch (err) {
    toast((err as Error).message, 'error');
  } finally {
    ai.saving = false;
  }
}

/**
 * 「丢弃」= 真删文件 + 清界面。
 *
 * 注意末尾那行 `loadedFor`：`resetAi()` 会把它清空，页面的 `$effect` 依赖它，
 * 于是会立刻再去磁盘读一遍——刚删掉的提案就"复活"了。标记成本上下文已查过即可。
 */
export async function discardAiProposal() {
  try {
    await api.deleteAiProposal(ai.kind, ai.kind === 'translate' ? ai.lang : '');
  } catch {
    /* 文件删不掉也要让界面回到空态 */
  }
  resetAiContextOnly();
  ai.loadedFor = aiContextKey();
  toast('已丢弃建议');
}

let aiStream: (() => void) | null = null;

function onAiJobEvent(ev: any, jobProjectId = '') {
  const ownerPid = ev?.job?.project_id || jobProjectId;
  const activePid = getActiveProjectId();
  if (ownerPid && activePid && ownerPid !== activePid) return;
  if (ev?.job) {
    ai.progress = Math.max(ai.progress, Number(ev.job.percent ?? 0));
    if (ev.job.stage) ai.stage = ev.job.stage;
  }
  if (ev?.type === 'progress') {
    ai.progressPct = Number(ev.progress_pct ?? ev.percent ?? ai.progress);
    ai.etaS = typeof ev.eta_s === 'number' ? ev.eta_s : (ev.job?.eta_s ?? null);
  }
  if (ev?.type === 'done') {
    ai.generating = false;
    ai.cancelling = false;
    ai.jobId = '';
    ai.progress = 100;
    ai.progressPct = 100;
    ai.etaS = null;
    ai.jobError = '';
    aiStream?.();
    aiStream = null;
    const res = ev.job?.result;
    if (res?.gap && Array.isArray(res.items)) {
      gapFill.lang = String(res.dst_lang || ai.lang);
      gapFill.indices = Array.isArray(res.indices) ? res.indices.map(Number) : [];
      gapFill.items = res.items.map((item: { i: number; before: string; after: string }) => ({
        i: Number(item.i),
        before: String(item.before ?? ''),
        after: String(item.after ?? ''),
        accepted: true,
      }));
      gapFill.warnings = Array.isArray(res.warnings) ? res.warnings : [];
      gapFill.error = '';
      toast(`已生成 ${gapFill.items.length} 条补译建议：确认后点「应用到核对台」`);
      return;
    }
    void loadAiProposal(true);
  } else if (ev?.type === 'error') {
    ai.generating = false;
    ai.cancelling = false;
    ai.jobId = '';
    ai.progressPct = 0;
    ai.etaS = null;
    ai.jobError = String(ev.message || '生成建议失败');
    aiStream?.();
    aiStream = null;
    toast(ev.message || '生成建议失败', 'error');
  } else if (ev?.type === 'cancelled') {
    ai.generating = false;
    ai.cancelling = false;
    ai.jobId = '';
    ai.progressPct = 0;
    ai.etaS = null;
    ai.jobError = '';
    aiStream?.();
    aiStream = null;
    // 已完成的块**保留**：取消不等于整份作废（清单 §2.1 第三条）。
    toast('已停止：已完成的部分保留，可以先用它', 'warn');
    void loadAiProposal(true);
  }
}

export async function startAiPolish() {
  return startAiGeneration('polish');
}

export async function startAiTranslate() {
  return startAiGeneration('translate');
}

async function startAiGeneration(kind: 'polish' | 'translate') {
  if (!app.connected || ai.generating) return;
  if (!app.cues.length) {
    toast(kind === 'translate' ? '当前没有可翻译的字幕' : '当前没有可润色的字幕', 'warn');
    return;
  }
  if (kind === 'translate' && !ai.lang) {
    toast('先选目标语种', 'warn');
    return;
  }
  if (kind === 'polish' && ai.mode === 'dual' && !dual.exists) {
    toast('还没有第二版字幕：先在转写页用另一个引擎转一次', 'warn');
    return;
  }
  let cfg;
  try {
    cfg = await api.getAiConfig();
  } catch (err) {
    toast((err as Error).message, 'error');
    return;
  }
  if (!cfg.enabled) {
    toast('AI 优化未启用：设置 → AI 优化（实验功能）里打开', 'warn');
    return;
  }
  const key = await window.kikusub?.aiKey?.get?.();
  if (!key && !cfg.key_optional) {
    toast('还没有配置 API Key：设置 → AI 优化（实验功能）；本地模型可留空', 'warn');
    return;
  }

  const isGapMode = kind === 'translate' && gapFill.scopeMode === 'gap';
  const gapTargets = isGapMode ? gapListNow(ai.lang, true) : [];
  if (isGapMode && !gapTargets.length) {
    toast('当前范围里没有待译或原文已改的条目', 'warn');
    return;
  }

  const span = aiRangeSpan();
  const scoped = !isGapMode && (aiBatchActive() || aiScoped());
  if (scoped && !span.count) {
    toast(
      aiBatchActive()
        ? '这个批次里没有字幕：调整起始 / 结束条号或分段'
        : '这个处理范围里没有字幕：换一个章节或时间点',
      'warn',
    );
    return;
  }
  // 付费 API 必须**先确认再发**：确认放在建连接之前，发出去就已经计费了。
  const local = isLoopbackBase(cfg.base_url);
  const count = isGapMode ? gapTargets.length : (scoped ? span.count : app.cues.length);
  const chunkSize = Math.max(1, Number(kind === 'translate' ? cfg.translate_chunk_cues : cfg.chunk_cues) || 200);
  const approved = await confirmBeforeSpend({
    kind,
    scopeLabel: aiBatchGateLabel(),
    count,
    model: cfg.model || '（未填）',
    chunks: Math.max(1, Math.ceil(count / chunkSize)),
    local,
  });
  if (!approved) {
    ai.stage = '';
    return;
  }

  ai.generating = true;
  ai.cancelling = false;
  ai.progress = 0;
  ai.progressPct = 0;
  ai.etaS = null;
  ai.jobError = '';
  ai.stage = isGapMode
    ? `正在补译（${gapTargets.length} 条）…`
    : scoped
      ? `正在提交（第 ${span.from}–${span.to} 条）…`
      : '正在提交…';
  const submitPid = getActiveProjectId();
  try {
    const job = await api.createAiJob(
      {
        kind,
        base_url: cfg.base_url,
        model: cfg.model,
        chunk_cues: kind === 'translate' ? cfg.translate_chunk_cues : cfg.chunk_cues,
        context_cues: cfg.context_cues,
        lang: 'ja',
        dst_lang: kind === 'translate' ? ai.lang : '',
        mode: kind === 'polish' ? ai.mode : 'single',
        from_index: scoped ? span.from : undefined,
        to_index: scoped ? span.to : undefined,
        indices: isGapMode ? gapTargets : undefined,
        style_profile: kind === 'translate' ? currentStyleProfile() : '',
      },
      key,
    );
    if ((job.project_id || submitPid) && getActiveProjectId() && (job.project_id || submitPid) !== getActiveProjectId()) return;
    ai.jobId = job.id;
    const jobProjectId = job.project_id || getActiveProjectId();
    aiStream = api.streamJob(job.id, (ev) => onAiJobEvent(ev, jobProjectId), () => {});
  } catch (err) {
    if (submitPid && getActiveProjectId() !== submitPid) return;
    ai.generating = false;
    ai.jobId = '';
    toast((err as Error).message, 'error');
  }
}

/**
 * 停止生成。
 *
 * 自 K-2b 起请求层是**可秒断**的（`core/ai_client._post_cancelable` 在取消时直接
 * shutdown socket，实测 <100ms），所以这里不必再说「等这一块跑完」。
 * 按钮立刻置灰并显示「正在中断连接…」，避免用户以为没反应而反复点。
 */
export async function cancelAiPolish() {
  if (!ai.jobId || ai.cancelling) return;
  ai.cancelling = true;
  ai.stage = '正在中断连接…';
  try {
    await api.cancelJob(ai.jobId);
  } catch (err) {
    ai.cancelling = false;
    toast((err as Error).message, 'error');
  }
}

/** 用原生对话框导入一份外部提案（agent 写的、或别处存下来的）。 */
export async function importAiProposal() {
  const dir = app.config?.export_dir || app.config?.output_dir || '';
  const picked = await window.kikusub?.pickProposal?.(dir);
  if (!picked) return;
  try {
    await api.importAiProposal(picked, ai.kind, ai.lang);
    ai.loadedFor = '';
    await loadAiProposal(true);
    toast(`已导入建议：${picked.split('/').pop()}`);
  } catch (err) {
    toast((err as Error).message, 'error');
  }
}

// 把 AI 草稿的读写挂到零依赖桥上，供 store 的快照/历史路径复用。
aiBridge.applyDraft = applyAiDraft;
aiBridge.currentDraft = currentAiDraft;
aiBridge.reset = resetAi;
