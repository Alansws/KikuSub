/**
 * 按**时间戳锚定**的固定分段清单（K-2a）。
 *
 * 为什么必须换掉「裸条号分批」（清单 §2.2 根因 3）：
 *
 * 重排把第 1–150 条合并成 90 条之后，原第 151 条变成第 91 条。以条号为准的
 * `下一批` 会从 151 开始，直接跳过 60 条；按章节重算则总条数一路缩水，
 * 批次编号全部漂移，最后撞上「分段计划已失效」把页面锁死。
 *
 * 按时间锚定就没有这个问题：第 1 段怎么合并拆分，第 2 段的起点依然是一个
 * **绝对时刻**。段边界、段数、勾选状态全都不动 —— 这是本模块存在的全部理由。
 *
 * 三段职责，刻意分开：
 *  - `planSegments()`：给定「片长 / 条目时间轴 / 每段上限」，切出固定边界；
 *  - `segmentAt()`：任一时刻落在哪一段（**唯一**判定，别处不许另写）；
 *  - `selectInSegment()`：某一段内该处理哪些条目（按下标区间）。
 *
 * 切点尽量落在静音间隙（相邻两条之间最大的空档），这样一段的首尾不会切开
 * 一条字幕 —— 用户看到的分段边界和他在时间轴上看到的空白对得上。
 */

import { DEFAULT_BATCH_SIZE } from './cueBatch.ts';

/** 分段计划里的一段。`key` 只由时间决定，与条号无关。 */
export interface Segment {
  /** 1 基段号。 */
  index: number;
  /** 段起点（秒，含）。 */
  start: number;
  /** 段终点（秒，不含）。 */
  end: number;
  /** 这一段的条目下标区间（0 基、含两端）；空段为 `[-1, -1]`。 */
  fromIndex: number;
  toIndex: number;
  count: number;
}

export interface SegmentPlan {
  segments: Segment[];
  /** 计划身份：只由媒体 + 片长 + 每段上限决定，**不含条数**。 */
  key: string;
  /** 每段上限（条）。 */
  chunkSize: number;
  duration: number;
}

/** 一个最小的时间轴条目：只需要起止。 */
export interface TimedCue {
  start: number;
  end: number;
}

/** 片子还没解析出时长、或没有任何条目时用的空计划。 */
export const EMPTY_PLAN: SegmentPlan = { segments: [], key: '', chunkSize: 0, duration: 0 };

/**
 * 计划身份：**故意不含条数**。
 *
 * 这是与旧 `batchKey` 最本质的差别。重排一段之后条数会变，但计划不该失效：
 * 段边界是时刻，不是条号。只有「换了片 / 片长变了 / 每段上限改了」才需要重切。
 */
export function segmentPlanKey(mediaId: string, duration: number, chunkSize: number): string {
  return `${mediaId}:${duration.toFixed(3)}:${Math.max(1, Math.floor(chunkSize || 1))}`;
}

/**
 * 切分。规则只有三条：
 *
 * 1. 按条数把 `[0, duration)` 均匀切成 `ceil(total / chunkSize)` 段；
 * 2. 每段的目标切点取「该段最后一条的结束时刻」，再往后吸到最近的静音间隙
 *    中点（不超过下一段目标 + 半个段长的容差），保证不切开字幕；
 * 3. 段边界严格递增，且最后一段一定结束在 `duration`。
 *
 * 时间轴为空时退化成按片长均分（仍然给出可点的段轨，只是没有条目）。
 */
export function planSegments(
  cues: readonly TimedCue[],
  duration: number,
  chunkSize: number,
  mediaId = '',
  options: { segmentCount?: number; fixedCuts?: number[] } = {},
): SegmentPlan {
  const size = Math.max(1, Math.floor(chunkSize || DEFAULT_BATCH_SIZE));
  const total = cues.length;
  const span = Math.max(0, Number(duration) || 0);
  if (total <= 0 || span <= 0) return { ...EMPTY_PLAN, chunkSize: size, duration: span };

  // `segmentCount` 已给定时**照它来**，不再按当前条数重算：这是「计划一旦建立
  // 就冻结」的关键。重排把前 150 条合成 90 条之后，若这里重新 ceil(391/150)=3，
  // 段数就从 4 掉到 3，后面所有边界跟着漂 —— 正是要消灭的那个噩梦。
  const count = Math.max(1, Math.floor(options.segmentCount ?? Math.ceil(total / size)));
  // 切点**只**由「片长 + 段数」推到时间轴上，再吸附到静音间隙。
  // 刻意不读 `cues[k*size].start`：那会把条号重新绑回边界，正是旧实现的病根。
  let cuts: number[] = [];
  const frozen = options.fixedCuts;
  if (Array.isArray(frozen) && frozen.length === count) {
    // 已冻结：**原样沿用**此前算出的边界。绝不重新 `snapToGap` —— 切点吸附
    // 依赖当时的时间轴，重排改过前段之后再吸一次就会挪位，那正是要消灭的漂移。
    cuts = frozen.map((value) => Math.min(span, Math.max(0.001, Number(value) || 0)));
    cuts[cuts.length - 1] = span;
  } else {
    for (let k = 1; k < count; k += 1) {
      const ideal = (span * k) / count;
      cuts.push(snapToGap(cues, ideal, size, span));
    }
    cuts.push(span);
  }

  const segments: Segment[] = [];
  let prevCut = 0;
  for (let k = 0; k < cuts.length; k += 1) {
    const end = Math.min(span, Math.max(prevCut + 0.001, cuts[k]));
    // 段内条目：起止与 [prevCut, end) 有重叠的都算（与后端 `select_cues_in_range` 同口径）。
    let fromIndex = -1;
    let toIndex = -1;
    for (let i = 0; i < total; i += 1) {
      const cue = cues[i];
      const hit = Number(cue.end) > prevCut && Number(cue.start) < end;
      if (!hit) {
        if (fromIndex !== -1 && Number(cue.start) >= end) break;
        continue;
      }
      if (fromIndex === -1) fromIndex = i;
      toIndex = i;
    }
    segments.push({
      index: k + 1,
      start: prevCut,
      end,
      fromIndex,
      toIndex,
      count: fromIndex === -1 ? 0 : toIndex - fromIndex + 1,
    });
    prevCut = end;
  }
  return {
    segments,
    key: segmentPlanKey(mediaId, span, size),
    chunkSize: size,
    duration: span,
  };
}

