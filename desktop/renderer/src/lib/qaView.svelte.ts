/**
 * 「质检待核」面板的持久化视图状态（独立于 `store.svelte.ts`，严守大文件预算红线 #11）。
 *
 * 为什么独立成模块：
 * 右侧检查器顶层页签（当前条目 / 质检待核 / 章节）切换或浮窗/停靠切换时，
 * 子组件可能被卸载重建。将子页签、筛选器与章节筛选统一收拢到此处，保证切页签
 * 100% 记忆用户最后停留位置，彻底杜绝「切回质检待核被强制跳回人耳交接」的回归。
 */
import type { ChapterMark } from './api';
import { app, qa, setView } from './store.svelte';

export type QaSource = 'handoff' | 'timeline' | 'listen';
export type HandoffFilter = 'pending' | 'resolved' | 'all';
export type TimelineFilter = 'all' | 'read' | 'time' | 'collide' | 'newline' | 'dismissed';
export type ListenFilter = 'pending' | 'done' | 'all';
export type ListenGroup = 'miss' | 'low' | 'all';

const SOURCE_KEY = 'kikusub.qaSource';

function readSavedSource(): QaSource {
  if (typeof localStorage === 'undefined') return 'handoff';
  try {
    const raw = localStorage.getItem(SOURCE_KEY);
    if (raw === 'handoff' || raw === 'timeline' || raw === 'listen') return raw;
  } catch {
    /* 隐私模式忽略 */
  }
  return 'handoff';
}

export const qaView = $state<{
  source: QaSource;
  chapterId: string;
  handoffFilter: HandoffFilter;
  timelineFilter: TimelineFilter;
  listenFilter: ListenFilter;
  listenGroup: ListenGroup;
  mediaKey: string;
}>({
  source: readSavedSource(),
  chapterId: 'all',
  handoffFilter: 'pending',
  timelineFilter: 'all',
  listenFilter: 'pending',
  listenGroup: 'miss',
  mediaKey: '',
});

export function setQaSource(next: QaSource): void {
  qaView.source = next;
  if (typeof localStorage !== 'undefined') {
    try {
      localStorage.setItem(SOURCE_KEY, next);
    } catch {
      /* 忽略存储失败 */
    }
  }
}

export function setQaChapter(chapterId: string): void {
  qaView.chapterId = chapterId || 'all';
}

/** 换片时重置章节筛选，保留用户偏好的子页签。 */
export function syncQaViewMedia(mediaKey: string): void {
  if (qaView.mediaKey === mediaKey) return;
  qaView.mediaKey = mediaKey;
  qaView.chapterId = 'all';
  if (qaView.timelineFilter === 'dismissed') {
    qaView.timelineFilter = 'all';
  }
}

/**
 * 显式打开核对台的质检面板并定位到指定子页签（可选锁定章节筛选）。
 * 与被动重挂载不同，仅在用户点击章节卡片徽章或监控抽屉入口时触发一次。
 */
export function openQaPanel(target: QaSource, chapterId = ''): void {
  setView('review');
  app.inspectorOpen = true;
  app.inspectorTab = 'qa';
  qa.open = true;
  setQaSource(target);
  if (chapterId) {
    qaView.chapterId = chapterId;
  }
}

export interface QaChapterRange {
  id: string;
  title: string;
  start: number;
  end: number;
}

/** 将章节标记归一化为按时间排序的闭开区间，供人耳交接 / 时间轴 / 听写补漏三栏共用。 */
export function buildQaChapterRanges(
  marks: readonly ChapterMark[],
  duration: number,
): QaChapterRange[] {
  if (!marks.length) return [];
  const dur = Number(duration || 0);
  const ordered = [...marks].sort((a, b) => Number(a.start) - Number(b.start));
  return ordered.map((m, idx) => {
    const s0 = Number(m.start || 0);
    let s1 = m.end !== null && m.end !== undefined ? Number(m.end) : 0;
    if (m.end === null || m.end === undefined) {
      const next = ordered.slice(idx + 1).find((n) => Number(n.start) > s0);
      s1 = next ? Number(next.start) : dur > s0 ? dur : s0 + 1;
    }
    return {
      id: m.id,
      title: m.title || `章节 ${idx + 1}`,
      start: s0,
      end: Math.max(s0, s1),
    };
  });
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
