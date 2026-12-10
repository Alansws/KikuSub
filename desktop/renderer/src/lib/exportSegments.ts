/** 导出章节多选的纯计算：不依赖 DOM 或 store，可用 node:test 覆盖。 */
import type { ChapterMark } from './api';
import type { ClipScope, ClipSegment } from './clipRange';
// 显式 `.ts`：本模块被 `node --test` 直接加载（见 tsconfig 的 allowImportingTsExtensions）。
import { formatDuration } from './time.ts';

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
 * 顶栏胶囊的**短标签**（2026-12-10 重做）。
 *
 * 旧版把「选了几个 / 合并还是分章 / 命中几条」全塞进 190px 的胶囊，
 * 必然截断成 `2 个章节（分章）· 982…`——被吃掉的正好是唯一的量化信息。
 * 现在胶囊只回答一个问题：**导哪些章节**。
 * - 合并/分章 → 胶囊内独立的二段控件（行为，不是范围）
 * - 条数/时长 → 弹层头部摘要 + `title` 悬浮（`scopeSummary`）
 *
 * `全片` / `第二章` / `第二章 + 第三章` / `第二章 等 4 章` / `自定义 37:02 → 2:12:45`
 */
export function scopeChipLabel(
  scope: ClipScope,
  opts: { formatClock?: (seconds: number) => string } = {},
): string {
  const segments = scope.segments ?? [];
  const clock = opts.formatClock ?? defaultClock;
  if (segments.length >= 2) {
    const first = segments[0].label || '章节';
    if (segments.length === 2) return `${first} + ${segments[1].label || '章节'}`;
    return `${first} 等 ${segments.length} 章`;
  }
  if (segments.length === 1) return segments[0].label || '章节';
  if (scope.end > 0) return `自定义 ${clock(scope.start)} → ${clock(scope.end)}`;
  return '全片';
}

/**
 * 范围摘要：`2 章 · 95:44 · 982 条` / `整部影片 · 2:12:45 · 982 条`。
 *
 * 只给弹层头部和胶囊的 `title` 用——胶囊本身放不下，也不该放。
 *
 * `cueCount` 是**整片**条数，只在没有段落时使用；有段落时按各段 coverage 累加，
 * 否则多选两章会报出全片的条数（2026-12-10 修正）。
 */
export function scopeSummary(
  scope: ClipScope,
  opts: {
    marks?: ChapterMark[];
    cueCount?: number;
    duration?: number;
    formatClock?: (seconds: number) => string;
  } = {},
): string {
  const segments = scope.segments ?? [];
  const clock = opts.formatClock ?? defaultClock;
  const total = segments.length ? segmentCueCount(opts.marks ?? [], segments) : (opts.cueCount ?? 0);
  const parts: string[] = [];
  if (segments.length) {
    parts.push(segments.length === 1 ? segments[0].label || '1 章' : `${segments.length} 章`);
    parts.push(formatDuration(totalSegmentDuration(segments)));
  } else if (scope.end > 0) {
    parts.push(`${clock(scope.start)} → ${clock(scope.end)}`);
    parts.push(formatDuration(Math.max(0, scope.end - scope.start)));
  } else {
    parts.push('整部影片');
    if (opts.duration && opts.duration > 0) parts.push(formatDuration(opts.duration));
  }
  if (total > 0) parts.push(`${total} 条`);
  return parts.join(' · ');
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