/**
 * 把切点吸到最近的静音间隙。
 *
 * 「间隙」= 第 i 条结束到第 i+1 条开始之间的空白。只在目标切点**附近**
 * （前后各半个段长，且至少 0.5s）找，避免把第 1 段拉得特别长。
 * 找不到就原样返回 —— 宁可切开一条字幕，也不要让段长失控。
 */
function snapToGap(
  cues: readonly TimedCue[],
  target: number,
  size: number,
  span: number,
  window = Math.min(Math.max(size * 1.5, 0.5), span / 2),
): number {
  const total = cues.length;
  if (total < 2) return target;
  let best: number | null = null;
  let bestScore = Number.POSITIVE_INFINITY;
  for (let i = 0; i < total - 1; i += 1) {
    const gapStart = Number(cues[i].end);
    const gapEnd = Number(cues[i + 1].start);
    if (!(gapEnd > gapStart)) continue;
    const mid = (gapStart + gapEnd) / 2;
    const dist = Math.abs(mid - target);
    if (dist > window) continue;
    // 同等距离下优先更宽的间隙（更像是真的换场/换人）。
    const score = dist - Math.min(gapEnd - gapStart, 2.0) * 0.01;
    if (score < bestScore) {
      bestScore = score;
      best = mid;
    }
  }
  if (best === null) return target;
  return Math.min(Math.max(best, 0.001), span - 0.001);
}

/** 某个时刻落在哪一段（1 基）；越界返回 1 / 最后一段，不抛错。 */
export function segmentAt(plan: SegmentPlan, time: number): number {
  const list = plan.segments;
  if (!list.length) return 0;
  const t = Number(time) || 0;
  for (const seg of list) {
    if (t < seg.end) return seg.index;
  }
  return list[list.length - 1].index;
}

/** 段内条目在**当前表**里的 1 基条号区间；空段返回 `{from:0,to:0}`。 */
export function segmentRange(segment: Segment): { from: number; to: number } {
  if (segment.fromIndex < 0) return { from: 0, to: 0 };
  return { from: segment.fromIndex + 1, to: segment.toIndex + 1 };
}

/**
 * 把一份**已冻结**的计划投影到当前表：段数与段边界原样保留，只更新每段
 * 现在包含哪些条目（合并 / 拆分之后会变）。
 *
 * 页面上的用法：`plan` 建立一次（换片、改每段上限、用户显式重切时才重建），
 * 之后每次 `cues` 变化只调这个函数。这样「做到第 3 段」这个进度标记永远有效，
 * 不会因为前面改了几条就整体错位。
 */
export function reprojectPlan(
  plan: SegmentPlan,
  cues: readonly TimedCue[],
  mediaId = '',
): SegmentPlan {
  if (!plan.segments.length) return plan;
  return planSegments(cues, plan.duration, plan.chunkSize, mediaId, {
    segmentCount: plan.segments.length,
    // 每段的 end 就是 cuts 数组的全部元素（长度 = 段数），最后一个是片长。
    fixedCuts: plan.segments.map((seg) => seg.end),
  });
}

/**
 * 计划是否需要对**当前表**重新投影。
 *
 * 段边界不随条数变化，但「这一段现在包含哪几条」会（合并 / 拆分之后）。
 * 用条数 + 媒体 + 片长判断就够了：文本改动不触发重投影。
 */
export function segmentProjectionKey(plan: SegmentPlan, cueCount: number): string {
  return `${plan.key}|${cueCount}`;
}

/** 段轨上的短标签：`1` / `2` …；分段很多时只给段号，不给时间。 */
export function segmentLabel(segment: Segment): string {
  return String(segment.index);
}

/** 段的时间标签：`05:12–10:40`。 */
export function segmentClockLabel(segment: Segment, fmt: (sec: number) => string): string {
  return `${fmt(segment.start)}–${fmt(segment.end)}`;
}
