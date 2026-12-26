/**
 * 润色 / 翻译 / 重排三页共享的分批生命周期引擎（纯函数，无 DOM / 无 $state / 无网络）。
 *
 * 解决的历史缺陷（`docs/backlog.md` P2-6 + 2026-12-26 议题四）：
 * 1. `aiChunkPlan.ts` 统一了「怎么切批」，但「计划冻结、外部修改侦测、失效横幅、
 *    历史快照恢复、⌘Z 批次勾选回退、跨上下文进度隔离」此前只做在 `reshapePlan.ts`；
 * 2. 切 `polish ↔ translate`（或换语种）时旧 `aiWorkspace` 共享一份 `chunkApplied`，
 *    润色打勾的批直接串到翻译页；
 * 3. 1:1 车道（润色 / 翻译）在核对台删并插句后静默重切，已应用批进度蒸发归零；
 * 4. 1:1 车道只在核对台改了几个字（条数没变）时不应误标失效，让服务端 digest 自然接管。
 *
 * 单测：`desktop/test/aiPlanLifecycle.test.mjs`。
 */

import type { Chunk, ChunkPlan, ChunkScope, TimedCue } from './aiChunkPlan.ts';
import {
  buildChunkPlan,
  EMPTY_CHUNK_PLAN,
  replanRemaining,
  sameChunkPlan,
} from './aiChunkPlan.ts';

export type LifecycleLane = 'polish' | 'translate' | 'reshape';

/** 一批写入核对台后的记账；1:1 车道 delta 恒为 0，重排车道为 inserted - replaced。 */
export interface AppliedChunkMark {
  at: number;
  delta: number;
  wasFrom: number;
  wasTo: number;
  atFrom: number;
  atTo: number;
  historyTag: LifecycleLane;
}

export interface LifecycleSnapshot {
  at: number;
  revision: number;
  total: number;
  reason: string;
  plan: ChunkPlan;
  applied: Record<string, AppliedChunkMark>;
}

export interface FrozenChunkLifecycle {
  planId: number;
  /** 冻结键：mediaId | laneKey | altId | hasCues。不含 source 与条数。 */
  key: string;
  /** 当前作用范围标识（如 `1-501`）；变化时按是否已开工决定重切或失效。 */
  scopeKey: string;
  lane: LifecycleLane;
  plan: ChunkPlan;
  baseTotal: number;
  baseRevision: number;
  expectedRevision: number;
  applied: Record<string, AppliedChunkMark>;
  draft: Record<string, boolean>;
  copied: Record<string, boolean>;
  stale: boolean;
  staleReason: string;
  history: LifecycleSnapshot[];
}

const MAX_HISTORY = 5;

/** 构造隔离上下文键：`polish` / `translate:zh-Hans` / `reshape`。 */
export function lifecycleContextKey(lane: LifecycleLane, targetLang = ''): string {
  if (lane === 'translate') return `translate:${String(targetLang || 'default').trim() || 'default'}`;
  return lane;
}

/** 构造冻结键：只有媒体、车道上下文、第二版身份、有没有稿能决定换坐标系。 */
export function lifecycleFreezeKey(parts: {
  mediaId: string;
  contextKey: string;
  altId?: number | string;
  hasCues: boolean;
}): string {
  return [
    parts.mediaId || 'none',
    parts.contextKey || 'polish',
    parts.altId ?? 0,
    parts.hasCues ? 1 : 0,
  ].join('|');
}

export function scopeKeyOf(scope: ChunkScope): string {
  return `${scope.from}-${scope.to}`;
}

export function createLifecycle(args: {
  planId: number;
  key: string;
  lane: LifecycleLane;
  scope: ChunkScope;
  plan: ChunkPlan;
  total: number;
  revision: number;
}): FrozenChunkLifecycle {
  return {
    planId: args.planId,
    key: args.key,
    scopeKey: scopeKeyOf(args.scope),
    lane: args.lane,
    plan: args.plan,
    baseTotal: Math.max(0, Math.floor(args.total || 0)),
    baseRevision: Math.max(0, Math.floor(args.revision || 0)),
    expectedRevision: Math.max(0, Math.floor(args.revision || 0)),
    applied: {},
    draft: {},
    copied: {},
    stale: false,
    staleReason: '',
    history: [],
  };
}

export function emptyLifecycle(lane: LifecycleLane, contextKey: string = lane): FrozenChunkLifecycle {
  return createLifecycle({
    planId: 0,
    key: lifecycleFreezeKey({ mediaId: '', contextKey, hasCues: false }),
    lane,
    scope: { from: 0, to: 0 },
    plan: EMPTY_CHUNK_PLAN,
    total: 0,
    revision: 0,
  });
}

