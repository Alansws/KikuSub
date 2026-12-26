import assert from 'node:assert/strict';
import test from 'node:test';

import {
  chaptersWithCues,
  scopeChipLabel,
  scopeForChapterSelection,
  scopeSummary,
  segmentCueCount,
  toggleChapterSelection,
  totalSegmentDuration,
} from '../renderer/src/lib/exportSegments.ts';
import { clipCaption, normalizeClip, clipSpan } from '../renderer/src/lib/clipRange.ts';

/** 三章 + 一条时刻点：覆盖「只有区间章节能选」的口径。 */
const MARKS = [
  { id: 'ch-1', start: 0, end: 7, title: '第一章', coverage: { cue_count: 3, translated_count: 3 } },
  { id: 'ch-2', start: 7, end: 14, title: '第二章', coverage: { cue_count: 3, translated_count: 0 } },
  { id: 'ch-3', start: 14, end: 20, title: '第三章', coverage: { cue_count: 2, translated_count: 0 } },
  { id: 'pt-1', start: 10, end: null, title: '关键时刻', coverage: { cue_count: 0 } },
  { id: 'ch-empty', start: 20, end: 24, title: '没做字幕', coverage: { cue_count: 0 } },
];

const CUES = [
  { start: 0.5, end: 2, text: 'a' },
  { start: 3, end: 4, text: 'b' },
  { start: 5, end: 6, text: 'c' },
  { start: 7.5, end: 9, text: 'd' },
  { start: 10.5, end: 12, text: 'e' },
  { start: 12.5, end: 13.5, text: 'f' },
  { start: 14.5, end: 16, text: 'g' },
  { start: 17, end: 18.5, text: 'h' },
];

test('toggleChapterSelection 是纯切换：连续点同一章会取消', () => {
  assert.deepEqual(toggleChapterSelection([], 'ch-2'), ['ch-2']);
  assert.deepEqual(toggleChapterSelection(['ch-2'], 'ch-2'), []);
  assert.deepEqual(toggleChapterSelection(['ch-2'], 'ch-3'), ['ch-2', 'ch-3']);
});

test('chaptersWithCues 只留「有 end 且有条数」的章节', () => {
  const ids = chaptersWithCues(MARKS).map((mark) => mark.id);
  assert.deepEqual(ids, ['ch-1', 'ch-2', 'ch-3']);
});

test('scopeForChapterSelection 跨章跳选保留两段，不并成一整块', () => {
  const scope = scopeForChapterSelection(MARKS, ['ch-1', 'ch-3']);
  assert.equal(scope.start, 0);
  assert.equal(scope.end, 20);
  assert.equal(scope.segments.length, 2);
  assert.deepEqual(
    scope.segments.map((seg) => [seg.start, seg.end, seg.chapterId]),
    [
      [0, 7, 'ch-1'],
      [14, 20, 'ch-3'],
    ],
  );
  // 顶层 label 是「第一章 + 第三章」，中间那章不该被算进来。
  assert.ok(!scope.label.includes('第二章'));
});

test('scopeForChapterSelection 空选择 = 全片', () => {
  const scope = scopeForChapterSelection(MARKS, []);
  assert.deepEqual(scope, { start: 0, end: 0, label: '' });
});

test('normalizeClip 必须保留 segments（丢了它多选就失效）', () => {
  const scope = scopeForChapterSelection(MARKS, ['ch-2', 'ch-3']);
  const normalized = normalizeClip(scope, 20);
  assert.equal(normalized.segments.length, 2);
  assert.equal(normalized.segments[1].chapterId, 'ch-3');
  // 片长比章节终点短时要夹紧，但段数不变。
  const clamped = normalizeClip(scope, 16);
  assert.equal(clamped.segments.length, 2);
  assert.equal(clamped.segments[1].end, 16);
});

test('segmentCueCount 按章节 coverage 累加', () => {
  const scope = scopeForChapterSelection(MARKS, ['ch-1', 'ch-3']);
  assert.equal(segmentCueCount(MARKS, scope.segments), 5);
});

test('totalSegmentDuration 是多段之和，不是首尾差', () => {
  const scope = scopeForChapterSelection(MARKS, ['ch-1', 'ch-3']);
  assert.equal(totalSegmentDuration(scope.segments), 13);
  assert.equal(scope.end - scope.start, 20);
});

test('scopeChipLabel 只讲「导哪些章节」：合并/分章与条数都不在胶囊里', () => {
  const clock = (s) => {
    const total = Math.floor(s);
    const h = Math.floor(total / 3600);
    const m = Math.floor((total % 3600) / 60);
    const sec = total % 60;
    return h > 0
      ? `${h}:${String(m).padStart(2, '0')}:${String(sec).padStart(2, '0')}`
      : `${m}:${String(sec).padStart(2, '0')}`;
  };
  assert.equal(scopeChipLabel({ start: 0, end: 0, label: '' }), '全片');
  assert.equal(scopeChipLabel(scopeForChapterSelection(MARKS, ['ch-2'])), '第二章');
  assert.equal(
    scopeChipLabel(scopeForChapterSelection(MARKS, ['ch-2', 'ch-3'])),
    '第二章 + 第三章',
  );
  assert.equal(
    scopeChipLabel(scopeForChapterSelection(MARKS, ['ch-1', 'ch-2', 'ch-3'])),
    '第一章 等 3 章',
  );
  assert.equal(
    scopeChipLabel({ start: 2222, end: 7550, label: '' }, { formatClock: clock }),
    '自定义 37:02 → 2:05:50',
  );
});

test('scopeSummary 给弹层与 tooltip：段数 · 时长 · 条数', () => {
  assert.equal(
    scopeSummary(scopeForChapterSelection(MARKS, ['ch-2', 'ch-3']), { marks: MARKS }),
    '2 章 · 13s · 5 条',
  );
  // 有段落时不许拿整片条数冒充本段条数。
  assert.equal(
    scopeSummary(scopeForChapterSelection(MARKS, ['ch-2']), { marks: MARKS, cueCount: 982 }),
    '第二章 · 7s · 3 条',
  );
  assert.equal(
    scopeSummary({ start: 0, end: 0, label: '' }, { cueCount: 982, duration: 3600 }),
    '整部影片 · 1:00:00 · 982 条',
  );
});

test('clipSpan 与后端同口径：多段命中不重复计同一句', () => {
  const scope = scopeForChapterSelection(MARKS, ['ch-1', 'ch-3']);
  const span = clipSpan(CUES, scope);
  assert.equal(span.count, 5);
  assert.equal(span.from, 1);
  assert.equal(span.to, 8);
});

test('clipCaption 多段时给出「已选 N 段」而不是单段区间', () => {
  const scope = scopeForChapterSelection(MARKS, ['ch-1', 'ch-3']);
  assert.ok(clipCaption(scope).includes('2 段'));
});
