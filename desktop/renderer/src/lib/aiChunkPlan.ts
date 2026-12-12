/**
 * AI 外发分批的唯一引擎（纯函数，无 DOM / 无 $state / 无网络）。
 *
 * 为什么必须只有一个引擎：2026-12-11 之前，润色 / 翻译 / 重排三页各自养着一套
 * 分批状态（`aiSegments` 的双源长片自动分段、`cueBatch` 的裸条号批次、
 * `segmentPlan` 的时间锚定分段），互相劫持。最致命的一条：
 * `setReshapeBatchSize(220)` 会把「每段切多大」误执行成「把整个工作范围截断成
 * 1–220」，随后 `canSegment` 变 false，分批复选框当场取消勾选、且再也勾不上——
 * 用户被永久困在第 1–220 条，第 221 条以后永远复制不出来。
 *
 * 这个模块用「Scope（处理范围）× ChunkPlan（显式分批计划）」两个**正交**概念
 * 取代上述三套东西，并把五条硬不变量写死在这里：
 *
 * 1. 改「每批条数」只重切批次，**绝不截断 Scope**；
 * 2. 单源 / 双源 / 任意条数都能自由开关分批，没有隐式门禁；
 * 3. 切点按「目标条数 + 静音间隙最大处」找，不按视频时长均分；
 * 4. 批次区间冻结在**原稿 1 基坐标**上，后续平移交给调用方（重排用 delta）；
 * 5. 已应用的前缀在重切时必须原样保留（`replanRemaining()`）。
 *
 * 单测：`desktop/test/aiChunkPlan.test.mjs`。
 */

/** 一条时间轴条目的最小信息。 */
export interface TimedCue {
  start: number;
  end: number;
  /** 双源切点时只用来估算字符量；单源可省略。 */
  text?: string;
}

/** 处理范围：1 基、含两端。 */
export interface ChunkScope {
  from: number;
  to: number;
}

/** 一批。`from` / `to` 是**原稿** 1 基条号，含两端。 */
export interface Chunk {
  /** 稳定身份 = 原稿起条号（与 `reshapePlan.segmentKey()` 同口径）。 */
  id: string;
  /** 1 基批号。 */
  index: number;
  from: number;
  to: number;
  count: number;
  /** 该批在原稿上的时间窗（秒），只用于展示与提示词前缀。 */
  start: number;
  end: number;
}

export interface ChunkPlan {
  enabled: boolean;
  chunkSize: number;
  scopeFrom: number;
  scopeTo: number;
  /** 严格覆盖 `[scopeFrom, scopeTo]`：不重叠、不漏句；`enabled=false` 时是 1 批。 */
  chunks: Chunk[];
}

/** 每批条数的上下限：太小等于逐条，太大等于不分批。 */
export const MIN_CHUNK_SIZE = 20;
export const MAX_CHUNK_SIZE = 2000;
/** 默认每批条数（与旧的 `DEFAULT_BATCH_SIZE` 一致，迁移期数字不变）。 */
export const DEFAULT_CHUNK_SIZE = 150;

/** 长片默认自动分批的阈值（Q3 定稿）。 */
export const RECOMMEND_SINGLE_CUES = 250;
export const RECOMMEND_DUAL_CUES = 400;
export const RECOMMEND_CHARS = 60_000;

export const EMPTY_CHUNK_PLAN: ChunkPlan = {
  enabled: false,
  chunkSize: DEFAULT_CHUNK_SIZE,
  scopeFrom: 0,
  scopeTo: 0,
  chunks: [],
};

export function clampChunkSize(size: number): number {
  const value = Math.floor(Number(size) || 0);
  if (!Number.isFinite(value) || value <= 0) return DEFAULT_CHUNK_SIZE;
  return Math.min(MAX_CHUNK_SIZE, Math.max(MIN_CHUNK_SIZE, value));
}

function normalizeScope(scope: ChunkScope, total: number): ChunkScope {
  if (total <= 0) return { from: 0, to: 0 };
  const from = Math.min(Math.max(1, Math.floor(scope.from || 1)), total);
  const rawTo = Math.floor(scope.to || total);
  const to = Math.min(Math.max(from, rawTo), total);
  return { from, to };
}

