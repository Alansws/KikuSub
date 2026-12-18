import assert from 'node:assert/strict';
import test from 'node:test';

import { SETTINGS_TABS } from '../renderer/src/lib/settings/tabs.ts';
import {
  SETTINGS_SEARCH_INDEX,
  filterSettingsSearch,
} from '../renderer/src/lib/settings/searchIndex.ts';

test('索引覆盖全部 8 个页签（每页签至少 2 条），且 anchorId 全局唯一', () => {
  const seenAnchors = new Set();
  const countByTab = new Map(SETTINGS_TABS.map((t) => [t.id, 0]));

  for (const item of SETTINGS_SEARCH_INDEX) {
    assert.ok(item.anchorId, 'anchorId 不能为空');
    assert.equal(seenAnchors.has(item.anchorId), false, `重复 anchorId: ${item.anchorId}`);
    seenAnchors.add(item.anchorId);

    assert.ok(countByTab.has(item.tab), `未知 tab: ${item.tab}`);
    countByTab.set(item.tab, (countByTab.get(item.tab) ?? 0) + 1);
  }

  for (const [tabId, count] of countByTab) {
    assert.ok(count >= 2, `页签 ${tabId} 至少需要 2 条索引，实际 ${count}`);
  }
});

test('索引不含过时文案 FireRedPunc / Demucs', () => {
  for (const item of SETTINGS_SEARCH_INDEX) {
    const text = `${item.title} ${item.desc} ${item.keywords}`.toLowerCase();
    assert.equal(text.includes('fireredpunc'), false, `包含过时词 FireRedPunc: ${item.anchorId}`);
    assert.equal(text.includes('demucs'), false, `包含过时词 Demucs: ${item.anchorId}`);
  }
});

test('filterSettingsSearch 支持中英文与多词 AND 检索', () => {
  assert.deepEqual(filterSettingsSearch(''), []);
  assert.deepEqual(filterSettingsSearch('   '), []);

  const quitHits = filterSettingsSearch('退出');
  assert.ok(quitHits.some((h) => h.anchorId === 'general-quit'));

  const multiHits = filterSettingsSearch('lm studio 本地');
  assert.ok(multiHits.length >= 1);
  assert.equal(multiHits[0].tab, 'agent');

  const vadHits = filterSettingsSearch('WhisperSeg');
  assert.ok(vadHits.some((h) => h.anchorId === 'engines-vad'));

  const storageHits = filterSettingsSearch('路径 目录');
  assert.ok(storageHits.some((h) => h.anchorId === 'env-paths'));
});
