/**
 * 断句重排页的状态。
 *
 * 一个页面两种做法，共用一个粘贴入口：
 * - ``rewrite``（整份重写）：提示词不要求 1:1，粘回来的**整份 SRT** 覆盖当前段；
 * - ``ops``（只改几处）：沿用 ``structure.svelte.ts`` 的 ops 预览与原子应用。
 *
 * 分批只有一个引擎（`aiChunkPlan.ts`）。2026-12-11 之前这里是三套并存的
 * `aiSegments` / `cueBatch` / `segmentPlan`，最致命的是 `setReshapeBatchSize()`
 * 把「每段切多大」误执行成「把工作范围截断成 1–220」，随后 `canSegment` 变 false，
 * 分批开关当场取消勾选且再也勾不上 —— 用户被永久困在第 1–220 条。
 *
 * 现在的不变量：
 * - 时间码就是模型给的那些（服务端只体检、不改数），这里不做任何时间推算；
 * - 覆盖锚点是原稿的**条目索引区间**：批次计划一旦定下就冻结，之后每批按
 *   「前面已覆盖批的条数差」平移，不随表格条数变化而重切；
 * - **冻结键不含 `source`**：单源/双源只决定提示词里带不带 B，不决定工作单元；
 * - **改每批条数绝不截断范围**：只重切批次；已有成果按前缀保留（`replanRemaining`）；
 * - **已开工就不再静默重切**：原稿/第二版/字幕真的变了，只挂「计划失效」横幅；
 * - 每批各自留一份草稿，切批不丢；覆盖后清空并自动推进到下一批。
 */

import { api, type ReshapePromptPayload } from './api';
import {
  DEFAULT_CHUNK_SIZE,
  buildChunkPlan,
  chunkStatus,
  clampChunkSize,
  countChars,
  countCuesInWindow,
  nextTodoChunk,
  replanRemaining,
  shouldRecommendChunking,
  type Chunk,
  type ChunkPlan,
  type TimedCue,
} from './aiChunkPlan';
import type { AiSegment } from './aiSegments';
import { clipSpan, isFullClip } from './clipRange';
import type { CueSpan } from './cueBatch';
import { dual, refreshAltReview } from './dualReview.svelte';
import { promptSelectedId } from './promptStore.svelte';
import {
  appliedCount as countApplied,
  clampIndex,
  expectedTotal,
  markFor,
  planKey as buildPlanKey,
  rangeFor,
  remapApplied,
  segmentKey,
  undoCandidate,
  type AppliedMark,
  type PlanSnapshot,
  type ReshapeDraftState,
  type ReshapePlan,
} from './reshapePlan';
import {
  applyCueSnapshot,
  app,
  exporter,
  loadTranslations,
  scheduleDraftSave,
  toast,
} from './store.svelte';

export {
  segmentKey,
  type AppliedMark,
  type PlanSnapshot,
  type ReshapeDraftState,
  type ReshapePlan,
} from './reshapePlan';

export type ReshapeMode = 'rewrite' | 'ops';
export type ReshapeSource = 'single' | 'dual';

/** 计划历史留几份：够退回「刚才那套分批」，又不至于让横幅变成历史课本。 */
const PLAN_HISTORY = 5;

export const reshape = $state({
  mode: 'rewrite' as ReshapeMode,
  source: 'single' as ReshapeSource,
  /** 分批开关（唯一开关，单源双源都适用）。 */
  chunkOn: false,
  /** 用户是否亲手点过开关：点过之后 Q3 默认值不再改写它。 */
  chunkTouched: false,
  /** 每批目标条数。 */
  chunkSize: DEFAULT_CHUNK_SIZE,
  /** 1 基批号（`chunks` 里的 `index`）。 */
  chunkIndex: 1,
  /** 当前批的原稿坐标分段（`longMode` 为 false 时是整段那一条）。 */
  segments: [] as AiSegment[],
  /** 分批是否生效（= 开关开着且真的切出了多批）。 */
  longMode: false,
  /** 批 id → 已解析待覆盖的新稿。 */
  drafts: {} as Record<string, ReshapeDraftState>,
  /** 批 id → 已覆盖标记；批轨据此打勾。 */
  applied: {} as Record<string, AppliedMark>,
  /** 批 id → 已复制提示词（Q1：驱动「粘贴结果」升级为 Primary）。 */
  copied: {} as Record<string, boolean>,
  /** 当前冻结的分批计划（坐标系本体）。 */
  plan: null as ReshapePlan | null,
  /** 可以恢复的历史计划，最新在前。 */
  plans: [] as PlanSnapshot[],
  /** 计划是否已经被「原稿/第二版变了」废掉（此时不许复制提示词、不许覆盖）。 */
  stale: false,
  staleReason: '',
  text: '',
  pasteOpen: false,
  prompt: null as ReshapePromptPayload | null,
  loadingPrompt: false,
  parsing: false,
  applying: false,
  errors: [] as string[],
  /** 粘贴解析时默认自动折叠口语单条内多余硬换行（>7s 多行提示卡保留）。 */
  flattenNewlines: true,
});

