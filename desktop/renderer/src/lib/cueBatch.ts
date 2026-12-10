/**
 * 条号区间的**只读工具**：夹紧、计数、指纹。
 *
 * 2026-12-11 之前这个模块还负责「本次批次」的全部状态推进（`resizeBatch` /
 * `nextBatch` / `previousBatch` / `isWholeRange` / `batchLabel`），也就是那套
 * 「裸条号分批」。它和 `aiSegments` 的双源长片分段、`segmentPlan` 的时间锚定
 * 分段互相劫持，最终把用户永久锁死在 `1–220`。
 *
 * 那套推进逻辑已经整体退场，分批只走 `aiChunkPlan.ts`。这里只剩**不需要状态**
 * 的三件事，谁都可以放心用：把任意输入夹进范围、数条数、拼指纹。
 *
 * 约定：`from` / `to` 都是 1 基、含两端；`span` 是当前处理范围命中的全片区间。
 */

export interface CueRange {
  from: number;
  to: number;
}

export interface CueSpan extends CueRange {
  count: number;
}

/** 默认每批条数（与 `aiChunkPlan.DEFAULT_CHUNK_SIZE` 同一个数字，迁移期不变）。 */
export const DEFAULT_BATCH_SIZE = 150;

/** 空区间（没有字幕 / 范围里没有条目）。 */
export const EMPTY_RANGE: CueRange = { from: 0, to: 0 };

export function rangeCount(range: CueRange): number {
  return Math.max(0, range.to - range.from + 1);
}

/**
 * 把任意输入夹进 span。`from > to` 时把 `to` 拉回 `from`（不抛错），
 * 这样用户输错一个数字不会让整页状态失效。
 */
export function clampRange(range: CueRange, span: CueSpan): CueRange {
  if (span.count <= 0) return { ...EMPTY_RANGE };
  const min = Math.max(1, span.from);
  const max = Math.max(min, span.to);
  const from = Math.min(Math.max(min, Math.floor(range.from || min)), max);
  const rawTo = Math.floor(range.to || from);
  const to = Math.min(Math.max(from, rawTo), max);
  return { from, to };
}

/**
 * 区间指纹：媒体 + 处理范围 + 当前区间 + 当前表条数。
 *
 * 用在滚动位置记忆与「是不是同一批」的判断上；**不含任何文本内容**，
 * 所以用户中途改前面某句的文字不会让指纹变化。
 */
export function batchKey(
  mediaId: string,
  span: CueSpan,
  range: CueRange,
  total: number,
  extra = '',
): string {
  return [
    mediaId,
    `${span.from}-${span.to}`,
    `${range.from}-${range.to}`,
    String(total),
    extra,
  ].join(':');
}