/**
 * 边界处的静音分：越大越适合断开。与旧 `aiSegments.boundaryScore()` 同口径
 * （单源看 A 的间隙；双源综合 `gapA + 0.7 * gapB`），搬进这里是因为它现在
 * 是**唯一**的切点判据。
 *
 * `boundary` 是「下一批的第一条」的 1 基条号，因此间隙取 `cues[boundary-2].end`
 * 到 `cues[boundary-1].start`。
 */
function boundaryScore(
  cuesA: readonly TimedCue[],
  cuesB: readonly TimedCue[],
  boundary: number,
): number {
  const prev = cuesA[boundary - 2];
  const next = cuesA[boundary - 1];
  if (!prev || !next) return Number.NEGATIVE_INFINITY;
  const gapA = Math.max(0, Number(next.start) - Number(prev.end));
  let gapB = 0;
  if (cuesB.length) {
    const at = (Number(prev.end) + Number(next.start)) / 2;
    let before: TimedCue | null = null;
    let after: TimedCue | null = null;
    for (const cue of cuesB) {
      if (Number(cue.end) <= at) before = cue;
      else if (!after && Number(cue.start) >= at) after = cue;
    }
    if (before && after) gapB = Math.max(0, Number(after.start) - Number(before.end));
    else if (before) gapB = Math.max(0, at - Number(before.end));
    else if (after) gapB = Math.max(0, Number(after.start) - at);
  }
  return gapA + gapB * 0.7;
}

function makeChunk(
  cuesA: readonly TimedCue[],
  index: number,
  from: number,
  to: number,
): Chunk {
  return {
    id: String(from),
    index,
    from,
    to,
    count: Math.max(0, to - from + 1),
    start: Number(cuesA[from - 1]?.start ?? 0),
    end: Number(cuesA[to - 1]?.end ?? 0),
  };
}

/**
 * 在 `[scopeFrom, scopeTo]` 内按目标条数切批，切点吸附到静音间隙最大处。
 *
 * 五条不变量里最容易踩的两条在这里落实：
 * - **绝不截断**：返回值恒好覆盖 `scopeFrom..scopeTo`，改 `chunkSize` 只会改变
 *   切点位置，不会把 `to` 变成 `from + chunkSize - 1`；
 * - **尾部不甩小尾巴**：最后剩余 `<= chunkSize + tolerance` 时并入末批。
 */
export function buildChunkPlan(
  cuesA: readonly TimedCue[],
  cuesB: readonly TimedCue[] = [],
  scope: ChunkScope = { from: 1, to: cuesA.length },
  chunkSize: number = DEFAULT_CHUNK_SIZE,
  enabled = true,
): ChunkPlan {
  const total = cuesA.length;
  const size = clampChunkSize(chunkSize);
  const span = normalizeScope(scope, total);
  if (!span.from || span.to < span.from) {
    return { ...EMPTY_CHUNK_PLAN, chunkSize: size, enabled: false };
  }
  if (!enabled) {
    return {
      enabled: false,
      chunkSize: size,
      scopeFrom: span.from,
      scopeTo: span.to,
      chunks: [makeChunk(cuesA, 1, span.from, span.to)],
    };
  }

  const tolerance = Math.min(20, Math.floor(size * 0.15));
  const minRun = Math.max(1, Math.floor(size / 3));
  const chunks: Chunk[] = [];
  let start = span.from;

  while (start <= span.to) {
    const remaining = span.to - start + 1;
    if (remaining <= size + tolerance) {
      chunks.push(makeChunk(cuesA, chunks.length + 1, start, span.to));
      break;
    }
    const ideal = start + size;
    const lo = Math.max(start + minRun, ideal - tolerance);
    const hi = Math.min(span.to - minRun + 1, ideal + tolerance);
    let best = Math.min(Math.max(ideal, start + 1), span.to);
    if (lo <= hi) {
      let bestScore = Number.NEGATIVE_INFINITY;
      let bestDistance = Number.POSITIVE_INFINITY;
      for (let boundary = lo; boundary <= hi; boundary += 1) {
        const score = boundaryScore(cuesA, cuesB, boundary);
        if (!Number.isFinite(score)) continue;
        const distance = Math.abs(boundary - ideal);
        // 间隙更大的赢；间隙一样大时取离理想切点更近的（全平局时正好落在 ideal）。
        if (score > bestScore + 1e-9 || (Math.abs(score - bestScore) <= 1e-9 && distance < bestDistance)) {
          bestScore = score;
          bestDistance = distance;
          best = boundary;
        }
      }
    }
    // 兜底：切点必须严格前进，否则死循环。
    const cut = Math.min(Math.max(best, start + 1), span.to);
    chunks.push(makeChunk(cuesA, chunks.length + 1, start, cut - 1));
    start = cut;
  }

  return { enabled: true, chunkSize: size, scopeFrom: span.from, scopeTo: span.to, chunks };
}