export function appliedChunkCount(lc: FrozenChunkLifecycle): number {
  if (!lc.plan.chunks.length) return 0;
  return lc.plan.chunks.filter((chunk) => Boolean(lc.applied[chunk.id])).length;
}

export function hasAppliedProgress(lc: FrozenChunkLifecycle): boolean {
  return Object.keys(lc.applied).length > 0;
}

/** 计算当前表里该批之前的累计 delta；1:1 车道恒为 0。 */
export function liveShiftFor(lc: FrozenChunkLifecycle, chunk: Chunk): number {
  let shift = 0;
  for (const item of lc.plan.chunks) {
    if (item.from >= chunk.from) break;
    const mark = lc.applied[item.id];
    if (mark) shift += mark.delta;
  }
  return shift;
}

/** 批在当前表里的实际 1 基区间（平移后）。 */
export function liveRangeFor(lc: FrozenChunkLifecycle, chunk: Chunk): ChunkScope {
  const shift = liveShiftFor(lc, chunk);
  return { from: chunk.from + shift, to: chunk.to + shift };
}

/** 按「原稿 + 各批 delta」推算当前表应有条数。 */
export function expectedLifecycleTotal(lc: FrozenChunkLifecycle): number {
  let total = lc.baseTotal;
  for (const key of Object.keys(lc.applied)) total += lc.applied[key].delta;
  return total;
}

/** 记录一次 1:1 车道（polish / translate）已应用批次。 */
export function markOneToOneApplied(
  lc: FrozenChunkLifecycle,
  chunkId: string,
  range: ChunkScope,
  newRevision: number,
  at = Date.now(),
): FrozenChunkLifecycle {
  return {
    ...lc,
    expectedRevision: newRevision,
    stale: false,
    staleReason: '',
    applied: {
      ...lc.applied,
      [chunkId]: {
        at,
        delta: 0,
        wasFrom: range.from,
        wasTo: range.to,
        atFrom: range.from,
        atTo: range.to,
        historyTag: lc.lane,
      },
    },
    draft: omitKey(lc.draft, chunkId),
    copied: omitKey(lc.copied, chunkId),
  };
}

/** 记录一次重排车道已应用批次（带条数差 delta）。 */
export function markReshapeApplied(
  lc: FrozenChunkLifecycle,
  chunkId: string,
  replace: { from: number; to: number; replaced: number; inserted: number },
  newRevision: number,
  at = Date.now(),
): FrozenChunkLifecycle {
  return {
    ...lc,
    expectedRevision: newRevision,
    stale: false,
    staleReason: '',
    applied: {
      ...lc.applied,
      [chunkId]: {
        at,
        delta: replace.inserted - replace.replaced,
        wasFrom: replace.from,
        wasTo: replace.to,
        atFrom: replace.from,
        atTo: replace.from + Math.max(0, replace.inserted) - 1,
        historyTag: 'reshape',
      },
    },
    draft: omitKey(lc.draft, chunkId),
    copied: omitKey(lc.copied, chunkId),
  };
}

function omitKey<T extends Record<string, boolean>>(map: T, key: string): Record<string, boolean> {
  if (!(key in map)) return { ...map };
  const next = { ...map };
  delete next[key];
  return next;
}

/** 压入一份可安全恢复的历史快照（最多保留 5 份）。 */
export function pushLifecycleSnapshot(
  lc: FrozenChunkLifecycle,
  reason: string,
  at = Date.now(),
): LifecycleSnapshot[] {
  const snap: LifecycleSnapshot = {
    at,
    revision: lc.expectedRevision,
    total: expectedLifecycleTotal(lc),
    reason,
    plan: lc.plan,
    applied: { ...lc.applied },
  };
  return [snap, ...lc.history].slice(0, MAX_HISTORY);
}

/**
 * ⌘Z 撤回认领：识别刚才撤回的是不是本车道自己应用的某批。
 *
 * - 重排：依据 `redo_label` 里的区间与 `wasFrom/wasTo` 匹配；
 * - 润色/翻译：依据 `redo_label` 包含本车道关键词，且条数未变（delta=0），
 *   退回最近一次应用（`at` 最大）且区间一致的批；无法确定时返回 null。
 */
