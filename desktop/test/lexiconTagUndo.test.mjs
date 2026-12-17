import assert from 'node:assert/strict';
import test from 'node:test';

import { insertTagAt, stepBackspaceRemove } from '../renderer/src/lib/lexiconTagUndo.ts';

test('Phase2: stepBackspaceRemove 第 1 次按 Backspace 只武装最后一个标签、不修改数组', () => {
  const tags = ['拟声词', '动词'];
  const step1 = stepBackspaceRemove(tags, '');
  assert.deepEqual(step1.nextTags, ['拟声词', '动词']);
  assert.equal(step1.nextArmed, '动词');
  assert.equal(step1.removed, null);
});

test('Phase2: stepBackspaceRemove 第 2 次按 Backspace 真正移除并返回 { tag, index }', () => {
  const tags = ['拟声词', '动词'];
  const step2 = stepBackspaceRemove(tags, '动词');
  assert.deepEqual(step2.nextTags, ['拟声词']);
  assert.equal(step2.nextArmed, '');
  assert.deepEqual(step2.removed, { tag: '动词', index: 1 });
});

test('Phase2: 列表顺序变化后（末尾标签不同）需重新武装，不会误删新末尾标签', () => {
  const tags = ['拟声词', '动词', '敬语'];
  const step = stepBackspaceRemove(tags, '动词');
  assert.deepEqual(step.nextTags, ['拟声词', '动词', '敬语']);
  assert.equal(step.nextArmed, '敬语');
  assert.equal(step.removed, null);
});

test('Phase2: insertTagAt 撤回时按原索引精确还原且去重、遵守 max 上限', () => {
  assert.deepEqual(insertTagAt(['拟声词', '敬语'], '动词', 1, 12), ['拟声词', '动词', '敬语']);
  assert.deepEqual(insertTagAt(['拟声词', '动词', '敬语'], '动词', 0, 12), ['动词', '拟声词', '敬语']);
  assert.deepEqual(insertTagAt(['a', 'b', 'c'], 'd', 2, 3), ['a', 'b', 'd']);
});
