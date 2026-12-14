import assert from 'node:assert/strict';
import test from 'node:test';

import {
  dueOrder,
  ensureSrs,
  gradeCard,
  isDue,
  previewIntervals,
  requeueAfter,
} from '../renderer/src/lib/lexiconSrs.ts';

const NOW = 1_700_000_000;

test('老卡 mastery 折算 stability', () => {
  assert.equal(ensureSrs({ id: 'a', mastery: 2 }).stability_days, 3);
  assert.equal(ensureSrs({ id: 'a', mastery: 3 }).stability_days, 7);
});

test('grade=1 清零并立刻到期', () => {
  const state = gradeCard({ id: 'a', mastery: 3, stability_days: 7 }, 1, NOW);
  assert.equal(state.mastery, 0);
  assert.equal(state.stability_days, 0);
  assert.equal(state.lapses, 1);
  assert.equal(state.next_review_at, NOW);
  assert.equal(previewIntervals({ id: 'a' }, NOW)[1], '本轮重测');
});

test('grade=2 不把 mastery=1 降为 0', () => {
  const state = gradeCard({ id: 'a', mastery: 1, stability_days: 1 }, 2, NOW);
  assert.equal(state.mastery, 1);
  assert.ok(state.stability_days >= 1);
});

test('grade=3/4 递增且 4 更快', () => {
  const three = gradeCard({ id: 'a', mastery: 0 }, 3, NOW);
  const four = gradeCard({ id: 'a', mastery: 0 }, 4, NOW);
  assert.equal(three.mastery, 1);
  assert.equal(four.mastery, 1);
  assert.ok(four.next_review_at > three.next_review_at);
  assert.ok(three.next_review_at > NOW);
});

test('与后端一致的关键数值（difficulty=0.3 默认）', () => {
  const three = gradeCard({ id: 'a', mastery: 0 }, 3, NOW);
  assert.equal(three.stability_days, 1);
  const four = gradeCard({ id: 'a', mastery: 0 }, 4, NOW);
  assert.equal(four.stability_days, 3.76);
  assert.equal(three.review_count, 1);
  assert.equal(three.last_review_at, NOW);
});

test('previewIntervals 文案与 grade=1 回流一致', () => {
  const preview = previewIntervals({ id: 'a', mastery: 0 }, NOW);
  assert.equal(preview[1], '本轮重测');
  assert.match(preview[2], /^\d+ 天$/);
  assert.match(preview[3], /^\d+ 天$/);
  assert.match(preview[4], /^\d+ 天$/);
});

test('未到期卡不进入 due 池', () => {
  const cards = [
    { id: 'due', next_review_at: NOW - 10 },
    { id: 'future', next_review_at: NOW + 100 },
    { id: 'new', next_review_at: 0 },
  ];
  assert.equal(isDue(cards[1], NOW), false);
  assert.deepEqual(dueOrder(cards, NOW).map((c) => c.id), ['due', 'new']);
});

test('requeueAfter 把错题插回 3–5 张后', () => {
  assert.deepEqual(requeueAfter(['a', 'b', 'c', 'd', 'e', 'f'], 0, 'a', 4), [
    'b', 'c', 'd', 'a', 'e', 'f',
  ]);
  assert.deepEqual(requeueAfter(['a'], 0, 'a', 4), ['a']);
});
