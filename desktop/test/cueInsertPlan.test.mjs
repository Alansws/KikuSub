/**
 * 「添加字幕」落点的纯计算单测（2026-12-09）。
 *
 * 守两件事：
 * 1. **有选区就按选区铺条**——这是用户报障的原始诉求：框选一段时间后右键
 *    「添加字幕」，字幕条应当正好是那段选区，而不是固定的 0.8 秒；
 * 2. 没有选区时才回到老的「光标处居中插 0.8 秒」，且贴片尾要能前移、不能截成
 *    一条抓不住的小条。
 */
import assert from 'node:assert/strict';
import test from 'node:test';

import {
  INSERT_LENGTH,
  addCueHint,
  cueRangeForAdd,
  insertIndexFor,
  insertToastText,
  overlapWithCues,
  planCueAt,
  planCueInRange,
} from '../renderer/src/lib/cueInsertPlan.ts';

const cue = (start, end) => ({ start, end });
const CUES = [cue(0.5, 3.0), cue(3.5, 6.0), cue(6.5, 9.0)];

test('按选区落条：起止就是选区两端，不居中、不固定 0.8 秒', () => {
  const plan = planCueInRange({ start: 2.2, end: 4.9, mediaDuration: 15, cues: CUES });
  assert.equal(plan.ok, true);
  assert.equal(plan.start, 2.2);
  assert.equal(plan.end, 4.9);
  assert.equal(plan.duration, 2.7);
});

test('按选区落条：插入位次按起点排序（第一条起点晚于它的行之前）', () => {
  const plan = planCueInRange({ start: 3.4, end: 3.45, mediaDuration: 15, cues: CUES });
  assert.equal(plan.ok, true);
  // 3.4 落在 3.0–3.5 的空隙里，应插在 3.5 那一条之前
  assert.equal(plan.index, 1);
});

test('按选区落条：夹到片长，片尾外的时间不越界', () => {
  const plan = planCueInRange({ start: 8.0, end: 30, mediaDuration: 9.0, cues: CUES });
  assert.equal(plan.ok, true);
  assert.equal(plan.end, 9.0);
});

test('按选区落条：倒序 / 零长 / 不到最短时长都拒绝，并给出可读原因', () => {
  for (const [start, end] of [
    [5, 5],
    [6, 4],
    [1, 1.01],
  ]) {
    const plan = planCueInRange({ start, end, mediaDuration: 15, cues: CUES });
    assert.equal(plan.ok, false, `${start}→${end} 不该通过`);
    assert.ok(typeof plan.reason === 'string' && plan.reason.length > 0);
  }
});

test('光标落条：默认 0.8 秒且以光标为中心', () => {
  const plan = planCueAt({ center: 4.0, mediaDuration: 30, cues: [] });
  assert.equal(plan.ok, true);
  assert.equal(plan.duration, INSERT_LENGTH);
  assert.equal(plan.start, 3.6);
  assert.equal(plan.end, 4.4);
});

test('光标落条：贴片尾时整条前移，不被截短', () => {
  const plan = planCueAt({ center: 9.9, mediaDuration: 10, cues: [] });
  assert.equal(plan.ok, true);
  assert.equal(plan.end, 10);
  assert.equal(plan.duration, INSERT_LENGTH);
});

test('光标落条：片尾短到放不下时拒绝，而不是插一条 0.01 秒的碎条', () => {
  const plan = planCueAt({ center: 0, mediaDuration: 0.02, cues: [] });
  assert.equal(plan.ok, false);
});

test('插入位次：起止都相同时排在已有条目之后，保持按起点有序', () => {
  const cues = [cue(0, 1), cue(1, 2), cue(2, 3)];
  assert.equal(insertIndexFor(cues, 1.5), 2);
  assert.equal(insertIndexFor(cues, 5), cues.length);
  assert.equal(insertIndexFor(cues, -1), 0);
});

test('右键是否按选区落条：落点在选区内才用选区', () => {
  const selection = { start: 2, end: 5 };
  assert.deepEqual(cueRangeForAdd(selection, CUES, 3.2), { start: 2, end: 5 });
  // 落点在选区外 = 想在那里新起一条，不能用选区
  assert.equal(cueRangeForAdd(selection, CUES, 9.5), null);
  // 没有选区
  assert.equal(cueRangeForAdd(null, CUES, 3.2), null);
  // 零长选区
  assert.equal(cueRangeForAdd({ start: 3, end: 3 }, CUES, 3), null);
});

test('右键是否按选区落条：选区恰好是某条已存在字幕时不重复铺一条', () => {
  // 单击字幕块本身会留下同区间选区，这时按选区插会立刻叠出一条完全重叠的空条
  assert.equal(cueRangeForAdd({ start: 0.5, end: 3.0 }, CUES, 1.2), null);
  // 容差内也算同一块
  assert.equal(cueRangeForAdd({ start: 0.5002, end: 2.9998 }, CUES, 1.2), null);
});

test('重叠统计只用于提示，不回改任何时间', () => {
  const overlap = overlapWithCues({ start: 2, end: 4 }, CUES);
  assert.equal(overlap.count, 2);
  assert.equal(overlap.seconds, 1);
});

test('toast 与菜单文案分两种落点，别让用户猜条从哪来', () => {
  assert.match(insertToastText({ start: 1, end: 2.5 }, true), /按选区插入 1\.50 秒/);
  assert.match(insertToastText({ start: 1, end: 1.8 }, false), /0\.8 秒/);
  assert.match(addCueHint({ start: 1, end: 3 }), /按选区铺 2\.00 秒/);
  assert.match(addCueHint(null), /光标处居中/);
});
