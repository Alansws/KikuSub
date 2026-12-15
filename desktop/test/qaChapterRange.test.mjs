import assert from 'node:assert/strict';
import test from 'node:test';

import { buildQaChapterRanges, spanInChapter } from '../renderer/src/lib/qaChapterRange.ts';

/**
 * 质检待核章节胶囊（2026-12-15 时刻点解耦回归）：
 * 3 章 + 内部 4 时刻点 → 章节范围仍只有 3 个，时刻点不切碎章节、不充数。
 */

const MARKS = [
  { id: 'c1', start: 0, end: 100, title: '章节一' },
  { id: 'p1', start: 20, end: null, title: '时刻点A' },
  { id: 'c2', start: 100, end: 200, title: '章节二' },
  { id: 'p2', start: 120, end: null, title: '时刻点B' },
  { id: 'p3', start: 150, end: null, title: '时刻点C' },
  { id: 'c3', start: 200, end: 300, title: '章节三' },
  { id: 'p4', start: 250, end: null, title: '时刻点D' },
];

test('3 章 + 内部 4 时刻点 → QA 胶囊仅 3 章且章节不被时刻点截断', () => {
  const ranges = buildQaChapterRanges(MARKS, 300);
  assert.deepEqual(
    ranges.map((r) => [r.id, r.start, r.end, r.title]),
    [
      ['c1', 0, 100, '章节一'],
      ['c2', 100, 200, '章节二'],
      ['c3', 200, 300, '章节三'],
    ],
  );
  assert.equal(ranges.some((r) => r.title.startsWith('时刻点')), false);
});

test('时刻点不落在任何章节时也不会凭空生成区间', () => {
  const ranges = buildQaChapterRanges(
    [
      { id: 'c1', start: 0, end: 10, title: '章节一' },
      { id: 'p1', start: 20, end: null, title: '片尾点' },
    ],
    60,
  );
  assert.deepEqual(ranges, [{ id: 'c1', title: '章节一', start: 0, end: 10 }]);
  assert.equal(spanInChapter(20, 20, ranges[0]), false);
});

test('只有时刻点 → 没有章节胶囊', () => {
  const ranges = buildQaChapterRanges(
    [
      { id: 'p1', start: 10, end: null, title: '点1' },
      { id: 'p2', start: 20, end: null, title: '点2' },
    ],
    60,
  );
  assert.deepEqual(ranges, []);
});

test('零宽 / 反向区间不充作章节，超出片长夹紧', () => {
  const ranges = buildQaChapterRanges(
    [
      { id: 'zero', start: 5, end: 5, title: '零宽' },
      { id: 'rev', start: 30, end: 20, title: '反向' },
      { id: 'long', start: 10, end: 999, title: '超长' },
    ],
    60,
  );
  assert.deepEqual(ranges, [{ id: 'long', title: '超长', start: 10, end: 60 }]);
});
