import assert from 'node:assert/strict';
import test from 'node:test';

import { mergeAgentTimeline } from '../renderer/src/lib/workspaceSyncHelpers.ts';

function row(id, overrides = {}) {
  return {
    id,
    at: 1700000000 + id,
    category: 'edit',
    stage: 'translate',
    label: `修改第 ${id} 条文本`,
    delta: '',
    focus_index: id - 1,
    focus_time: id * 1.5,
    ...overrides,
  };
}

test('mergeAgentTimeline: 空输入或完全一致的快照返回原数组引用', () => {
  const base = [row(1), row(2), row(3)];
  assert.strictEqual(mergeAgentTimeline(base, undefined, 80), base);
  assert.strictEqual(mergeAgentTimeline(base, [], 80), base);

  const duplicate = [row(3), row(1), row(2)];
  assert.strictEqual(mergeAgentTimeline(base, duplicate, 80), base);
});

test('mergeAgentTimeline: 新增条目按 id 升序合并并在超限时截断旧条目', () => {
  const base = [row(1), row(2)];
  const next = mergeAgentTimeline(base, [row(4), row(3)], 3);
  assert.notStrictEqual(next, base);
  assert.deepEqual(
    next.map((item) => item.id),
    [2, 3, 4],
  );
});

test('mergeAgentTimeline: 同 id 条目字段变化时返回新数组', () => {
  const base = [row(1), row(2)];
  const next = mergeAgentTimeline(base, [row(2, { label: '更新后文案', delta: '+1' })], 80);
  assert.notStrictEqual(next, base);
  assert.equal(next[1].label, '更新后文案');
  assert.equal(next[1].delta, '+1');
});