/**
 * Q3 定稿：进页时该不该默认打开分批。
 *
 * **只用于初始化**。用户手动点过开关之后，调用方必须记住 `touched` 并不再问这里。
 */
export function shouldRecommendChunking(input: {
  scopeCount: number;
  dual: boolean;
  /** 双源时 B 落在 Scope 时间窗内的条数（单源传 0）。 */
  dualCount?: number;
  /** Scope 内 A + B 的总字符数。 */
  chars?: number;
}): boolean {
  const count = Math.max(0, Math.floor(input.scopeCount || 0));
  if (count <= 0) return false;
  const chars = Math.max(0, Number(input.chars) || 0);
  if (chars > RECOMMEND_CHARS) return true;
  if (input.dual) return count + Math.max(0, Math.floor(input.dualCount ?? 0)) > RECOMMEND_DUAL_CUES;
  return count > RECOMMEND_SINGLE_CUES;
}

/** Scope 内 A 的字符数（Q3 判定用，避免各页面各写一遍 reduce）。 */
export function countChars(cues: readonly TimedCue[], scope?: ChunkScope): number {
  if (!cues.length) return 0;
  const span = scope ? normalizeScope(scope, cues.length) : { from: 1, to: cues.length };
  let n = 0;
  for (let i = span.from - 1; i < span.to; i += 1) n += cues[i]?.text?.length ?? 0;
  return n;
}

/** 双源时 B 有多少条落在 `[startSec, endSec)` 里（Q3 判定用）。 */
export function countCuesInWindow(cues: readonly TimedCue[], startSec: number, endSec: number): number {
  if (!cues.length) return 0;
  let n = 0;
  for (const cue of cues) {
    if (Number(cue.end) > startSec && Number(cue.start) < endSec) n += 1;
  }
  return n;
}

/**
 * 已应用的前缀原样保留，只把剩余尾部按新的 `chunkSize` 重切。
 *
 * 这是「改每批条数」在**已有成果之后**唯一允许的行为（Q4 / §2.1 不变量 4）：
 * 已写进核对台的批次绝不能被静默重切或清空。
 *
 * 只认**从第 1 批开始的连续前缀**：第 3 批做完了但第 2 批没做，说明坐标系里
 * 有洞，整份重切比猜一个更安全。
 */
export function replanRemaining(
  plan: ChunkPlan,
  isApplied: (id: string) => boolean,
  cuesA: readonly TimedCue[],
  cuesB: readonly TimedCue[] = [],
  chunkSize: number = plan.chunkSize,
): ChunkPlan {
  const size = clampChunkSize(chunkSize);
  if (!plan.enabled || !plan.chunks.length) {
    return buildChunkPlan(cuesA, cuesB, { from: plan.scopeFrom, to: plan.scopeTo }, size, plan.enabled);
  }
  let keep = 0;
  while (keep < plan.chunks.length && isApplied(plan.chunks[keep].id)) keep += 1;
  if (keep === 0) {
    return buildChunkPlan(cuesA, cuesB, { from: plan.scopeFrom, to: plan.scopeTo }, size, true);
  }
  const kept = plan.chunks.slice(0, keep);
  const tailFrom = kept[keep - 1].to + 1;
  if (tailFrom > plan.scopeTo) {
    return { ...plan, chunkSize: size, chunks: kept };
  }
  const tail = buildChunkPlan(
    cuesA,
    cuesB,
    { from: tailFrom, to: plan.scopeTo },
    size,
    true,
  ).chunks;
  return {
    enabled: true,
    chunkSize: size,
    scopeFrom: plan.scopeFrom,
    scopeTo: plan.scopeTo,
    chunks: [...kept, ...tail.map((chunk, i) => ({ ...chunk, index: keep + i + 1 }))],
  };
}

