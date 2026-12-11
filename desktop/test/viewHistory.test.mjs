/**
 * 视图 MRU 状态机（Wave 3 · W3-1）。
 *
 * 这些用例锁的全是「看起来显然、错了很难查」的边界：同页自指把「上一页」覆盖掉、
 * 冷启动自动跳转污染历史、三页之间乱跳后 ⌥Q 弹回错误的页。
 */

import assert from 'node:assert/strict';
import test from 'node:test';

import {
  MRU_LIMIT,
  canToggleLast,
  currentViewOf,
  previousViewOf,
  recordVisit,
  resetHistory,
  toggleLastView,
} from '../renderer/src/lib/viewHistory.ts';

/** 连续访问若干页，返回最终栈（默认每次都记历史）。 */
function visit(...views) {
  return views.reduce((stack, view) => recordVisit(stack, view), []);
}

test('resetHistory：给当前页就只放它一个；空串给空栈', () => {
  assert.deepEqual(resetHistory('review'), ['review']);
  assert.deepEqual(resetHistory(''), []);
});

test('两页往返：A → B 后 ⌥Q 回 A，再 ⌥Q 回 B，栈始终只有两页', () => {
  const stack = visit('import', 'review');
  assert.deepEqual(stack, ['review', 'import']);
  assert.equal(previousViewOf(stack), 'import');
  assert.equal(canToggleLast(stack), true);

  const back = toggleLastView(stack);
  assert.deepEqual(back, ['import', 'review']);
  assert.equal(currentViewOf(back), 'import');

  const forward = toggleLastView(back);
  assert.deepEqual(forward, ['review', 'import']);
  assert.equal(currentViewOf(forward), 'review');
});

test('三页 MRU：A → B → C 后 ⌥Q 回 B，再 ⌥Q 回 C，不会退到 A', () => {
  const stack = visit('import', 'review', 'style');
  assert.deepEqual(stack, ['style', 'review', 'import']);

  const toReview = toggleLastView(stack);
  assert.deepEqual(toReview, ['review', 'style', 'import']);

  const backToStyle = toggleLastView(toReview);
  assert.deepEqual(backToStyle, ['style', 'review', 'import']);
});

test('同页自指不覆写上一页（坑 5）', () => {
  const stack = visit('style', 'review');
  // 已在核对台，再按 ⌘3 / 点侧栏「核对台」
  const same = recordVisit(stack, 'review');
  assert.deepEqual(same, ['review', 'style'], '上一页必须还是 style');
  assert.equal(previousViewOf(same), 'style');
});

test('重访已在栈里的页：去重并提到栈顶', () => {
  const stack = visit('import', 'review', 'style');
  const again = recordVisit(stack, 'import');
  assert.deepEqual(again, ['import', 'style', 'review']);
  // ⌥Q 从 import 回去是 style（最近一个），不是 review
  assert.equal(previousViewOf(again), 'style');
});

test('冷启动 recordHistory:false 不制造假历史（坑 4）', () => {
  // 用户从未离开过导入页，程序自动跳到核对台
  const cold = recordVisit(['import'], 'review', { recordHistory: false });
  assert.deepEqual(cold, ['review'], '导入页不能被塞进历史');
  assert.equal(canToggleLast(cold), false, '此时 ⌥Q 应该安静无操作');

  // 已有历史时：只换栈顶，其余步保留
  const kept = recordVisit(['style', 'review'], 'import', { recordHistory: false });
  assert.deepEqual(kept, ['import', 'review']);
});

test('空栈 / 空目标安全：不抛错、不产生垃圾条目', () => {
  assert.deepEqual(recordVisit([], 'review'), ['review']);
  assert.deepEqual(recordVisit(['review'], ''), ['review']);
  assert.deepEqual(resetHistory(''), []);
  assert.equal(canToggleLast([]), false);
  assert.equal(toggleLastView([]), null);
  assert.equal(toggleLastView(['review']), null, '只有一页时没有可返回的上一页');
  assert.equal(previousViewOf([]), '');
  assert.equal(currentViewOf([]), '');
});

test('栈上限：只保留最近 MRU_LIMIT 步', () => {
  const many = visit('import', 'transcribe', 'review', 'dual', 'polish', 'reshape',
    'translate', 'export', 'lexicon', 'style', 'prompts', 'report', 'settings', 'import');
  assert.equal(many.length, MRU_LIMIT);
  assert.equal(many[0], 'import');
  // 最早的 transcribe 已被挤出
  assert.equal(many.includes('transcribe'), false);
});

test('toggleLastView 不改原数组（纯函数）', () => {
  const stack = ['style', 'review'];
  const next = toggleLastView(stack);
  assert.deepEqual(stack, ['style', 'review']);
  assert.deepEqual(next, ['review', 'style']);
});
