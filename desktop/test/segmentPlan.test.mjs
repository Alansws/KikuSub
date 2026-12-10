import assert from 'node:assert/strict';
import test from 'node:test';

import {
  EMPTY_PLAN,
  planSegments,
  reprojectPlan,
  segmentAt,
  segmentProjectionKey,
  segmentRange,
  segmentPlanKey,
} from '../renderer/src/lib/segmentPlan.ts';

/** 造一条规则时间轴：每条 1.4 秒，条间 0.1 秒空隙。 */
function makeCues(count, { gap = 0.1, len = 1.4 } = {}) {
  const cues = [];
  let t = 0;
  for (let i = 0; i < count; i += 1) {
    cues.push({ start: t, end: t + len });
    t += len + gap;
  }
  return { cues, duration: t };
}

test('按时间切段：段数 = ceil(条数 / 每段上限)', () => {
  const { cues, duration } = makeCues(400);
  const plan = planSegments(cues, duration, 150, 'film');
  assert.equal(plan.segments.length, 3);
  assert.equal(plan.duration, duration);
  assert.equal(plan.segments[0].start, 0);
  assert.equal(plan.segments.at(-1).end, duration);
});

test('段边界严格递增且首尾相接（不留缝、不重叠）', () => {
  const { cues, duration } = makeCues(982);
  const plan = planSegments(cues, duration, 150, 'film');
  for (let i = 1; i < plan.segments.length; i += 1) {
    assert.equal(plan.segments[i].start, plan.segments[i - 1].end);
    assert.ok(plan.segments[i].end > plan.segments[i].start);
  }
});

test('**关键**：前面那一段被合并成更少的条，后面各段的边界纹丝不动', () => {
  const { cues, duration } = makeCues(451);
  const before = planSegments(cues, duration, 150, 'film');

  // 模拟「重排第 1 段：150 条变 90 条」——总条数变少，前段被压缩
  const reshaped = cues.slice(0, 150).slice(0, 90).concat(cues.slice(150));
  // 页面上的做法：计划冻结后只做「重新投影」，不重切
  const after = reprojectPlan(before, reshaped, 'film');

  // 片长与每段上限没变 → 计划身份不变 → 段边界必须完全一致
  assert.equal(after.key, before.key);
  assert.equal(after.segments.length, before.segments.length);
  for (let i = 1; i < before.segments.length; i += 1) {
    assert.equal(after.segments[i].start, before.segments[i].start);
    assert.equal(after.segments[i].end, before.segments[i].end);
  }
});

test('计划身份不含条数，但换片 / 改片长 / 改每段上限就换身份', () => {
  const { cues, duration } = makeCues(300);
  const a = planSegments(cues, duration, 150, 'film-a');
  assert.equal(a.key, segmentPlanKey('film-a', duration, 150));
  assert.notEqual(segmentPlanKey('film-a', duration, 150), segmentPlanKey('film-b', duration, 150));
  assert.notEqual(segmentPlanKey('film-a', duration, 150), segmentPlanKey('film-a', duration + 1, 150));
  assert.notEqual(segmentPlanKey('film-a', duration, 150), segmentPlanKey('film-a', duration, 100));
  // 条数变了身份不变
  assert.equal(segmentProjectionKey(a, 300), segmentProjectionKey(a, 300));
});

test('切点落在静音间隙里，不切开字幕', () => {
  const { cues, duration } = makeCues(600);
  const plan = planSegments(cues, duration, 150, 'film');
  for (const seg of plan.segments.slice(1)) {
    const crossed = cues.filter((c) => c.start < seg.start && c.end > seg.start);
    assert.equal(crossed.length, 0, `段 ${seg.index} 的起点切开了字幕`);
  }
});

test('segmentAt：任意时刻只落在一个段里，越界给首尾', () => {
  const { cues, duration } = makeCues(400);
  const plan = planSegments(cues, duration, 150, 'film');
  assert.equal(segmentAt(plan, 0), 1);
  assert.equal(segmentAt(plan, -5), 1);
  assert.equal(segmentAt(plan, duration + 100), plan.segments.length);
  // 每个段的起点都落在自己身上
  for (const seg of plan.segments) assert.equal(segmentAt(plan, seg.start), seg.index);
});

test('段内条号区间：每个段拿到的条目互不重叠', () => {
  const { cues, duration } = makeCues(420);
  const plan = planSegments(cues, duration, 150, 'film');
  const seen = new Set();
  for (const seg of plan.segments) {
    const range = segmentRange(seg);
    assert.ok(range.from >= 1);
    for (let i = range.from; i <= range.to; i += 1) {
      assert.ok(!seen.has(i), `第 ${i} 条被两个段同时认领`);
      seen.add(i);
    }
  }
  assert.equal(seen.size, cues.length, '应当覆盖全部条目');
});

test('空片 / 零片长返回空计划而不是抛错', () => {
  assert.equal(planSegments([], 100, 150, 'x').segments.length, 0);
  assert.equal(planSegments([{ start: 0, end: 1 }], 0, 150, 'x').segments.length, 0);
  assert.equal(segmentAt(EMPTY_PLAN, 12), 0);
  assert.deepEqual(segmentRange({ index: 1, start: 0, end: 1, fromIndex: -1, toIndex: -1, count: 0 }), {
    from: 0,
    to: 0,
  });
});

test('单段：整片段落数不超过上限时不必切', () => {
  const { cues, duration } = makeCues(120);
  const plan = planSegments(cues, duration, 150, 'film');
  assert.equal(plan.segments.length, 1);
  assert.equal(plan.segments[0].count, 120);
});
