/**
 * 校对断点（进度书签）的纯计算。
 *
 * 断点是**全片唯一**的一条水位线：像校对员停笔时把蓝铅笔横压在台本某一行下面。
 * 它记录的不只是一个时间码，还带当时那一句的身份（下标 / 起止 / 原文快照），
 * 所以中间删掉一句、切割一段之后，重新打开还能「准确或就近」落回同一个位置：
 *
 * 1. 下标仍然指着一句**起止几乎相同**的字幕 → 就是它（准）；
 * 2. 下标漂了，但时间码落在某一句里 → 用那一句（就近）；
 * 3. 都不行（表被整批重写）→ 按起点离水位线最近的一句兜底。
 *
 * **零运行时相对导入**：`node --test` 直接加载 `.ts` 时 ESM 不给无扩展名路径
 * 补 `.ts`，所以这里不 import `./time`，只带一个 5 行的紧凑时间码格式化。
 */
import type { Cue, ReviewBookmark } from './api';

const pad = (n: number, w = 2) => String(n).padStart(w, '0');

/** 与 `lib/time.ts` 的 `tcShort` 同口径（MM:SS.mmm），这里内联以保持零依赖。 */
export function shortTime(sec: number): string {
  const value = Math.max(0, Number(sec) || 0);
  const minutes = Math.floor(value / 60);
  const rest = value % 60;
  return `${pad(minutes)}:${pad(Math.floor(rest))}.${pad(Math.round((rest % 1) * 1000), 3)}`;
}

/** 下标仍然可信的容差：编辑 / 局部重转会轻微挪动起止，超过它就不再认下标。 */
export const SAME_CUE_SLOP = 0.6;

export interface BookmarkAnchor {
  time: number;
  cue_index: number;
  cue_start: number;
  cue_end: number;
  text: string;
  at?: number;
}

/** 当前句 → 要提交给服务端的锚点（时间码就是这一句的入点）。 */
export function bookmarkFromCue(cue: Cue, index: number, at = 0): BookmarkAnchor {
  return {
    time: round3(cue.start),
    cue_index: index,
    cue_start: round3(cue.start),
    cue_end: round3(cue.end),
    text: String(cue.text || '').slice(0, 200),
    at,
  };
}

/** 没有字幕时，水位线就是播放头本身（用户可能还没转写就标了一下）。 */
export function bookmarkFromPlayhead(time: number, at = 0): BookmarkAnchor {
  return {
    time: round3(Math.max(0, time)),
    cue_index: -1,
    cue_start: round3(Math.max(0, time)),
    cue_end: round3(Math.max(0, time)),
    text: '',
    at,
  };
}

function round3(value: number): number {
  return Math.round(value * 1000) / 1000;
}

function normText(text: unknown): string {
  return String(text ?? '').replace(/\s+/g, ' ').trim();
}

/**
 * 断点落在第几句（0 基）；没有字幕时返回 -1。
 *
 * 返回的是「这一行 / 这一块」的下标：双语同区间的多行会取第一条，与表格
 * 页边记号、`cueBlockAtX` 的口径一致。
 */
export function resolveBookmarkIndex(
  cues: readonly Cue[],
  bookmark: ReviewBookmark | BookmarkAnchor | null | undefined,
): number {
  if (!cues.length || !bookmark) return -1;
  const anchorStart = Number.isFinite(bookmark.cue_start)
    ? Number(bookmark.cue_start)
    : Number(bookmark.time);
  const anchorText = normText(bookmark.text);
  const index = Number(bookmark.cue_index);
  if (Number.isInteger(index) && index >= 0 && index < cues.length) {
    const cue = cues[index];
    const sameStart = Math.abs(cue.start - bookmark.cue_start) <= SAME_CUE_SLOP;
    const sameText = anchorText && normText(cue.text) === anchorText;
    if (sameStart || sameText) return index;
  }
  // 时间码落在某一句里：整表重写后最可靠的就近依据。
  const time = Number(bookmark.time);
  if (Number.isFinite(time)) {
    for (let i = 0; i < cues.length; i += 1) {
      if (cues[i].start <= time && time <= cues[i].end) return i;
    }
  }
  // 兜底：起点离锚点最近的一句（总比「断点丢了」好）。
  let best = -1;
  let bestDelta = Number.POSITIVE_INFINITY;
  for (let i = 0; i < cues.length; i += 1) {
    const delta = Math.abs(cues[i].start - anchorStart);
    if (delta < bestDelta) {
      best = i;
      bestDelta = delta;
    }
  }
  return best;
}

/** 断点是否就落在这一句上（表格页边画蓝铅笔线用）。 */
export function bookmarkOnCue(
  cues: readonly Cue[],
  bookmark: ReviewBookmark | BookmarkAnchor | null | undefined,
  index: number,
): boolean {
  return index >= 0 && resolveBookmarkIndex(cues, bookmark) === index;
}

