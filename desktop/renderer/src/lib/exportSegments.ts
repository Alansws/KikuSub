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

/** 命中条数：多段按各段 coverage 去重后相加，单段沿用整片计数。 */
export function segmentCueCount(marks: ChapterMark[], segments: ClipSegment[]): number {
  if (!segments.length) return 0;
  const byId = new Map(marks.map((mark) => [mark.id, mark]));
  let total = 0;
  for (const segment of segments) {
    const mark = segment.chapterId ? byId.get(segment.chapterId) : undefined;
    total += mark?.coverage?.cue_count ?? 0;
  }
  return total;
}

/**
 * 顶栏胶囊文案（清单 §4.2 第 2 条）。
 *
 * `全片 · 982 条` / `章节二 · 320 条` / `2 个章节（合并）· 512 条` /
 * `2 个章节（分章）· 512 条` / `自定义 37:02 → 2:12:30 · 512 条`。
 * 只在这一处拼文案：胶囊、波形、主按钮都读同一份状态。
 */
export function scopeChipLabel(
  scope: ClipScope,
  opts: {
    marks?: ChapterMark[];
    splitByChapter?: boolean;
    cueCount?: number;
    formatClock?: (seconds: number) => string;
  } = {},
): string {
  const segments = scope.segments ?? [];
  const marks = opts.marks ?? [];
  const clock = opts.formatClock ?? defaultClock;
  const total = opts.cueCount ?? segmentCueCount(marks, segments);
  const suffix = total > 0 ? ` · ${total} 条` : '';
  if (segments.length >= 2) {
    const mode = opts.splitByChapter ? '分章' : '合并';
    return `${segments.length} 个章节（${mode}）${suffix}`;
  }
  if (segments.length === 1) {
    const only = segments[0];
    const title = only.label || '章节';
    return `${title}${total > 0 ? ` · ${total} 条` : ''}`;
  }
  if (scope.end > 0) {
    return `自定义 ${clock(scope.start)} → ${clock(scope.end)}${suffix}`;
  }
  const all = opts.cueCount ?? 0;
  return all > 0 ? `全片 · ${all} 条` : '全片';
}

function defaultClock(seconds: number): string {
  const total = Math.max(0, Math.floor(seconds));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  const mm = h > 0 ? String(m).padStart(2, '0') : String(m);
  return h > 0
    ? `${h}:${mm}:${String(s).padStart(2, '0')}`
    : `${mm}:${String(s).padStart(2, '0')}`;
}
