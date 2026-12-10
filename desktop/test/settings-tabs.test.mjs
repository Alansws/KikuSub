import assert from 'node:assert/strict';
import test from 'node:test';

import {
  DEFAULT_SETTINGS_TAB,
  SETTINGS_TABS,
  SETTINGS_TAB_STORAGE_KEY,
  isSettingsTabId,
  readSettingsTab,
  saveSettingsTab,
  stepSettingsTab,
} from '../renderer/src/lib/settings/tabs.ts';

function fakeStorage(initial = {}) {
  const map = new Map(Object.entries(initial));
  return {
    map,
    getItem: (key) => (map.has(key) ? map.get(key) : null),
    setItem: (key, value) => map.set(key, String(value)),
  };
}

test('页签顺序固定：引擎 → 外观 → AI → 环境 → 个人词库', () => {
  // 第 5 项是 2026-12-09 加的。前两项的**可见标签**同时缩成 2 字（「引擎」「外观」），
  // 否则 720px 默认宽度下 5 个页签只剩 1.6px 余量（执行方案 §2.4 的实测表）；
  // 完整说法仍在 `hint` 里，读屏与 InfoTooltip 不受影响。
  assert.deepEqual(
    SETTINGS_TABS.map((tab) => tab.id),
    ['engines', 'appearance', 'ai', 'env', 'lexicon'],
  );
  assert.deepEqual(
    SETTINGS_TABS.map((tab) => tab.label),
    ['引擎', '外观', 'Agent 与 AI', '环境与诊断', '个人词库'],
  );
  // 新页签用 `book` 图标：全站零 emoji，图标一律走 Icon.svelte 的 STROKE 表
  assert.equal(SETTINGS_TABS[4].icon, 'book');
  assert.equal(DEFAULT_SETTINGS_TAB, 'engines');
  // 每个页签都要有图标与提示语，否则 UI 会退化成纯文字
  for (const tab of SETTINGS_TABS) {
    assert.ok(tab.icon && tab.label && tab.hint, `${tab.id} 缺少 icon/label/hint`);
  }
});

test('读页签：没有记录 / 坏值 / 没有 storage 都退回第一页', () => {
  assert.equal(readSettingsTab(fakeStorage()), 'engines');
  assert.equal(readSettingsTab(fakeStorage({ [SETTINGS_TAB_STORAGE_KEY]: 'ai' })), 'ai');
  assert.equal(readSettingsTab(fakeStorage({ [SETTINGS_TAB_STORAGE_KEY]: 'diagnostics' })), 'engines');
  assert.equal(readSettingsTab(fakeStorage({ [SETTINGS_TAB_STORAGE_KEY]: '' })), 'engines');
  assert.equal(readSettingsTab(null), 'engines');
  assert.equal(readSettingsTab(undefined), 'engines');
});

test('写页签：只接受合法 id，写失败不影响流程', () => {
  const storage = fakeStorage();
  saveSettingsTab('env', storage);
  assert.equal(storage.map.get(SETTINGS_TAB_STORAGE_KEY), 'env');

  saveSettingsTab('nope', storage);
  assert.equal(storage.map.get(SETTINGS_TAB_STORAGE_KEY), 'env', '非法 id 不能覆盖已有值');

  const throwing = {
    getItem: () => {
      throw new Error('denied');
    },
    setItem: () => {
      throw new Error('denied');
    },
  };
  assert.equal(readSettingsTab(throwing), 'engines');
  assert.doesNotThrow(() => saveSettingsTab('ai', throwing));
});

test('←/→ 到头绕回另一端', () => {
  assert.equal(stepSettingsTab('engines', 1), 'appearance');
  assert.equal(stepSettingsTab('appearance', 1), 'ai');
  assert.equal(stepSettingsTab('lexicon', 1), 'engines');
  assert.equal(stepSettingsTab('engines', -1), 'lexicon');
  assert.equal(stepSettingsTab('ai', -2), 'engines');
  assert.equal(stepSettingsTab('engines', 5), 'engines', '整圈应回到原位');
});

test('isSettingsTabId 只认这五个 id', () => {
  assert.equal(isSettingsTabId('engines'), true);
  assert.equal(isSettingsTabId('lexicon'), true);
  assert.equal(isSettingsTabId('settings'), false);
  assert.equal(isSettingsTabId(null), false);
});