/** 「第 520 句 · 00:47:11.640」；没有断点时返回空串。 */
export function bookmarkLabel(
  bookmark: ReviewBookmark | BookmarkAnchor | null | undefined,
  timeText: (seconds: number) => string = shortTime,
  cues?: readonly Cue[],
): string {
  if (!bookmark) return '';
  const parts: string[] = [];
  // 徽章上的句号必须和「跳回会落在哪一句」一致：中间删过一句之后，快照里的
  // cue_index 只是当时的身份，真正落点是 `resolveBookmarkIndex` 重新算出来的那个。
  const index =
    cues && cues.length ? resolveBookmarkIndex(cues, bookmark) : Number(bookmark.cue_index);
  const text = normText(bookmark.text);
  if (Number.isInteger(index) && index >= 0) parts.push(`第 ${index + 1} 句`);
  else if (text) parts.push('手写位置');
  const time = Number(bookmark.time);
  if (Number.isFinite(time)) parts.push(timeText(time));
  return parts.join(' · ');
}

/**
 * 「标记 / 推进」的目标。
 *
 * 断点已经在这一句上时，再按一次就推进到下一句——用户想「一路标过去」时
 * 不必先动播放头再按。没有下一句就停在本句（不跳回片头）。
 */
export function nextBookmarkTarget(
  cues: readonly Cue[],
  bookmark: ReviewBookmark | BookmarkAnchor | null | undefined,
  selected: number,
  playhead: number,
): { time: number; cue_index: number } {
  if (!cues.length) return { time: Math.max(0, playhead), cue_index: -1 };
  const current = selected >= 0 && selected < cues.length ? selected : 0;
  const onCurrent = bookmark ? resolveBookmarkIndex(cues, bookmark) === current : false;
  const target = onCurrent ? Math.min(current + 1, cues.length - 1) : current;
  return { time: cues[target].start, cue_index: target };
}

/**
 * 导入页「最近打开」上的续接摘要：`上次校对到第 520 句 · 00:47`。
 *
 * 只读渲染层缓存（`localStorage`），不为了这一行去请求服务端；服务端在绑定
 * 媒体时会把权威值重新送回核对台。
 */
export function resumeHint(
  bookmark: { cue_index?: number; time?: number } | null | undefined,
  timeText: (seconds: number) => string = shortTime,
): string {
  if (!bookmark) return '';
  const index = Number(bookmark.cue_index);
  const time = Number(bookmark.time);
  const head =
    Number.isInteger(index) && index >= 0 ? `第 ${index + 1} 句` : '手动位置';
  return Number.isFinite(time) ? `上次校对到${head} · ${timeText(time)}` : `上次校对到${head}`;
}

/**
 * ⌘B 的「该标哪一句」——把纯计算从 store 里彻底拿出来（2026-11-27 复核）。
 *
 * 用户的实际操作序列是：在 Cue 文本框里改完第 3 句 → 用鼠标选到第 7 句 →
 * 按 ⌘B。这时「当前句」必须是**第 7 句**（`play.selected`），不能是文本框里
 * 那个还没失焦的草稿、也不是播放头附近的一句。所以这里只认 `selected`，
 * 播放头只在「没有选中行」时兜底。
 *
 * 返回 `onCurrent=true` 表示断点本来就在这一句上——调用方据此把提示文案写成
 * 「推进」而不是「标记」（行为本身就是 `nextBookmarkTarget` 的推进）。
 */
export interface MarkBookmarkPlan {
  /** 目标下标；-1 = 没有字幕，标在播放头。 */
  cue_index: number;
  /** 目标句的入点（`cue_index = -1` 时是播放头）。 */
  time: number;
  /** 断点本来就在当前句上（这次是「推进」到下一句）。 */
  onCurrent: boolean;
  /** 当前句是否来自 `selected`（false = 没有选中行，用了播放头兜底）。 */
  fromSelection: boolean;
}

export function planMarkBookmark(
  cues: readonly Cue[],
  bookmark: ReviewBookmark | BookmarkAnchor | null | undefined,
  selected: number,
  playhead: number,
): MarkBookmarkPlan {
  if (!cues.length) {
    return {
      cue_index: -1,
      time: Math.max(0, Number(playhead) || 0),
      onCurrent: false,
      fromSelection: false,
    };
  }
  // 没有有效选中行时，用播放头落在哪一句兜底（总比默默标第 1 句好）。
  let current = selected >= 0 && selected < cues.length ? selected : -1;
  const fromSelection = current >= 0;
  if (current < 0) {
    const hit = resolveBookmarkIndex(
      cues,
      { time: playhead, cue_index: -1, cue_start: playhead, cue_end: playhead, text: '' },
    );
    current = hit >= 0 ? hit : 0;
  }
  const onCurrent = bookmark ? resolveBookmarkIndex(cues, bookmark) === current : false;
  const target = onCurrent ? Math.min(current + 1, cues.length - 1) : current;
  return {
    cue_index: target,
    time: cues[target].start,
    onCurrent,
    fromSelection,
  };
}
