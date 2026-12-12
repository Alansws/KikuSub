/**
 * 「AI 润色」子页签记忆的纯逻辑（现场：切走再点侧栏就被扔回「只改文字」）。
 *
 * 锁死三件事：
 *   1. 任何脏值（旧版本、手改 localStorage、null）都收敛成两个合法值；
 *   2. storage 读不出来时不许抛，落回默认页；
 *   3. 侧栏高亮与快捷键路由共用同一个「是不是 AI 页」判据。
 */

import assert from 'node:assert/strict';
import test from 'node:test';

import {
  AI_TAB_KEY,
  DEFAULT_AI_TAB,
  isAiView,
  normalizeAiTab,
  readStoredAiTab,
} from '../renderer/src/lib/aiTab.ts';

test('normalizeAiTab：只认 reshape，其余一律落回默认页', () => {
  assert.equal(normalizeAiTab('reshape'), 'reshape');
  assert.equal(normalizeAiTab('polish'), 'polish');
  assert.equal(normalizeAiTab(''), DEFAULT_AI_TAB);
  assert.equal(normalizeAiTab(null), DEFAULT_AI_TAB);
  assert.equal(normalizeAiTab(undefined), DEFAULT_AI_TAB);
  assert.equal(normalizeAiTab('reshape '), DEFAULT_AI_TAB, '带空格也不算命中');
  assert.equal(normalizeAiTab('RESHAPE'), DEFAULT_AI_TAB);
});

test('默认子页签是「只改文字」（它是这一页的主线）', () => {
  assert.equal(DEFAULT_AI_TAB, 'polish');
});

test('readStoredAiTab：读到什么就是什么，键名固定', () => {
  const seen = [];
  const value = readStoredAiTab((key) => {
    seen.push(key);
    return 'reshape';
  });
  assert.equal(value, 'reshape');
  assert.deepEqual(seen, [AI_TAB_KEY]);
});

test('readStoredAiTab：空值与脏值都落回默认页', () => {
  assert.equal(readStoredAiTab(() => null), 'polish');
  assert.equal(readStoredAiTab(() => 'nonsense'), 'polish');
});

test('readStoredAiTab：storage 抛错（隐私模式 / 配额）不许把页面带崩', () => {
  assert.equal(
    readStoredAiTab(() => {
      throw new Error('SecurityError');
    }),
    'polish',
  );
});

test('isAiView：两个子页签都属于「AI 润色」入口', () => {
  assert.equal(isAiView('polish'), true);
  assert.equal(isAiView('reshape'), true);
  assert.equal(isAiView('review'), false);
  assert.equal(isAiView('translate'), false);
});