/** 计划版本号：只在 buildPlan 里自增，模块级、不进 $state。 */
let planCounter = 0;
/** 我们自己最后一次动作之后的 `app.cuesRevision`；不等就是「别人改过」。 */
let expectedRevision = 0;
/** 上一次同步过的媒体 id：只有换片才整页重置（进页不再清进度）。 */
let reshapeMediaId: string | null = null;
/** 提示词元信息缓存：刻意不放 $state，避免 effect 自读自写。 */
let infoCache: { key: string; payload: ReshapePromptPayload } | null = null;
/** 定计划时用的处理范围身份；变化说明换了坐标系，不能静默沿用。 */
let scopeKeyAtPlan = '';

/** 处理范围命中的全片区间（与润色 / 翻译 / 导出共用 `exporter.clip`）。 */
export function reshapeScopeSpan(): CueSpan {
  return { ...clipSpan(app.cues, exporter.clip) };
}

/** 当前真正会替换的全片区间 = 当前批（未分批时就是整个处理范围）。 */
export function reshapeRange(): CueSpan {
  return reshapeChunkSpan();
}

/** 范围身份：只含时间范围，不含条数（条数变化是覆盖的结果）。 */
function planScopeKey(): string {
  const scope = exporter.clip;
  return isFullClip(scope)
    ? 'full'
    : `${scope.start.toFixed(2)}-${scope.end.toFixed(2)}-${scope.label}`;
}

/** 时间轴 + 文本（Q3 判定与切点吸附共用）。 */
function cuesA(): TimedCue[] {
  return app.cues.map((cue) => ({ start: cue.start, end: cue.end, text: cue.text }));
}

function cuesB(): TimedCue[] {
  if (reshape.source !== 'dual' || !dual.exists) return [];
  return dual.cues.map((cue) => ({ start: cue.start, end: cue.end, text: cue.text }));
}

