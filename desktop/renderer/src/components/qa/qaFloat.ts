/**
 * 质检浮窗位置与尺寸持久化纯函数。
 */

import type { TimelineQaKind } from '../../lib/timelineQa';

export function buildChapterFilterPills<T extends { id: string; title: string; start: number; end: number }>(
  source: 'handoff' | 'timeline' | 'listen',
  chapterRanges: T[],
  timelineActiveAll: { start: number; end: number }[],
  handoffItems: { chapter_id?: string; start: number | string; end: number | string }[],
  items: { start: number | string; end: number | string }[],
  inChapter: (start: number, end: number, ch: T) => boolean,
): (T & { count: number })[] {
  if (!chapterRanges.length) return [];
  return chapterRanges.map((ch) => {
    let count = 0;
    if (source === 'timeline') {
      count = timelineActiveAll.filter((it) => inChapter(it.start, it.end, ch)).length;
    } else if (source === 'handoff') {
      count = handoffItems.filter((it) =>
        it.chapter_id ? it.chapter_id === ch.id : inChapter(Number(it.start), Number(it.end), ch),
      ).length;
    } else {
      count = items.filter((it) => inChapter(Number(it.start), Number(it.end), ch)).length;
    }
    return { ...ch, count };
  });
}

export const TIMELINE_FILTERS: {
  key: 'all' | 'read' | 'time' | 'collide' | 'newline' | 'text';
  label: string;
  kinds: TimelineQaKind[];
}[] = [
  {
    key: 'all',
    label: '全部',
    kinds: [
      'cps',
      'flash',
      'ghost',
      'overlap',
      'gap',
      'newline',
      'charset',
      'omit',
      'glossary',
      'untranslated',
      'cpl',
    ],
  },
  { key: 'read', label: '速度', kinds: ['cps'] },
  { key: 'time', label: '长短', kinds: ['flash', 'ghost'] },
  { key: 'collide', label: '碰撞', kinds: ['overlap', 'gap'] },
  { key: 'newline', label: '换行', kinds: ['newline'] },
  { key: 'text', label: '规范', kinds: ['charset', 'omit', 'glossary', 'untranslated', 'cpl'] },
];

export const QA_FLOAT_KEY = 'kikusub.qaPanel.v2';
export const QA_MIN_W = 320;
export const QA_MIN_H = 240;
export const QA_MARGIN = 8;

export interface FloatBox {
  x: number;
  y: number;
  w: number;
  h: number;
}

export function viewportSize(): { w: number; h: number } {
  if (typeof window === 'undefined') return { w: 1440, h: 900 };
  return { w: window.innerWidth, h: window.innerHeight };
}

/** 默认浮窗位置：内容区左下，避开侧栏与右侧检查器。 */
export function defaultFloatBox(): FloatBox {
  const { w: vw, h: vh } = viewportSize();
  const w = Math.min(420, Math.max(QA_MIN_W, vw - 32));
  const h = Math.min(500, Math.max(QA_MIN_H, vh - 120));
  return {
    x: Math.max(QA_MARGIN, Math.min(252, vw - w - QA_MARGIN)),
    y: Math.max(QA_MARGIN, vh - h - 46),
    w,
    h,
  };
}

export function clampFloatBox(box: FloatBox): FloatBox {
  const { w: vw, h: vh } = viewportSize();
  const w = Math.min(Math.max(box.w, QA_MIN_W), Math.max(QA_MIN_W, vw - QA_MARGIN * 2));
  const h = Math.min(Math.max(box.h, QA_MIN_H), Math.max(QA_MIN_H, vh - QA_MARGIN * 2));
  return {
    w,
    h,
    x: Math.min(Math.max(box.x, QA_MARGIN), Math.max(QA_MARGIN, vw - w - QA_MARGIN)),
    y: Math.min(Math.max(box.y, QA_MARGIN), Math.max(QA_MARGIN, vh - h - QA_MARGIN)),
  };
}

export function persistFloatBox(box: FloatBox): void {
  try {
    localStorage.setItem(QA_FLOAT_KEY, JSON.stringify(box));
  } catch {
    /* 忽略 */
  }
}

export function computeFloatDragBox(
  start: { sx: number; sy: number; x: number; y: number },
  clientX: number,
  clientY: number,
  box: FloatBox,
): FloatBox {
  const { w: vw, h: vh } = viewportSize();
  return {
    ...box,
    x: Math.min(Math.max(QA_MARGIN, start.x + clientX - start.sx), Math.max(QA_MARGIN, vw - box.w - QA_MARGIN)),
    y: Math.min(Math.max(QA_MARGIN, start.y + clientY - start.sy), Math.max(QA_MARGIN, vh - box.h - QA_MARGIN)),
  };
}

export function computeFloatResizeBox(
  start: { sx: number; sy: number; w: number; h: number },
  clientX: number,
  clientY: number,
  box: FloatBox,
): FloatBox {
  const { w: vw, h: vh } = viewportSize();
  return {
    ...box,
    w: Math.min(Math.max(QA_MIN_W, start.w + clientX - start.sx), Math.max(QA_MIN_W, vw - box.x - QA_MARGIN)),
    h: Math.min(Math.max(QA_MIN_H, start.h + clientY - start.sy), Math.max(QA_MIN_H, vh - box.y - QA_MARGIN)),
  };
}

export function loadFloatBox(): FloatBox {
  try {
    const raw = JSON.parse(localStorage.getItem(QA_FLOAT_KEY) || 'null');
    if (
      raw &&
      Number.isFinite(raw.x) &&
      Number.isFinite(raw.y) &&
      Number.isFinite(raw.w) &&
      Number.isFinite(raw.h)
    ) {
      return clampFloatBox({ x: raw.x, y: raw.y, w: raw.w, h: raw.h });
    }
  } catch {
    /* 手改坏：回默认位置 */
  }
  return defaultFloatBox();
}
