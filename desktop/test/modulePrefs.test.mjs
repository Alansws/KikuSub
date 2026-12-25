import assert from 'node:assert/strict';
import test from 'node:test';
import {
  DEFAULT_MODULE_PREFS,
  MODULE_PREFS_KEY,
  normalizeModulePrefs,
  readStoredModulePrefs,
  serializeModulePrefs,
} from '../renderer/src/lib/modulePrefs.ts';

test('默认开启个人词库学习模块', () => {
  assert.deepEqual(DEFAULT_MODULE_PREFS, { lexiconEnabled: true });
  assert.deepEqual(readStoredModulePrefs(() => null), { lexiconEnabled: true });
});

test('正确读取并反序列化关闭状态', () => {
  const raw = serializeModulePrefs({ lexiconEnabled: false });
  const parsed = readStoredModulePrefs((key) => (key === MODULE_PREFS_KEY ? raw : null));
  assert.deepEqual(parsed, { lexiconEnabled: false });
});

test('坏 JSON 或缺失字段安全回落默认值', () => {
  assert.deepEqual(readStoredModulePrefs(() => '{bad'), { lexiconEnabled: true });
  assert.deepEqual(normalizeModulePrefs({}), { lexiconEnabled: true });
  assert.deepEqual(normalizeModulePrefs({ lexiconEnabled: 'no' }), { lexiconEnabled: true });
  assert.deepEqual(
    readStoredModulePrefs(() => {
      throw new Error('SecurityError');
    }),
    { lexiconEnabled: true },
  );
});