/** Q3：进页时该不该默认打开分批（只在 `chunkTouched === false` 时问）。 */
function recommendChunking(scope: CueSpan): boolean {
  if (scope.count <= 0) return false;
  const listA = cuesA();
  const chars = countChars(listA, { from: scope.from, to: scope.to });
  const dualOn = reshape.source === 'dual' && dual.exists;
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

/** 当前批在原稿坐标里的分段（`longMode` 为 false 时是整段）。 */
export function currentSegment(): AiSegment | null {
  if (!app.cues.length) return null;
  if (reshape.longMode && reshape.segments.length) {
    const index = clampIndex(reshape.chunkIndex - 1, reshape.segments.length);
    return reshape.segments[index] ?? null;
  }
  const range = reshapeScopeSpan();
  if (range.count <= 0 || range.to > app.cues.length) return null;
  const first = app.cues[range.from - 1];
  const last = app.cues[range.to - 1];
  return { from: range.from, to: range.to, start: first.start, end: last.end, count: range.count };
}

/** 当前批在**当前表**里的 1 基区间（重排覆盖后按 delta 平移）。 */
export function reshapeChunkSpan(): CueSpan {
  const segment = currentSegment();
  if (!segment) return { from: 0, to: 0, count: 0 };
  const range = reshape.longMode
    ? currentRangeFor(segment)
    : { from: segment.from, to: segment.to };
  const from = Math.max(1, range.from);
  const to = Math.min(app.cues.length, range.to);
  return { from, to, count: Math.max(0, to - from + 1) };
}

/** 兼容旧视图的别名。 */
export function reshapeBatchSpan(): CueSpan {
  return reshapeChunkSpan();
}

/** 批轨要的数据：批号 / 条号 / 时间窗 / 状态。 */
export interface ReshapeChunkView {
  id: string;
  index: number;
  from: number;
  to: number;
  count: number;
  start: number;
  end: number;
  /** 当前表里的条号区间（重排平移之后）。 */
  liveFrom: number;
  liveTo: number;
  status: 'todo' | 'copied' | 'draft' | 'applied';
}

export function reshapeChunkList(): ReshapeChunkView[] {
  if (!reshape.segments.length) return [];
  return reshape.segments.map((segment, i) => {
    const id = segmentKey(segment);
    const live = reshape.longMode ? currentRangeFor(segment) : { from: segment.from, to: segment.to };
    return {
      id,
      index: i + 1,
      from: segment.from,
      to: segment.to,
      count: segment.count,
      start: segment.start,
      end: segment.end,
      liveFrom: live.from,
      liveTo: live.to,
      status: chunkStatus(id, {
        applied: reshape.applied,
        draft: reshape.drafts,
        copied: reshape.copied,
      }),
    };
  });
}

/** 给浮层用的计划摘要（Q3 的开关 / 条数 / 批数都在这里）。 */
export function reshapeChunkPlan(): ChunkPlan {
  const scope = reshapeScopeSpan();
  const chunks: Chunk[] = reshape.segments.map((segment, i) => ({
    id: segmentKey(segment),
    index: i + 1,
    from: segment.from,
    to: segment.to,
    count: segment.count,
    start: segment.start,
    end: segment.end,
  }));
  return {
    enabled: reshape.chunkOn,
    chunkSize: reshape.chunkSize,
    scopeFrom: scope.from,
    scopeTo: scope.to,
    chunks,
  };
}

/** 当前的冻结键：媒体身份 | 做法 | 第二版身份 | 有没有稿。 */
export function planKey(): string {
  return buildPlanKey({
    mediaId: app.media?.id ?? '',
    mode: reshape.mode,
    // 用「哪一份 B」（生成时间）而不是「B 有几条」：条数不代表换了参考稿。
    altId: dual.exists ? dual.createdAt : 0,
    hasCues: app.cues.length > 0,
  });
}

export function resetReshape() {
  reshape.drafts = {};
  reshape.applied = {};
  reshape.copied = {};
  reshape.plan = null;
  reshape.plans = [];
  reshape.stale = false;
  reshape.staleReason = '';
  reshape.text = '';
  reshape.pasteOpen = false;
  reshape.prompt = null;
  reshape.errors = [];
  reshape.chunkOn = false;
  reshape.chunkTouched = false;
  reshape.chunkSize = DEFAULT_CHUNK_SIZE;
  reshape.segments = [];
  reshape.longMode = false;
  reshape.chunkIndex = 1;
  infoCache = null;
  scopeKeyAtPlan = '';
  expectedRevision = app.cuesRevision;
}

/**
 * 只在**换片**时重置整页。
 *
 * 原来这条判断写在视图的 `$effect` 里无条件执行，而切视图会销毁重建组件
 * （`App.svelte` 的 `{#if app.view === 'reshape'}`），于是「复制提示词 → 去核对台
 * 看一眼 → 回来」也会把批次计划、已覆盖勾选和在途草稿全部清掉。返回 true 表示
 * 这次真的换了片。
 */
export function syncReshapeMedia(): boolean {
  const id = app.media?.id ?? '';
  if (reshapeMediaId === id) return false;
  reshapeMediaId = id;
  resetReshape();
  return true;
}

export function activeKey(): string {
  const segment = currentSegment();
  return segment ? segmentKey(segment) : '';
}

export function activeDraft(): ReshapeDraftState | null {
  const key = activeKey();
  return key ? (reshape.drafts[key] ?? null) : null;
}

function clearPlan() {
  reshape.plan = null;
  reshape.longMode = false;
  reshape.segments = [];
  reshape.chunkIndex = 1;
  reshape.stale = false;
  reshape.staleReason = '';
}

/**
 * 定下一份新计划。**所有会换坐标系的东西都收在这一个函数里**，
 * 调用点只有 `ensureReshapePlan()`（自动、未开工）与 `replanReshapeSegments()`
 * （人工、二次确认后）。
 */
function buildPlan(reason: string) {
  const scope = reshapeScopeSpan();
  const listA = cuesA();
  const listB = cuesB();
  // Q3：只有用户没亲手碰过开关时，才让默认值说话。
  const on = reshape.chunkTouched ? reshape.chunkOn : recommendChunking(scope);
  const chunkPlan = buildChunkPlan(
    listA,
    listB,
    { from: scope.from, to: scope.to },
    reshape.chunkSize,
    on && scope.count > 0,
  );
  const longMode = chunkPlan.enabled && chunkPlan.chunks.length > 1;
  const segments: AiSegment[] = chunkPlan.enabled
    ? chunkPlan.chunks.map((chunk) => ({
        from: chunk.from,
        to: chunk.to,
        start: chunk.start,
        end: chunk.end,
        count: chunk.count,
      }))
    : [];
  const plan: ReshapePlan = {
    id: (planCounter += 1),
    key: planKey(),
    longMode,
    segments,
    singleKey: String(scope.count > 0 ? scope.from : 1),
    baseTotal: app.cues.length,
    baseRevision: app.cuesRevision,
    reason,
  };
  reshape.plan = plan;
  reshape.chunkOn = chunkPlan.enabled;
  reshape.longMode = longMode;
  reshape.segments = segments;
  reshape.chunkIndex = longMode ? 1 : 1;
  reshape.stale = false;
  reshape.staleReason = '';
  // 旧坐标系的进度全部作废：草稿的 range 与 digest 都是旧表上的，留着只会 409。
  reshape.applied = {};
  reshape.drafts = {};
  reshape.copied = {};
  infoCache = null;
  scopeKeyAtPlan = planScopeKey();
  expectedRevision = app.cuesRevision;
}

/**
 * 把当前计划连同进度压进历史栈（恢复用）。
 *
 * `revision` / `total` 记的是**进度账最后一次对齐时**的表（`expectedRevision`），
 * 不是此刻的表：失效横幅就是在「此刻的表已经变了」时弹出来的，如果按此刻存档，
 * 恢复校验会误判成「表没变过」，把旧坐标的 delta 搬到新表上。
 */
function snapshotPlan(reason: string) {
  const plan = reshape.plan;
  if (!plan) return;
  const snap: PlanSnapshot = {
    at: Date.now(),
    revision: expectedRevision,
    total: expectedTotal(plan, reshape.applied),
    reason,
    plan: { ...plan, segments: [...plan.segments] },
    applied: { ...reshape.applied },
    drafts: { ...reshape.drafts },
  };
  reshape.plans = [snap, ...reshape.plans].slice(0, PLAN_HISTORY);
}

/** 这份快照还能不能安全恢复：表必须还是它记账时那一张（revision + 条数双检）。 */
function snapshotRestorable(snap: PlanSnapshot): boolean {
  return snap.revision === app.cuesRevision && snap.total === app.cues.length;
}

/** 横幅上「恢复上一版分批」该恢复的那一份；没有可安全恢复的返回 null。 */
export function latestRestorablePlan(): PlanSnapshot | null {
  return reshape.plans.find(snapshotRestorable) ?? null;
}

/** 计划失效：只挂标记并留一份快照，绝不静默重切。 */
function markStale(reason: string) {
  if (reshape.stale) return;
  snapshotPlan('计划失效前的分批');
  reshape.stale = true;
  reshape.staleReason = reason;
}

/** 冻结键变了，说清是哪一变造成的（横幅上要写人话）。 */
function describeKeyChange(plan: ReshapePlan, key: string): string {
  const [media, , alt, has] = key.split('|');
  const [wasMedia, , wasAlt] = plan.key.split('|');
  if (has !== '1') return '字幕被清空了';
  if (media !== wasMedia) return '换了媒体';
  if (alt !== wasAlt) return '第二版换了（重新导入或删掉了第二版）';
  if (plan.reason !== '') return '字幕被重新导入或重新转写过';
  return '原稿变了';
}

/**
 * ⌘Z 撤掉的正是我们自己做的那次覆盖：把标记一起回退，状态同步回退。
 */
function rewindUndoneApply(): boolean {
  const plan = reshape.plan;
  if (!plan) return false;
  const key = undoCandidate(String(app.redoLabel ?? ''), reshape.applied);
  if (!key) return false;
  const mark = reshape.applied[key];
  if (!mark) return false;
  if (expectedTotal(plan, reshape.applied) - mark.delta !== app.cues.length) return false;
  const next = { ...reshape.applied };
  delete next[key];
  reshape.applied = next;
  expectedRevision = app.cuesRevision;
  toast(`已同步撤回第 ${mark.wasFrom}–${mark.wasTo} 条那次覆盖：批轨标记一并退回，可以直接重做这一批`);
  return true;
}

/**
 * 原稿在别处被改过 / 被 ⌘Z 过：要么同步回退，要么挂失效横幅。
 */
function detectDrift(): boolean {
  if (app.cuesRevision === expectedRevision) return false;
  if (rewindUndoneApply()) return false;
  if (countApplied(reshape.applied, reshape.plan) === 0) {
    // 还没开始覆盖：无所谓，直接按当前稿重切。
    buildPlan('原稿在别处改过，按当前稿重新分批');
    return true;
  }
  markStale(
    '原稿在别处被改过（⌘Z、核对台编辑，或重新导入／转写了字幕）：原先的批次区间已经对不上现在这张表',
  );
  return true;
}

/**
 * 定下 / 核对分批计划。可以在 effect 里反复调用，幂等。
 *
 * 只写不读：调用方是 $effect 时，读回刚写的 ``segments`` 会让 Svelte 一直重跑到
 * ``effect_update_depth_exceeded``。
 */
export function ensureReshapePlan() {
  if (reshape.mode !== 'rewrite' || !app.cues.length) {
    if (reshape.plan || reshape.longMode || reshape.segments.length) clearPlan();
    return;
  }
  const key = planKey();
  const plan = reshape.plan;
  if (plan && plan.key === key) {
    if (planScopeKey() !== scopeKeyAtPlan) {
      // 处理范围变了：坐标系的含义变了。没覆盖过就按新范围重定；
      // 已覆盖过则挂失效横幅（绝不拿旧区间继续覆盖）。
      reshape.plans = [];
      if (countApplied(reshape.applied, plan) > 0) {
        reshape.stale = true;
        reshape.staleReason =
          '处理范围变了：原先的批次区间对应的是旧范围，不能再沿用';
        return;
      }
      const hadDrafts = Object.keys(reshape.drafts).length > 0;
      buildPlan('处理范围变了，按当前范围重新定计划');
      if (hadDrafts) {
        toast('处理范围变了：未覆盖的新稿已作废，需要按新范围重新粘贴', 'warn');
      }
      return;
    }
    void detectDrift();
    return;
  }
  if (plan && countApplied(reshape.applied, plan) > 0) {
    markStale(describeKeyChange(plan, key));
    return;
  }
  buildPlan(plan ? '原稿或第二版变了，重新分批' : '进页');
}

/** 现在能不能把旧计划的覆盖标记按区间挪进新计划（原稿没被外部改过才行）。 */
export function canKeepProgress(): boolean {
  return app.cuesRevision === expectedRevision;
}

/** 人工重新分批（必须由界面的二次确认触发；失败时把快照压栈，可恢复）。 */
export function replanReshapeSegments({ keepProgress = false } = {}): boolean {
  if (!app.cues.length || reshape.mode !== 'rewrite') return false;
  const hadProgress = countApplied(reshape.applied, reshape.plan) > 0;
  if (hadProgress) snapshotPlan('重新分批前');
  const previous = reshape.applied;
  buildPlan('手动重新分批');
  if (keepProgress && hadProgress) {
    reshape.applied = remapApplied(reshape.segments, previous);
  }
  return true;
}

/** 恢复一份历史计划（含已覆盖标记与草稿）。原稿在快照之后被改过就拒绝。 */
export function restoreReshapePlan(at: number): boolean {
  const snap = reshape.plans.find((item) => item.at === at);
  if (!snap) return false;
  if (!snapshotRestorable(snap)) {
    toast(
      '原稿在存这份分批之后又变过（条数或编辑历史对不上），它的区间已经不能套在现在这张表上，不能直接恢复',
      'warn',
    );
    return false;
  }
  const plan: ReshapePlan = { ...snap.plan, segments: [...snap.plan.segments] };
  reshape.plan = plan;
  reshape.segments = plan.segments;
  reshape.longMode = plan.longMode;
  reshape.chunkOn = plan.longMode;
  reshape.chunkIndex = clampIndex(reshape.chunkIndex - 1, plan.segments.length) + 1;
  reshape.applied = { ...snap.applied };
  reshape.drafts = { ...snap.drafts };
  reshape.plans = reshape.plans.filter((item) => item.at !== at);
  reshape.stale = false;
  reshape.staleReason = '';
  infoCache = null;
  scopeKeyAtPlan = planScopeKey();
  expectedRevision = app.cuesRevision;
  toast('已恢复上一版分批：之前复制出去的提示词可以粘回原来的批');
  return true;
}

/**
 * 批在**当前表**里的索引区间。
 *
 * 前面每覆盖一批，条数可能变化；分批计划冻结在原稿的编号上，所以后面各批
 * 要按已覆盖批的条数差平移。
 */
export function currentRangeFor(segment: AiSegment): { from: number; to: number } {
  return rangeFor(reshape.applied, reshape.plan, segment);
}

export function setMode(mode: ReshapeMode) {
  if (reshape.mode === mode) return;
  reshape.mode = mode;
  reshape.text = '';
  reshape.pasteOpen = false;
  reshape.errors = [];
  reshape.longMode = false;
  reshape.segments = [];
  reshape.chunkIndex = 1;
  reshape.stale = false;
  reshape.staleReason = '';
  reshape.plan = null;
}

/**
 * 单源 / 双源：**只换提示词里带不带 B**。
 *
 * 这里不碰 `plan` / `segments` / `applied` / `drafts` / `chunkIndex`——工作单元与
 * 进度必须原地不动。曾经因为冻结键里含 `source`，这一行切换就把整页重切了。
 */
export function setSource(source: ReshapeSource) {
  if (reshape.source === source) return;
  reshape.source = source;
  reshape.errors = [];
  reshape.prompt = null;
  infoCache = null;
}

/**
 * 分批开关（Q3 的默认值只是初值，用户一点就归用户）。
 *
 * 打开时若还没有计划就按当前范围定一份；关闭时回到「整段一次」，
 * 但**不清已覆盖的批次标记**（关掉再打开还能接着做）。
 */
export function setReshapeChunkOn(on: boolean) {
  reshape.chunkTouched = true;
  reshape.chunkOn = on;
  if (!on) {
    reshape.longMode = false;
    reshape.segments = [];
    reshape.chunkIndex = 1;
    reshape.text = '';
    reshape.pasteOpen = false;
    return;
  }
  if (!reshape.plan) {
    buildPlan('打开分批');
    return;
  }
  const listA = cuesA();
  const listB = cuesB();
  const scope = reshapeScopeSpan();
  const chunkPlan = buildChunkPlan(
    listA,
    listB,
    { from: scope.from, to: scope.to },
    reshape.chunkSize,
    true,
  );
  reshape.segments = chunkPlan.chunks.map((chunk) => ({
    from: chunk.from,
    to: chunk.to,
    start: chunk.start,
    end: chunk.end,
    count: chunk.count,
  }));
  reshape.longMode = chunkPlan.chunks.length > 1;
  reshape.chunkIndex = 1;
  reshape.text = '';
  reshape.pasteOpen = false;
}

/**
 * 改每批条数。
 *
 * **绝不截断范围**，也**绝不清空已有成果**：已经覆盖过的前缀原样保留，
 * 只把剩余尾部按新条数重切（`replanRemaining`）。这就是 2026-12-11 死锁的正解。
 */
export function setReshapeChunkSize(size: number) {
  const next = clampChunkSize(size);
  const before = reshape.chunkSize;
  reshape.chunkSize = next;
  reshape.chunkTouched = true;
  if (!app.cues.length) return;
  if (!reshape.plan) {
    buildPlan('改每批条数');
    return;
  }
  const listA = cuesA();
  const listB = cuesB();
  const scope = reshapeScopeSpan();
  const current = reshapeChunkPlan();
  const appliedCountNow = countApplied(reshape.applied, reshape.plan);
  const nextPlan = appliedCountNow > 0
    ? replanRemaining(current, (id) => Boolean(reshape.applied[id]), listA, listB, next)
    : buildChunkPlan(listA, listB, { from: scope.from, to: scope.to }, next, reshape.chunkOn);
  const segments: AiSegment[] = nextPlan.enabled
    ? nextPlan.chunks.map((chunk) => ({
        from: chunk.from,
        to: chunk.to,
        start: chunk.start,
        end: chunk.end,
        count: chunk.count,
      }))
    : [];
  reshape.segments = segments;
  reshape.longMode = nextPlan.enabled && segments.length > 1;
  reshape.chunkOn = nextPlan.enabled;
  reshape.plan = reshape.plan
    ? { ...reshape.plan, segments, longMode: reshape.longMode, id: (planCounter += 1) }
    : null;
  reshape.chunkIndex = Math.min(Math.max(1, reshape.chunkIndex), Math.max(1, segments.length));
  reshape.text = '';
  reshape.pasteOpen = false;
  infoCache = null;
  if (appliedCountNow > 0) {
    toast(
      `每批改为 ${next} 条：已覆盖的 ${appliedCountNow} 批原样保留，只把剩余部分重切成 ${Math.max(0, segments.length - appliedCountNow)} 批`,
    );
  } else if (before !== next) {
    toast(
      segments.length > 1
        ? `每批 ${next} 条：切为 ${segments.length} 批，覆盖全部 ${scope.count} 条`
        : `每批 ${next} 条：当前范围共 ${scope.count} 条，一批就能做完`,
    );
  }
}

export function setSegment(index: number) {
  const target = clampIndex(index, Math.max(1, reshape.segments.length)) + 1;
  if (target === reshape.chunkIndex) return;
  reshape.chunkIndex = target;
  // 粘贴框只有一份：换批时必须清掉，否则会把上一批的回复贴到这一批。
  reshape.text = '';
  reshape.pasteOpen = false;
}

/** 胶囊选批（1 基批号）。 */
export function selectReshapeChunk(index: number) {
  if (!reshape.longMode) return;
  setSegment(index - 1);
}

export function stepReshapeChunk(direction: 1 | -1) {
  if (!reshape.longMode) return;
  const total = reshape.segments.length;
  if (total <= 1) return;
  const next = Math.min(total, Math.max(1, reshape.chunkIndex + direction));
  if (next !== reshape.chunkIndex) selectReshapeChunk(next);
}

/**
 * 把当前批对准某个**原稿条号区间**（外部 Agent 提案载入时用）。
 *
 * 提案带的是它自己算出来的 `range`；分批时用户可能停在别的批上，直接解析会把
 * 整份新稿套错批。找到完整包含该区间的那一批并切过去；找不到就保持原批并返回
 * false，由调用方提示「这份提案跨了批，先关分批」。
 */
export function focusReshapeRange(from: number, to: number): boolean {
  if (!reshape.segments.length) return false;
  const index = reshape.segments.findIndex((seg) => seg.from <= from && seg.to >= to);
  if (index < 0) return false;
  setSegment(index);
  return true;
}

export function promptCategory(): 'reshape_single' | 'reshape_dual' {
  return reshape.source === 'dual' ? 'reshape_dual' : 'reshape_single';
}

function activeTemplateId(): string {
  return promptSelectedId(promptCategory());
}

/**
 * 取当前批 / 当前源 / 当前模板的提示词元信息。
 *
 * 计划失效时直接返回空——这时候给出的区间是旧表的，复制出去只会得到一份贴不对的稿。
 */
export async function ensurePromptInfo(force = false): Promise<ReshapePromptPayload | null> {
  if (reshape.mode !== 'rewrite' || !app.connected || !app.cues.length) return null;
  if (reshape.stale) {
    reshape.prompt = null;
    return null;
  }
  if (reshape.source === 'dual' && !dual.exists) {
    reshape.prompt = null;
    return null;
  }
  const segment = currentSegment();
  if (!segment) return null;
  const range = reshape.longMode
    ? currentRangeFor(segment)
    : { from: segment.from, to: segment.to };
  const key = `${reshape.plan?.id ?? 0}|${promptCategory()}|${range.from}-${range.to}|${activeTemplateId()}|${app.cuesRevision}`;
  if (!force && infoCache?.key === key) return infoCache.payload;
  reshape.loadingPrompt = true;
  try {
    const payload = await api.getReshapePrompt(
      reshape.source,
      range.from,
      range.to,
      activeTemplateId(),
    );
    infoCache = { key, payload };
    reshape.prompt = payload;
    reshape.errors = [];
    return payload;
  } catch (err) {
    infoCache = null;
    reshape.prompt = null;
    reshape.errors = [(err as Error).message];
    return null;
  } finally {
    reshape.loadingPrompt = false;
  }
}

async function writeClipboard(text: string) {
  if (window.kikusub?.writeClipboard) {
    await window.kikusub.writeClipboard(text);
  } else if (navigator.clipboard) {
    await navigator.clipboard.writeText(text);
  }
}

/**
 * 复制提示词。
 *
 * Q1 定稿：**不自动弹粘贴弹窗**。用户接下来是切到浏览器发给外部模型，
 * 切回来时不该被全屏遮罩挡脸；只发 Toast（带批次号），并把「粘贴结果」
 * 升级为主按钮。
 */
export async function copyReshapePrompt(): Promise<boolean> {
  const payload = await ensurePromptInfo(true);
  if (!payload) {
    toast(reshape.errors[0] || '拿不到提示词：先导入字幕', 'warn');
    return false;
  }
  try {
    await writeClipboard(payload.prompt);
  } catch (err) {
    toast(`复制失败：${(err as Error).message}`, 'error');
    return false;
  }
  const segment = currentSegment();
  const key = segment ? segmentKey(segment) : '';
  if (key) reshape.copied = { ...reshape.copied, [key]: true };
  const where = reshape.longMode && segment
    ? `第 ${reshape.chunkIndex}/${reshape.segments.length} 批（原第 ${segment.from}–${segment.to} 条）`
    : '';
  toast(
    where
      ? `已复制第 ${reshape.chunkIndex}/${reshape.segments.length} 批提示词（${payload.count} 条，${(payload.chars / 1000).toFixed(1)}k 字符）：去外部模型处理后点「粘贴结果」`
      : `已复制「${payload.template_name}」：${payload.count} 条字幕，${(payload.chars / 1000).toFixed(1)}k 字符`,
  );
  return true;
}

export function openPaste() {
  reshape.pasteOpen = true;
}

export function closePaste() {
  reshape.pasteOpen = false;
}

export async function parseReshapeText(text?: string): Promise<boolean> {
  if (reshape.parsing) return false;
  if (reshape.stale) {
    toast('分批计划已失效：先点「重新定计划」，再粘这一批的稿', 'warn');
    return false;
  }
  const raw = (text ?? reshape.text).trim();
  if (!raw) {
    toast('先把模型返回的字幕粘进来', 'warn');
    return false;
  }
  const segment = currentSegment();
  if (!segment) return false;
  const range = reshape.longMode
    ? currentRangeFor(segment)
    : { from: segment.from, to: segment.to };
  reshape.parsing = true;
  try {
    const draft = await api.parseReshape(raw, range.from, range.to, reshape.flattenNewlines);
    const issues: Record<number, string> = {};
    for (const issue of draft.diagnostics.issues) issues[issue.index] = issue.label;
    reshape.drafts[segmentKey(segment)] = {
      cues: draft.cues,
      notes: draft.notes,
      diagnostics: draft.diagnostics,
      issues,
      digest: draft.digest,
      range: { from: draft.range.from, to: draft.range.to, full: draft.range.full },
    };
    reshape.errors = [];
    reshape.text = '';
    reshape.pasteOpen = false;
    const flatHint = draft.flattened_newlines
      ? `，已合为单行 ${draft.flattened_newlines} 条`
      : '';
    toast(
      `已解析 ${draft.diagnostics.count} 条（原 ${draft.diagnostics.count_before} 条${flatHint}），扫一眼再覆盖`,
    );
    return true;
  } catch (err) {
    const message = (err as Error).message;
    reshape.errors = [message];
    toast(message, 'error');
    return false;
  } finally {
    reshape.parsing = false;
  }
}

export function updateDraftCue(index: number, text: string) {
  const key = activeKey();
  const draft = key ? reshape.drafts[key] : null;
  if (!draft) return;
  const cues = draft.cues.map((cue, position) =>
    position === index - 1 ? { ...cue, text } : cue,
  );
  reshape.drafts[key] = { ...draft, cues };
}

export function removeDraftCue(index: number) {
  const key = activeKey();
  const draft = key ? reshape.drafts[key] : null;
  if (!draft) return;
  const cues = draft.cues.filter((_, position) => position !== index - 1);
  const notes = draft.notes.filter(
    (note) => note.level === 'plain' && !note.text.startsWith('只覆盖'),
  );
  reshape.drafts[key] = { ...draft, cues, issues: {}, notes };
}

export function discardDraft() {
  const key = activeKey();
  if (!key || !reshape.drafts[key]) return;
  const next = { ...reshape.drafts };
  delete next[key];
  reshape.drafts = next;
  toast('已丢弃这一批的新稿');
}

/**
 * 覆盖当前批；成功后自动推进到下一批还没覆盖的批（Q4 逐批闭环）。
 */
export async function applyReshapeDraft(): Promise<boolean> {
  if (reshape.applying) return false;
  if (reshape.stale) {
    toast('分批计划已失效：先点「重新定计划」，否则会按错位的区间覆盖', 'warn');
    return false;
  }
  const segment = currentSegment();
  const key = activeKey();
  const draft = key ? reshape.drafts[key] : null;
  if (!segment || !draft || !draft.cues.length) return false;
  const totalChunks = Math.max(1, reshape.segments.length);
  const chunkNo = reshape.chunkIndex;
  reshape.applying = true;
  try {
    const res = await api.applyReshape({
      cues: draft.cues,
      from_index: draft.range.from,
      to_index: draft.range.full ? null : draft.range.to,
      digest: draft.digest,
      label: '',
    });
    applyCueSnapshot(res);
    // 先同步把账记平，再去刷新别的：中间有 await，effect 会跑一轮漂移检测。
    const replace = res.replace;
    const mark = markFor(replace, Date.now());
    reshape.applied = { ...reshape.applied, [key]: mark };
    const nextDrafts = { ...reshape.drafts };
    delete nextDrafts[key];
    // 其它批的草稿是针对「覆盖前」的表格解析的，指纹已经变了：留着只会 409。
    const droppedOthers = Object.keys(nextDrafts).length;
    reshape.drafts = nextDrafts;
    expectedRevision = app.cuesRevision;
    scheduleDraftSave();
    // 条数变了：范围外译文会跟着平移（服务端保证），第二版对齐也要刷新。
    void loadTranslations();
    void refreshAltReview();
    const shifted = replace.shifted_translations ?? [];
    const aligned = shifted.length
      ? `；${shifted.join(' / ')} 译文轨已保持对齐（范围外头部 / 尾部随条数平移）`
      : '';
    const doneNow = countApplied(reshape.applied, reshape.plan);
    const advanced = reshape.longMode
      ? nextTodoChunk(reshapeChunkPlan(), (id) => Boolean(reshape.applied[id]))
      : 0;
    toast(
      reshape.longMode
        ? `已应用第 ${chunkNo}/${totalChunks} 批：${replace.replaced} 条 → ${replace.inserted} 条（⌘Z 可整批撤回）${advanced ? `，已切到第 ${advanced}/${totalChunks} 批` : '，全部批次已完成'}`
        : `已覆盖第 ${replace.from}–${replace.to} 条：${replace.replaced} 条 → ${replace.inserted} 条（⌘Z 可整批撤回）${aligned}`,
    );
    if (replace.dropped_translations.length) {
      toast(
        `条数变了，已清空 ${replace.dropped_translations.join(' / ')} 译文轨（⌘Z 可退回）`,
        'warn',
      );
    }
    if (droppedOthers) {
      toast('表格条数变了：其它批未覆盖的新稿已作废，需要重新粘贴', 'warn');
    }
    if (reshape.longMode && advanced) setSegment(advanced - 1);
    void doneNow;
    reshape.pasteOpen = false;
    return true;
  } catch (err) {
    toast((err as Error).message, 'error');
    return false;
  } finally {
    reshape.applying = false;
  }
}

/** 批轨状态：'done' 已覆盖 / 'ready' 有待覆盖的新稿 / 'copied' 已复制 / 'todo' 还没开始。 */
export function segmentState(segment: AiSegment): 'done' | 'ready' | 'copied' | 'todo' {
  const key = segmentKey(segment);
  if (reshape.applied[key]) return 'done';
  if (reshape.drafts[key]) return 'ready';
  if (reshape.copied[key]) return 'copied';
  return 'todo';
}

export function appliedCount(): number {
  return countApplied(reshape.applied, reshape.plan);
}

/** 全部批次是否都应用完了（完成态徽标用）。 */
export function allChunksApplied(): boolean {
  if (!reshape.longMode || !reshape.segments.length) return false;
  return reshape.segments.every((segment) => Boolean(reshape.applied[segmentKey(segment)]));
}
