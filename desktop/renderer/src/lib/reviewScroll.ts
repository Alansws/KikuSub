/**
 * 表格「滚到某一行」的动作（2026-12-09 从 `views/ReviewView.svelte` 抽出）。
 *
 * 为什么抽出来：`ReviewView.svelte` 有 1776 行的体积预算（只许变短，红线 11），
 * 而这次的修法要在视图里新增「筛选切换后重新定位」的接线。滚动本身是纯 DOM 动作，
 * 与核对台的业务状态无关，正好整块搬走——视图只剩一行调用。
 *
 * 滚动口径仍由 `lib/reviewTable.ts` 的 `revealScrollTop()` 决定（已在该模块单测）：
 * 目标行已经在可视区中部就不动，需要滚时把它放到约 40% 处。
 */

import { revealScrollTop } from './reviewTable';

/** 每张表当前那次平滑滚动：同一张表重复调用时取消上一条，避免两个动画互相拉扯。 */
const running = new WeakMap<HTMLElement, number>();

export interface RevealOptions {
  /** 行高（双语是单语的 2 倍，由调用方用 `rowHeightFor()` 算）。 */
  rowHeight: number;
  /** 播放中必须瞬时滚动：平滑滚动会被后台窗口节流，让人以为表格没跟上。 */
  instant?: boolean;
  /** 平滑滚动的时长（毫秒）。暂停时的跳转用它，比浏览器自带 smooth 更干脆。 */
  durationMs?: number;
}

/**
 * 把第 `index` 行（**当前表格滚动坐标系里的行号**，不是 `app.cues` 的真实下标）
 * 滚进视野。行号换算由调用方负责，见 `lib/reviewFlagTable.ts` 的 `scrollRowFor()`。
 */
export function scrollRowIntoView(
  rowsEl: HTMLElement,
  index: number,
  opts: RevealOptions,
): void {
  const prev = running.get(rowsEl);
  if (prev !== undefined) cancelAnimationFrame(prev);
  running.delete(rowsEl);

  const rowH = Math.max(1, opts.rowHeight);
  const target = revealScrollTop({
    index,
    scrollTop: rowsEl.scrollTop,
    viewH: rowsEl.clientHeight,
    rowH,
  });
  if (target === null) return;

  const reduced =
    typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches;
  if (opts.instant || reduced || typeof requestAnimationFrame !== 'function') {
    rowsEl.scrollTop = target;
    return;
  }

  const from = rowsEl.scrollTop;
  const dist = target - from;
  if (Math.abs(dist) < 2) {
    rowsEl.scrollTop = target;
    return;
  }
  const duration = Math.max(1, opts.durationMs ?? 120);
  const t0 = performance.now();
  const step = (now: number) => {
    const k = Math.min(1, (now - t0) / duration);
    // 缓出三次方：起步快、收尾稳，接近 macOS 自己列表的手感
    rowsEl.scrollTop = from + dist * (1 - Math.pow(1 - k, 3));
    if (k < 1) running.set(rowsEl, requestAnimationFrame(step));
    else running.delete(rowsEl);
  };
  running.set(rowsEl, requestAnimationFrame(step));
}
