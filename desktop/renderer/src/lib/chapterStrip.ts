/**
 * 章节色条的展示区间（纯函数，供导出页波形与单测共用）。
 *
 * 两条规则，**缺一不可**：
 *
 * 1. 区间章节的 `end` 只被「下一个**区间章节**的起点」夹紧，绝不被夹在自己
 *    肚子里的时刻点截断。用户在章节面板里看到「章节二 37:01→1:10:53」，
 *    波形上就必须是连续的一条，不能因为 57:10 有个时刻点就从中间断开。
 * 2. `end === null` 的**时刻点**在显示层是**零宽标记**（菱形 + 竖线），
 *    不占区间、不参与「选中/未选」着色。
 *
 * 与容器层（`core/chapters.py::layout_chapters`）的差异是**故意的**：容器里
 * 一个章节必须有长度，时刻点要能被播放器跳转就得占一段（t → 下一条标记起点）；
 * 而时间轴上时刻点是「一个点」，不是「一段」。2026-12-10 之前导出页把两者
 * 混为一谈（`mark.end ?? duration`），每个时刻点都铺一条到片尾的色条盖住真章节，
 * 于是色条在 57:10 / 1:59:42 / 2:10:17 三处被切断、后半段变灰。
 */

import type { ChapterMark } from './api';

export interface ChapterStripItem {
  mark: ChapterMark;
  start: number;
  end: number;
  /** 时刻点：画菱形 + 竖线，不画色条。 */
  isPoint: boolean;
}

export function chapterStripItems(
  marks: readonly ChapterMark[],
  duration: number,
): ChapterStripItem[] {
  const ordered = [...marks].sort((a, b) => a.start - b.start);
  const rangeStarts = ordered
    .filter((mark) => mark.end !== null)
    .map((mark) => mark.start)
    .sort((a, b) => a - b);

  return ordered.map((mark) => {
    if (mark.end === null) {
      return { mark, start: mark.start, end: mark.start, isPoint: true };
    }
    // 下一个**区间章节**的起点（跳过时刻点）；没有就用片长兜底。
    const nextRange = rangeStarts.find((start) => start > mark.start);
    const limit = nextRange ?? (duration > 0 ? duration : Number.POSITIVE_INFINITY);
    const end = Math.max(mark.start, Math.min(mark.end, limit));
    return { mark, start: mark.start, end, isPoint: false };
  });
}

/** 时刻点在时间轴上占的像素宽度（固定热区，绝不按时间跨度算）。 */
export const POINT_HIT_W = 14;

/**
 * 右端拖拽的上限：下一个**区间章节**的起点；时刻点不设上限。
 *
 * 必须与展示口径一致。旧实现取「下一条**标记**」的起点当上限，一旦某个时刻点
 * 落在章节肚子里（章节二 2221–4253 里的 3430），一抓右端抓手 `hi` 就变成 3430，
 * `applyTime()` 立刻把 `drag.end` 夹回去 —— 表现为「一抓就缩」。
 */
export function nextRangeStart(
  marks: readonly ChapterMark[],
  id: string,
  duration: number,
): number {
  const ordered = [...marks].sort((a, b) => a.start - b.start);
  const index = ordered.findIndex((mark) => mark.id === id);
  if (index < 0) return duration;
  const current = ordered[index];
  for (const later of ordered.slice(index + 1)) {
    if (later.end !== null && later.start > current.start) return later.start;
  }
  return duration;
}
