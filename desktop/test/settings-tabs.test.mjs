import assert from 'node:assert/strict';
import test from 'node:test';

import {
  DEFAULT_SETTINGS_TAB,
  SETTINGS_TABS,
  SETTINGS_TAB_GROUPS,
  SETTINGS_TAB_STORAGE_KEY,
  isSettingsTabId,
  readSettingsTab,
  saveSettingsTab,
  stepSettingsTab,
  tabSpecOf,
  tabsByGroup,
} from '../renderer/src/lib/settings/tabs.ts';

function fakeStorage(initial = {}) {
  const map = new Map(Object.entries(initial));
  return {
    map,
    getItem: (key) => (map.has(key) ? map.get(key) : null),
    setItem: (key, value) => map.set(key, String(value)),
  };
}

test('页签顺序与分组固定：4 组 × 8 项', () => {
  assert.deepEqual(
    SETTINGS_TAB_GROUPS.map((g) => g.id),
    ['core', 'speech', 'intelligence', 'system'],
  );
  assert.deepEqual(
    SETTINGS_TABS.map((tab) => tab.id),
    ['general', 'appearance', 'engines', 'voice', 'ai', 'agent', 'storage', 'env'],
  );
  assert.deepEqual(
    SETTINGS_TABS.map((tab) => tab.label),
    ['通用', '外观', '转写引擎', '朗读与音色', '软件内 AI', '本机与 Agent', '路径与存储', '环境与诊断'],
  );
  assert.equal(DEFAULT_SETTINGS_TAB, 'general');

  for (const tab of SETTINGS_TABS) {
    assert.ok(tab.icon && tab.label && tab.hint, `${tab.id} 缺少 icon/label/hint`);
    assert.ok(
      tab.iconTone.startsWith('--'),
      `${tab.id} 的 iconTone 必须是 CSS 变量令牌而非硬编码 hex（实际：${tab.iconTone}）`,
    );
  }

  const grouped = tabsByGroup();
  assert.equal(grouped.length, 4);
  assert.deepEqual(
    grouped.map((g) => g.items.length),
    [2, 2, 2, 2],
  );
  assert.equal(tabSpecOf('storage').label, '路径与存储');
});

test('读页签：兼容旧 4 个 id，没有记录/坏值退回 general', () => {
  assert.equal(readSettingsTab(fakeStorage()), 'general');
  for (const legacy of ['engines', 'appearance', 'ai', 'env']) {
    assert.equal(
      readSettingsTab(fakeStorage({ [SETTINGS_TAB_STORAGE_KEY]: legacy })),
      legacy,
    );
  }
  assert.equal(readSettingsTab(fakeStorage({ [SETTINGS_TAB_STORAGE_KEY]: 'diagnostics' })), 'general');
  assert.equal(readSettingsTab(fakeStorage({ [SETTINGS_TAB_STORAGE_KEY]: '' })), 'general');
  assert.equal(readSettingsTab(null), 'general');
  assert.equal(readSettingsTab(undefined), 'general');
});

test('写页签：只接受合法 id，写失败不影响流程', () => {
  const storage = fakeStorage();
  saveSettingsTab('storage', storage);
  assert.equal(storage.map.get(SETTINGS_TAB_STORAGE_KEY), 'storage');

  saveSettingsTab('nope', storage);
  assert.equal(storage.map.get(SETTINGS_TAB_STORAGE_KEY), 'storage', '非法 id 不能覆盖已有值');

  const throwing = {
    getItem: () => {
      throw new Error('denied');
    },
    setItem: () => {
      throw new Error('denied');
    },
  };
  assert.equal(readSettingsTab(throwing), 'general');
  assert.doesNotThrow(() => saveSettingsTab('ai', throwing));
});

test('↑/↓ 到头绕回另一端（8 步完整循环）', () => {
  assert.equal(stepSettingsTab('general', 1), 'appearance');
  assert.equal(stepSettingsTab('appearance', 1), 'engines');
  assert.equal(stepSettingsTab('env', 1), 'general');
  assert.equal(stepSettingsTab('general', -1), 'env');
  assert.equal(stepSettingsTab('voice', -2), 'appearance');
  assert.equal(stepSettingsTab('general', 8), 'general', '8 步整圈应回到原位');
});

test('isSettingsTabId 只认这八个 id（个人词库不再是页签）', () => {
  for (const id of ['general', 'appearance', 'engines', 'voice', 'ai', 'agent', 'storage', 'env']) {
    assert.equal(isSettingsTabId(id), true);
  }
  assert.equal(isSettingsTabId('lexicon'), false);
  assert.equal(isSettingsTabId('settings'), false);
  assert.equal(isSettingsTabId(null), false);
});