export function matchUndoRewind(
  lc: FrozenChunkLifecycle,
  redoLabel: string,
  currentTotal: number,
): string | null {
  const label = String(redoLabel || '');
  const keys = Object.keys(lc.applied);
  if (!keys.length || !label) return null;

  if (lc.lane === 'reshape') {
    if (!label.includes('断句重排')) return null;
    const hit = /覆盖第\s*(\d+)\s*[–—-]\s*(\d+)\s*条/.exec(label);
    if (hit) {
      const from = Number(hit[1]);
      const to = Number(hit[2]);
      const matched = keys.filter((k) => lc.applied[k].wasFrom === from && lc.applied[k].wasTo === to);
      return matched.length === 1 ? matched[0] : null;
    }
    return keys.length === 1 ? keys[0] : null;
  }

  // 1:1 车道要求条数与期望值一致，避免误认领别处的结构编辑
  if (currentTotal !== expectedLifecycleTotal(lc)) return null;
  const isPolishLabel = lc.lane === 'polish' && (label.includes('AI 润色') || label.includes('AI 建议') || label.includes('润色'));
  const isTranslateLabel = lc.lane === 'translate' && (label.includes('译文') || label.includes('翻译'));
  if (!isPolishLabel && !isTranslateLabel) return null;

  // 若标签带区间（如 `第 1–150 条`），优先按区间精准匹配；否则取最近一次应用且唯一命中
  const rangeHit = /第\s*(\d+)\s*[–—-]\s*(\d+)\s*条/.exec(label);
  if (rangeHit) {
    const from = Number(rangeHit[1]);
    const to = Number(rangeHit[2]);
    const matched = keys.filter((k) => lc.applied[k].wasFrom === from && lc.applied[k].wasTo === to);
    if (matched.length === 1) return matched[0];
  }
  const latest = keys.reduce((best, key) => (lc.applied[key].at >= lc.applied[best].at ? key : best), keys[0]);
  return latest || null;
}

/**
 * 同步外部修订号（`app.cuesRevision`）与范围变化。
 *
 * 这是根治 P2-6 的核心纯函数：
 * - 未开工（`applied` 为空）→ 安静重建计划，零打扰；
 * - ⌘Z 撤回的是本车道自己 → 自动退勾并同步 revision，不误报失效；
 * - 1:1 车道仅改字（条数 `total === baseTotal` 未变）→ 不标失效，仅更新 revision；
 * - 结构变化（条数变了）或处理范围变了 → 标 `stale = true` 并压快照，绝不静默清空！
 */
export function reconcileLifecycle(args: {
  lifecycle: FrozenChunkLifecycle;
  key: string;
  scope: ChunkScope;
  total: number;
  revision: number;
  redoLabel?: string;
  cuesA: readonly TimedCue[];
  cuesB?: readonly TimedCue[];
  chunkSize: number;
  chunkEnabled: boolean;
  nextPlanId: () => number;
  now?: number;
}): { lifecycle: FrozenChunkLifecycle; event: 'none' | 'rebuilt' | 'rewound' | 'stale' | 'updated-rev' } {
  const { lifecycle: lc, scope, total, revision } = args;
  const now = args.now ?? Date.now();
  const scopeKey = scopeKeyOf(scope);

  // 空字幕：无内容可分批，保持空态避免自激
  if (!total || scope.to < scope.from) {
    if (!lc.plan.chunks.length && lc.key === args.key) return { lifecycle: lc, event: 'none' };
    return {
      lifecycle: createLifecycle({
        planId: args.nextPlanId(),
        key: args.key,
        lane: lc.lane,
        scope: { from: 0, to: 0 },
        plan: EMPTY_CHUNK_PLAN,
        total: 0,
        revision,
      }),
      event: 'rebuilt',
    };
  }

  // 换了冻结键（换媒体 / 换语种 / 换第二版）→ 干净重建
  if (lc.key !== args.key || lc.planId === 0) {
    const plan = buildChunkPlan(args.cuesA, args.cuesB ?? [], scope, args.chunkSize, args.chunkEnabled);
    return {
      lifecycle: createLifecycle({
        planId: args.nextPlanId(),
        key: args.key,
        lane: lc.lane,
        scope,
        plan,
        total,
        revision,
      }),
      event: 'rebuilt',
    };
  }

  const revChanged = revision !== lc.expectedRevision;
  const scopeChanged = scopeKey !== lc.scopeKey;
  const totalMatches = total === expectedLifecycleTotal(lc);

  // 未开工：安静跟着新范围/新条数重建
  if (!hasAppliedProgress(lc)) {
    const nextPlan = buildChunkPlan(args.cuesA, args.cuesB ?? [], scope, args.chunkSize, args.chunkEnabled);
    if (!revChanged && !scopeChanged && sameChunkPlan(lc.plan, nextPlan)) {
      return { lifecycle: lc, event: 'none' };
    }
    return {
      lifecycle: {
        ...lc,
        planId: args.nextPlanId(),
        scopeKey,
        plan: nextPlan,
        baseTotal: total,
        baseRevision: revision,
        expectedRevision: revision,
        stale: false,
        staleReason: '',
        draft: {},
        copied: {},
      },
      event: 'rebuilt',
    };
  }

  // 已开工但什么都没变
  if (!revChanged && !scopeChanged && totalMatches) {
    return { lifecycle: lc, event: 'none' };
  }

  // 已开工：先尝试认领 ⌘Z 自家撤回
  if (revChanged && !scopeChanged && args.redoLabel) {
    const rewoundId = matchUndoRewind(lc, args.redoLabel, total);
    if (rewoundId) {
      const nextApplied = { ...lc.applied };
      delete nextApplied[rewoundId];
      return {
        lifecycle: {
          ...lc,
          expectedRevision: revision,
          applied: nextApplied,
          stale: false,
          staleReason: '',
        },
        event: 'rewound',
      };
    }
  }

  // 已开工且是 1:1 车道：仅改字（条数没变、范围没变）不破坏批次索引坐标
  if (lc.lane !== 'reshape' && !scopeChanged && totalMatches) {
    return {
      lifecycle: {
        ...lc,
        expectedRevision: revision,
      },
      event: 'updated-rev',
    };
  }

  // 其余情况（条数变化或范围变化）→ 标记 stale 并压快照，绝不静默重切清零
  const reason = scopeChanged
    ? '处理范围已变化，已应用的批次仍在核对台；继续前请重新分批。'
    : `原字幕条数已变化（原 ${expectedLifecycleTotal(lc)} 条 → 现 ${total} 条），已应用的 ${appliedChunkCount(lc)} 批仍在核对台；继续前请重新分批。`;
  return {
    lifecycle: {
      ...lc,
      stale: true,
      staleReason: reason,
      history: lc.stale ? lc.history : pushLifecycleSnapshot(lc, reason, now),
    },
    event: 'stale',
  };
}

