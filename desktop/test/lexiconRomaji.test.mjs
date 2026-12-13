/**
 * 收录面板罗马音状态机 + 重词预警（`lib/lexiconRomaji.ts`）单测。
 *
 * 锁的全是用户 2026-12-13 报障的三个具体退化：
 *   - 首次自动生成之后，改词条再也不刷新；
 *   - 手动清空罗马音框救不回来；
 *   - IME 中途的中间态把「自动」抢成「手写」。
 */

import assert from 'node:assert/strict';
import test from 'node:test';

import {
  KANA_LOCAL_DEBOUNCE,
  ROMAJI_DEBOUNCE_MS,
  acceptAutoRomaji,
  applyManualRomaji,
  createRomajiState,
  duplicateMessage,
  findDuplicate,
  foldTerm,
  planRomajiForTerm,
  shouldApplyRomaji,
  shouldComputeOnOpen,
} from '../renderer/src/lib/lexiconRomaji.ts';

test('首次生成后再改词条：仍然重算（旧实现就是死在这一步）', () => {
  const state = createRomajiState();
  // 第一次：词条「気持ちよく」→ 系统写入 kimochi yoku
  let plan = planRomajiForTerm(state, '気持ちよく', '', false);
  assert.equal(plan.compute, true);
  assert.equal(plan.debounce, ROMAJI_DEBOUNCE_MS);
  acceptAutoRomaji(state, 'kimochi yoku');
  // 改成「気持ちいい」：自动值归系统管，必须重算
  plan = planRomajiForTerm(state, '気持ちいい', 'kimochi yoku', false);
  assert.equal(plan.compute, true);
});

test('删除词条后重打：新词立刻重算，不留上一个词的读音', () => {
  const state = createRomajiState();
  acceptAutoRomaji(state, 'kimochi yoku');
  // 清空词条
  planRomajiForTerm(state, '', 'kimochi yoku', false);
  // 重打一个新词：输入框里还是旧自动值，但归系统管 → 重算
  const plan = planRomajiForTerm(state, 'ギンギン', 'kimochi yoku', true);
  assert.equal(plan.compute, true);
  assert.equal(plan.debounce, KANA_LOCAL_DEBOUNCE);
});

test('手动改过罗马音：之后的词条变化不再覆盖', () => {
  const state = createRomajiState();
  acceptAutoRomaji(state, 'shintai');
  applyManualRomaji(state, 'karada（不读shintai）');
  assert.equal(state.manual, true);
  const plan = planRomajiForTerm(state, '身体検査', 'karada（不读shintai）', false);
  assert.equal(plan.compute, false);
});

test('手动清空罗马音框 = 交还系统，下一次立刻重算', () => {
  const state = createRomajiState();
  acceptAutoRomaji(state, 'shintai');
  applyManualRomaji(state, 'karada');
  applyManualRomaji(state, '');
  assert.equal(state.manual, false);
  const plan = planRomajiForTerm(state, '身体', '', false);
  assert.equal(plan.compute, true);
});

test('手工敲回自动值不算「接管」：仍归系统', () => {
  const state = createRomajiState();
  acceptAutoRomaji(state, 'gingin');
  applyManualRomaji(state, 'gingin');
  assert.equal(state.manual, false);
});

test('过期回包不覆盖新词读音（序号 + 词条双重判据）', () => {
  const state = createRomajiState();
  const first = planRomajiForTerm(state, '身体', '', false);
  const second = planRomajiForTerm(state, '私', '', false);
  assert.notEqual(first.seq, second.seq);
  assert.equal(shouldApplyRomaji(state, first.seq, '身体', '私', ''), false);
  assert.equal(shouldApplyRomaji(state, second.seq, '私', '私', ''), true);
});

test('纯假名 0 延迟，带汉字 150ms 防抖', () => {
  const state = createRomajiState();
  assert.equal(planRomajiForTerm(state, 'ギンギン', '', true).debounce, 0);
  assert.equal(planRomajiForTerm(state, '身体', '', false).debounce, 150);
});

test('打开面板时预填词条且罗马音为空 → 立刻算一次', () => {
  assert.equal(shouldComputeOnOpen('耳元で', ''), true);
  assert.equal(shouldComputeOnOpen('耳元で', 'mimimoto de'), false);
  assert.equal(shouldComputeOnOpen('', ''), false);
});

/* ------------------------------------------------------------------ 重词预警 */

test('foldTerm：片假名折平假名、大小写与全半角归一', () => {
  assert.equal(foldTerm('ギンギン'), 'ぎんぎん');
  assert.equal(foldTerm('  ＤＭＯＷ  '), 'dmow');
});

test('精确重词：折叠后相同即命中，并带上已遇见次数', () => {
  const cards = [
    { id: 'lex_1', term: 'ゆっくり', encounters: 2 },
    { id: 'lex_2', term: 'ギンギン', encounters: 1 },
  ];
  const hint = findDuplicate(cards, 'ゆっくり');
  assert.equal(hint?.kind, 'exact');
  assert.equal(hint?.encounters, 2);
  assert.ok(hint);
  assert.match(duplicateMessage(hint, 'ゆっくり'), /第 3 次遇见/);
});

test('近形词（前缀且长度差 ≤2）只提醒，不判重复', () => {
  const cards = [{ id: 'lex_1', term: 'くっぽり', encounters: 1 }];
  const hint = findDuplicate(cards, 'くっぽりと');
  assert.equal(hint?.kind, 'near');
  // 建议合并到更短那条
  assert.equal(hint?.preferId, 'lex_1');
});

test('长度差超过 2 的前缀不算近形（我慢 vs 我慢できなくなっちゃった）', () => {
  const cards = [{ id: 'lex_1', term: '我慢', encounters: 1 }];
  assert.equal(findDuplicate(cards, '我慢できなくなっちゃった'), null);
});

test('编辑自己时不把自己报成重复', () => {
  const cards = [{ id: 'lex_1', term: 'ギンギン', encounters: 3 }];
  assert.equal(findDuplicate(cards, 'ギンギン', 'lex_1'), null);
});
