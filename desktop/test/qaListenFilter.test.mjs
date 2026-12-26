import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

import {
  DEFAULT_LISTEN_GROUP,
  filterListenItems,
  listenGroupOf,
  resolveEffectiveListenGroup,
  summarizeListenItems,
} from '../renderer/src/lib/qaListenFilter.ts';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');

function makeLowItems(count) {
  return Array.from({ length: count }, (_, i) => ({
    id: `low-${i + 1}`,
    start: i * 10,
    kind: 'suspect',
    group: 'low',
  }));
}

function makeMissItems(count) {
  return Array.from({ length: count }, (_, i) => ({
    id: `miss-${i + 1}`,
    start: i * 10 + 1,
    kind: 'coverage',
    group: 'miss',
  }));
}

test('missCount=0 且 lowCount=16 时，默认分组展示全部 16 条而非空态', () => {
  const items = makeLowItems(16);
  const statuses = {};
  assert.equal(DEFAULT_LISTEN_GROUP, 'all');

  const effective = resolveEffectiveListenGroup(DEFAULT_LISTEN_GROUP, 0, 16);
  assert.equal(effective, 'all');

  const summary = summarizeListenItems(items, statuses, effective);
  assert.equal(summary.listenTotal, 16);
  assert.equal(summary.missCount, 0);
  assert.equal(summary.lowCount, 16);
  assert.equal(summary.viewPending, 16);
  assert.equal(summary.viewDone, 0);
  assert.equal(summary.viewTotal, 16);

  assert.equal(filterListenItems(items, statuses, effective, 'pending').length, 16);
  assert.equal(filterListenItems(items, statuses, effective, 'all').length, 16);
  assert.equal(filterListenItems(items, statuses, effective, 'done').length, 0);
});

test('missCount=5, lowCount=16 时，listenTotal 恒为 21 而 viewTotal 随分组变化', () => {
  const items = [...makeMissItems(5), ...makeLowItems(16)];
  const statuses = {
    'miss-1': { status: 'done' },
    'low-1': { status: 'done' },
    'low-2': { status: 'done' },
  };

  const sAll = summarizeListenItems(items, statuses, 'all');
  assert.equal(sAll.listenTotal, 21);
  assert.equal(sAll.viewTotal, 21);
  assert.equal(sAll.viewDone, 3);
  assert.equal(sAll.viewPending, 18);

  const sMiss = summarizeListenItems(items, statuses, 'miss');
  assert.equal(sMiss.listenTotal, 21);
  assert.equal(sMiss.viewTotal, 5);
  assert.equal(sMiss.viewDone, 1);
  assert.equal(sMiss.viewPending, 4);

  const sLow = summarizeListenItems(items, statuses, 'low');
  assert.equal(sLow.listenTotal, 21);
  assert.equal(sLow.viewTotal, 16);
  assert.equal(sLow.viewDone, 2);
  assert.equal(sLow.viewPending, 14);
});

test('resolveEffectiveListenGroup 仅在纯 miss 场景收束为 miss，其余保留用户选择', () => {
  assert.equal(resolveEffectiveListenGroup('all', 5, 0), 'miss');
  assert.equal(resolveEffectiveListenGroup('low', 5, 0), 'miss');
  assert.equal(resolveEffectiveListenGroup('all', 0, 16), 'all');
  assert.equal(resolveEffectiveListenGroup('miss', 0, 16), 'miss');
  assert.equal(resolveEffectiveListenGroup('low', 0, 16), 'low');
  assert.equal(listenGroupOf({ id: 'a', kind: 'coverage' }), 'miss');
  assert.equal(listenGroupOf({ id: 'b', kind: 'ensemble' }), 'miss');
  assert.equal(listenGroupOf({ id: 'c', kind: 'suspect' }), 'low');
});

test('QaFilterBar 静态结构守卫：.qa-subbar 位于 .qa-bar 之外，且类型「全部」使用 listenTotal', () => {
  const src = fs.readFileSync(
    path.join(ROOT, 'renderer/src/components/qa/QaFilterBar.svelte'),
    'utf8',
  );
  const qaBarStart = src.indexOf('<div class="qa-bar"');
  const styleStart = src.indexOf('<style>');
  const subbarStart = src.indexOf('<div class="qa-subbar"');
  assert.ok(qaBarStart >= 0, '未找到 .qa-bar');
  assert.ok(subbarStart > qaBarStart && subbarStart < styleStart, '未找到位于模板内的 .qa-subbar');

  const between = src.slice(qaBarStart, subbarStart);
  assert.doesNotMatch(between, /class="qa-div"/, '.qa-bar 内不应残留分隔线 .qa-div');
  assert.doesNotMatch(between, /低置信/, '.qa-bar 内不应再放置问题类型胶囊');

  const subbarBlock = src.slice(subbarStart, styleStart);
  assert.match(subbarBlock, /label:\s*'全部',\s*count:\s*listenTotal/, '.qa-subbar 全部计数必须使用 listenTotal');
  assert.doesNotMatch(subbarBlock, /count:\s*viewTotal/, '.qa-subbar 禁止误用 viewTotal');
});

test('GUI QA v2 切换与 Report v1 / QA v1 死字段清理静态守卫', () => {
  const cuesApi = fs.readFileSync(path.join(ROOT, 'renderer/src/lib/cuesApi.ts'), 'utf8');
  assert.match(cuesApi, /'\/api\/qa\?mode=v2'/, 'cuesApi.getQa 必须请求 /api/qa?mode=v2');

  const emptyStates = fs.readFileSync(
    path.join(ROOT, 'renderer/src/components/qa/QaEmptyStates.svelte'),
    'utf8',
  );
  assert.doesNotMatch(emptyStates, /scanned\.dropped/);
  assert.doesNotMatch(emptyStates, /scanned\.suspect/);
  assert.doesNotMatch(emptyStates, /reportFindings/);

  const qaPanel = fs.readFileSync(path.join(ROOT, 'renderer/src/components/QaPanel.svelte'), 'utf8');
  assert.doesNotMatch(qaPanel, /app\.report\?\.quality\?\.coverage/);
  assert.doesNotMatch(qaPanel, /app\.report\?\.quality\?\.low_confidence/);
});
