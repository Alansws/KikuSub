/**
 * 导出页波形裁切台的**视窗框选数学**（纯函数，2026-12-14 P3）。
 *
 * 从 `ExportTrimTimeline.svelte` 抽出，动机是两个只有数字能说清的体验问题：
 *
 * 1. **框选后 0 边距撑满**：旧实现 `setView({ start: lo, span: hi - lo })` 把选区
 *    左右贴死在视窗两端，蓝线 `x = 0`、棕褐线 `x = width`——想再往左/往右各拖半帧
 *    对帧时，把手已经贴在边上，一拖就出界。这里给选区左右各留一段微调空隙。
 * 2. **微调把手时视窗跟着跳**：松手又调一次 `commitRange` 就再缩放一次，越调越乱。
 *    `frameSelectionView` 带 `force` 开关，微调路径传 `false`，只有框选松手与
 *    「聚焦选区」才真的重排视窗。
 *
 * 组件只负责把返回值写回 `viewStart / viewSpan`；`node --test` 直接锁这些数字。
 */

import { clampTimelineView, type TimelineView } from './timelineView.ts';

/** 选区两侧留白的下限 / 上限（秒）：短片也留得出可拖的空隙，长片别留成一片空白。 */
const PAD_MIN_S = 1.5;
const PAD_MAX_S = 8;
/** 留白占选区长度的比例（两侧各留 35% → 选区约占视窗 59%）。 */
const PAD_RATIO = 0.35;
/** 「当前视窗已经合适」的判定区间：选区占宽 30%–72%，且两侧各留 ≥ 12%。 */
const KEEP_MIN_RATIO = 0.3;
const KEEP_MAX_RATIO = 0.72;
const KEEP_EDGE_RATIO = 0.12;

/**
 * 选区两侧该留多少秒。
 *
 * 按片长自适应：`duration * 2%` 夹在 `[1.5, 8]` 秒之间。短片（10s）留 1.5s，
 * 一小时长片留 8s——再多就只是把波形压成一条线。
 */
export function selectionPad(selectionSpan: number, duration: number): number {
  const byDuration = Math.min(Math.max(PAD_MIN_S, (duration || 0) * 0.02), PAD_MAX_S);
  return Math.max(byDuration, selectionSpan * PAD_RATIO);
}

/**
 * 框选完成后该用哪个视窗。
 *
 * - `force !== true` 时先判断「现在就已经合适」：选区占宽 30%–72% 且离两侧都
 *   ≥ 12%，就保持原视窗不动（用户本来就在合适的缩放级别下框选，跳一下反而丢方向）；
 * - 否则让选区居中，两侧各留 `selectionPad()`；
 * - 贴片头 / 片尾时只往另一侧补偿，不会把视窗推出 `[0, duration]`。
 */
export function frameSelectionView(
  lo: number,
  hi: number,
  duration: number,
  current: TimelineView,
  options: { force?: boolean; minSpan?: number } = {},
): TimelineView {
  const minSpan = Math.max(0.01, options.minSpan ?? 0.4);
  const total = Math.max(0.01, duration || 0);
  const start = Math.max(0, Math.min(lo, hi));
  const end = Math.min(total, Math.max(lo, hi));
  const selSpan = Math.max(0, end - start);
  if (!(selSpan > 0)) return clampTimelineView(current.start, current.span, total, minSpan);

  if (options.force !== true && isViewComfortable(start, end, current)) return current;

  const pad = selectionPad(selSpan, total);
  let span = Math.min(total, Math.max(minSpan, selSpan + pad * 2));
  let viewStart = start - (span - selSpan) / 2;
  // 贴边补偿：靠片头就起点贴 0、靠片尾就终点贴 duration。
  if (viewStart < 0) viewStart = 0;
  if (viewStart + span > total) viewStart = total - span;
  return clampTimelineView(viewStart, span, total, minSpan);
}

/** 当前视窗下选区是否已经「够好」：占宽 30%–72%，两侧各留 ≥ 12%。 */
export function isViewComfortable(lo: number, hi: number, view: TimelineView): boolean {
  if (!(view.span > 0)) return false;
  const ratio = (hi - lo) / view.span;
  if (ratio < KEEP_MIN_RATIO || ratio > KEEP_MAX_RATIO) return false;
  const leftGap = (lo - view.start) / view.span;
  const rightGap = (view.start + view.span - hi) / view.span;
  return leftGap >= KEEP_EDGE_RATIO && rightGap >= KEEP_EDGE_RATIO;
}

/** 触边自动平移的判定带宽（像素）。 */
export const EDGE_PAN_BAND_PX = 28;
/** 贴边时的最大平移速度（视窗宽度/秒）：0.55 表示 1.8s 推完一屏。 */
const EDGE_PAN_MAX = 0.55;

/**
 * 指针贴到轨道左右边缘时，视窗该往哪边推、推多快。
 *
 * 返回值单位是「**每秒推进多少个视窗宽度**」的正负速度：正值 = 视窗往后（时间增大）
 * 走，负值 = 往前。指针在带内越靠近边缘 / 越出界，速度越大（二次曲线，起手柔和）；
 * 已经顶到 `0` 或 `duration` 时返回 0，避免用户一直按住却「推不动还停不下来」。
 *
 * @param clientX 指针的屏幕横坐标
 * @param rectLeft 轨道左边缘的屏幕横坐标
 * @param rectWidth 轨道宽度（px）
 * @param view 当前视窗
 * @param duration 片长（秒）
 */
export function edgePanDelta(
  clientX: number,
  rectLeft: number,
  rectWidth: number,
  view: TimelineView,
  duration: number,
): number {
  if (!(rectWidth > 0) || !(view.span > 0) || !(duration > 0)) return 0;
  const x = clientX - rectLeft;
  let dir = 0;
  let depth = 0;
  if (x < EDGE_PAN_BAND_PX) {
    dir = -1;
    depth = Math.min(1, (EDGE_PAN_BAND_PX - x) / EDGE_PAN_BAND_PX);
  } else if (x > rectWidth - EDGE_PAN_BAND_PX) {
    dir = 1;
    depth = Math.min(1, (x - (rectWidth - EDGE_PAN_BAND_PX)) / EDGE_PAN_BAND_PX);
  }
  if (dir === 0) return 0;
  // 顶到边界就停：左侧已经在 0，或右侧已经贴到片尾。
  if (dir < 0 && view.start <= 0.001) return 0;
  if (dir > 0 && view.start + view.span >= duration - 0.001) return 0;
  return dir * EDGE_PAN_MAX * depth * depth;
}
