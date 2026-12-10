/** 导出章节多选的纯计算：不依赖 DOM 或 store，可用 node:test 覆盖。 */
import type { ChapterMark } from './api';
import type { ClipScope, ClipSegment } from './clipRange';

export function toggleChapterSelection(selected: string[], chapterId: string): string[] {
  return selected.includes(chapterId)
    ? selected.filter((id) => id !== chapterId)
    : [...selected, chapterId];
}

export function chaptersWithCues(marks: ChapterMark[]): ChapterMark[] {
  return marks.filter((mark) => mark.end !== null && (mark.coverage?.cue_count ?? 0) > 0);
}

export function scopeForChapterSelection(
  marks: ChapterMark[],
  selectedIds: string[],
): ClipScope {
  const selected = new Set(selectedIds);
  const segments: ClipSegment[] = marks
    .filter((mark) => mark.end !== null && selected.has(mark.id))
    .sort((a, b) => a.start - b.start)
    .map((mark) => ({
      start: mark.start,
      end: mark.end as number,
      label: mark.title,
      chapterId: mark.id,
    }));
  if (!segments.length) return { start: 0, end: 0, label: '' };
  const labels = segments.map((part) => part.label).filter(Boolean);
  return {
    start: segments[0].start,
    end: segments[segments.length - 1].end,
    label: labels.join(' + '),
    segments,
  };
}

export function totalSegmentDuration(segments: ClipSegment[]): number {
  return segments.reduce((sum, item) => sum + Math.max(0, item.end - item.start), 0);
}
