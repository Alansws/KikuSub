/**
 * 质检待核三栏共用的「区间章节范围」纯函数（可 `node --test`，不依赖 store）。
 *
 * 2026-12-15 时刻点与章节解耦：
 * - 只有区间章节（`end !== null && end > start`）才是章节；
 * - 零宽时刻点不切分章节、不充数、不生成胶囊（与 `clipRange.ts::chapterScopeOptions`
 *   同一口径，也与 `core/chapters.py::layout_chapters` 的区间语义一致）。
 */
import type { ChapterMark } from './api';

export interface QaChapterRange {
  id: string;
  title: string;
  start: number;
  end: number;
}

/** 将区间章节归一化为按时间排序的闭开区间，供人耳交接 / 时间轴 / 听写补漏三栏共用。 */
export function buildQaChapterRanges(
  marks: readonly ChapterMark[],
  duration: number,
): QaChapterRange[] {
  if (!marks.length) return [];
  const dur = Number(duration || 0);
  return marks
    .filter(
      (m) => m.end !== null && m.end !== undefined && Number(m.end) > Number(m.start || 0),
    )
    .map((m) => {
      const s0 = Math.max(0, Number(m.start || 0));
      const rawEnd = Number(m.end);
      const s1 = dur > 0 ? Math.min(rawEnd, dur) : rawEnd;
      return { mark: m, start: s0, end: Math.max(s0, s1) };
    })
    .filter((item) => item.end > item.start)
    .sort((a, b) => a.start - b.start)
    .map((item, idx) => ({
      id: item.mark.id,
      title: item.mark.title || `章节 ${idx + 1}`,
      start: item.start,
      end: item.end,
    }));
}

/** 判断一个时间区间 `[start, end]` 是否落在指定章节内。 */
export function spanInChapter(
  start: number,
  end: number,
  chapter: QaChapterRange,
): boolean {
  const s = Number(start || 0);
  const e = Number(end ?? s);
  if (e <= s) {
    return s >= chapter.start && s < chapter.end;
  }
  return e > chapter.start && s < chapter.end;
}