/**
 * 重新分批后，按「已覆盖区间完整落在新批内」保留前缀勾选。
 */
export function remapAppliedMarks(
  chunks: readonly Chunk[],
  applied: Record<string, AppliedChunkMark>,
): Record<string, AppliedChunkMark> {
  const next: Record<string, AppliedChunkMark> = {};
  for (const mark of Object.values(applied)) {
    const host = chunks.find((item) => item.from <= mark.atFrom && item.to >= mark.atTo);
    if (!host) continue;
    next[host.id] = mark;
  }
  return next;
}

/**
 * 用户显式点「重新分批」：压入旧快照，重建计划，尽量保留安全落点内的已应用标记。
 */
export function rebuildLifecyclePlan(args: {
  lifecycle: FrozenChunkLifecycle;
  scope: ChunkScope;
  total: number;
  revision: number;
  cuesA: readonly TimedCue[];
  cuesB?: readonly TimedCue[];
  chunkSize: number;
  chunkEnabled: boolean;
  nextPlanId: () => number;
  keepSafeApplied?: boolean;
  now?: number;
}): FrozenChunkLifecycle {
  const { lifecycle: lc, scope, total, revision } = args;
  const plan = buildChunkPlan(args.cuesA, args.cuesB ?? [], scope, args.chunkSize, args.chunkEnabled);
  const nextApplied = args.keepSafeApplied ? remapAppliedMarks(plan.chunks, lc.applied) : {};
  return {
    ...lc,
    planId: args.nextPlanId(),
    scopeKey: scopeKeyOf(scope),
    plan,
    baseTotal: total,
    baseRevision: revision,
    expectedRevision: revision,
    applied: nextApplied,
    draft: {},
    copied: {},
    stale: false,
    staleReason: '',
    history: hasAppliedProgress(lc) ? pushLifecycleSnapshot(lc, '重新分批前备份', args.now) : lc.history,
  };
}

/**
 * 改每批条数：保留已应用的连续前缀，只重切剩余尾部，绝不截断 Scope。
 */
export function replanLifecycleSize(args: {
  lifecycle: FrozenChunkLifecycle;
  cuesA: readonly TimedCue[];
  cuesB?: readonly TimedCue[];
  chunkSize: number;
  nextPlanId: () => number;
}): FrozenChunkLifecycle {
  const { lifecycle: lc } = args;
  if (!lc.plan.chunks.length) return lc;
  const nextPlan = replanRemaining(
    lc.plan,
    (id) => Boolean(lc.applied[id]),
    args.cuesA,
    args.cuesB ?? [],
    args.chunkSize,
  );
  if (sameChunkPlan(lc.plan, nextPlan)) return lc;
  return {
    ...lc,
    planId: args.nextPlanId(),
    plan: nextPlan,
  };
}

/** 从最近一份可安全匹配当前条数的快照恢复。 */
export function restoreLifecycleSnapshot(
  lc: FrozenChunkLifecycle,
  currentTotal: number,
  currentRevision: number,
): FrozenChunkLifecycle | null {
  const snap = lc.history.find((item) => item.total === currentTotal);
  if (!snap) return null;
  return {
    ...lc,
    plan: snap.plan,
    applied: { ...snap.applied },
    expectedRevision: currentRevision,
    stale: false,
    staleReason: '',
    history: lc.history.filter((item) => item !== snap),
  };
}
