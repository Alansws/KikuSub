import assert from 'node:assert/strict';
import test from 'node:test';
import {
  DEFAULT_RULES_TAB,
  RULES_TAB_KEY,
  STYLE_PROFILE_KEY,
  isRulesView,
  normalizeRulesTab,
  readStoredRulesTab,
} from '../renderer/src/lib/rulesTab.ts';

function memStorage(entries = {}) {
  const map = new Map(Object.entries(entries));
  return (key) => (map.has(key) ? map.get(key) : null);
}

test('合法存值原样读取', () => {
  assert.equal(readStoredRulesTab(memStorage({ [RULES_TAB_KEY]: 'glossary' })), 'glossary');
  assert.equal(readStoredRulesTab(memStorage({ [RULES_TAB_KEY]: 'style' })), 'style');
  assert.equal(readStoredRulesTab(memStorage({ [RULES_TAB_KEY]: 'prompts' })), 'prompts');
});

test('非法存值：有 styleProfile 回落 style，无则默认 glossary', () => {
  assert.equal(readStoredRulesTab(memStorage({ [RULES_TAB_KEY]: 'unknown' })), DEFAULT_RULES_TAB);
  assert.equal(
    readStoredRulesTab(memStorage({ [RULES_TAB_KEY]: 'bogus', [STYLE_PROFILE_KEY]: 'default' })),
    'style',
  );
  assert.equal(normalizeRulesTab('bad'), 'glossary');
});

test('无存值且存在 styleProfile（老用户升级）→ 自动落到译文风格', () => {
  assert.equal(readStoredRulesTab(memStorage({ [STYLE_PROFILE_KEY]: 'anime-jp' })), 'style');
  assert.equal(readStoredRulesTab(memStorage({ [STYLE_PROFILE_KEY]: '' })), 'style');
});

test('无存值且无 styleProfile（新用户）→ 默认落到本片专名', () => {
  assert.equal(readStoredRulesTab(memStorage({})), 'glossary');
});

test('storage 抛错不炸，安全回落默认值', () => {
  assert.equal(
    readStoredRulesTab(() => {
      throw new Error('SecurityError');
    }),
    DEFAULT_RULES_TAB,
  );
});

test('isRulesView 精确识别三个子路由', () => {
  assert.equal(isRulesView('glossary'), true);
  assert.equal(isRulesView('style'), true);
  assert.equal(isRulesView('prompts'), true);
  assert.equal(isRulesView('lexicon'), false);
  assert.equal(isRulesView('review'), false);
});