/** 批次的 1 基区间（原稿坐标）。 */
export function chunkRange(chunk: Chunk): ChunkScope {
  return { from: chunk.from, to: chunk.to };
}

/** 批次摘要：`第 2/3 批 · 00:01–08:42 · 218 条`。 */
export function chunkLabel(
  chunk: Chunk,
  total: number,
  fmt: (sec: number) => string,
): string {
  return `第 ${chunk.index}/${Math.max(1, total)} 批 · ${fmt(chunk.start)}–${fmt(chunk.end)} · ${chunk.count} 条`;
}

export type ChunkStatus = 'todo' | 'copied' | 'draft' | 'applied';

/** 批次状态：应用过 > 有待应用草稿 > 已复制待粘 > 未开始。 */
export function chunkStatus(
  id: string,
  state: { applied?: Record<string, unknown>; draft?: Record<string, unknown>; copied?: Record<string, unknown> },
): ChunkStatus {
  if (state.applied?.[id]) return 'applied';
  if (state.draft?.[id]) return 'draft';
  if (state.copied?.[id]) return 'copied';
  return 'todo';
}

/** 下一个还没应用的批次（1 基批号）；全部完成返回 0。 */
export function nextTodoChunk(plan: ChunkPlan, isApplied: (id: string) => boolean): number {
  const hit = plan.chunks.find((chunk) => !isApplied(chunk.id));
  return hit ? hit.index : 0;
}

/** 计划是不是同一套坐标（只比批次边界，不比时间，时间不影响切法）。 */
export function sameChunkPlan(a: ChunkPlan, b: ChunkPlan): boolean {
  if (a.enabled !== b.enabled || a.chunkSize !== b.chunkSize) return false;
  if (a.scopeFrom !== b.scopeFrom || a.scopeTo !== b.scopeTo) return false;
  if (a.chunks.length !== b.chunks.length) return false;
  return a.chunks.every((chunk, i) => chunk.from === b.chunks[i].from && chunk.to === b.chunks[i].to);
}

/**
 * 现有计划是否已经与「当前范围 / 条数」一致（`ensureAiChunkPlan` 的判定核心）。
 *
 * **空范围必须直接判「一致」**（2026-12-12 内存生命周期 P2 根因）：没有字幕时
 * `clipSpan()` 给 `{from: 1, to: 0}`，而 `buildChunkPlan()` 对空范围返回
 * `EMPTY_CHUNK_PLAN`（`scopeFrom: 0`）——两者**永远不等**，于是「重建 → 写回 →
 * 调用方的 `$effect` 读到刚写的东西 → 再重建」无限自激，
 * 现场表现为切到「AI 润色 / 导出 / 词库 / 风格」时渲染进程 170% CPU、
 * 日志刷满 `effect_update_depth_exceeded`。空范围没有任何可分批的内容，
 * 判定为「一致」既是正确的，也是终止循环的关键。
 */
export function chunkPlanInSync(args: {
  span: { from: number; to: number; count: number };
  plan: ChunkPlan;
  planCueCount: number;
  cueCount: number;
  chunkOn: boolean;
}): boolean {
  if (!args.span.count) return true;
  return (
    args.planCueCount === args.cueCount
    && args.plan.scopeFrom === args.span.from
    && args.plan.scopeTo === args.span.to
    && !(args.chunkOn && !args.plan.enabled)
  );
}
