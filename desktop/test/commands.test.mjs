import assert from 'node:assert/strict';
import test from 'node:test';

import { filterCommands, fuzzyScore } from '../renderer/src/lib/commands.ts';

const SAMPLE = [
  { id: 'view.import', label: '前往：导入媒体', group: '视图', keywords: ['import', 'daoru'] },
  { id: 'view.review', label: '前往：核对台', group: '视图', keywords: ['review', 'heduitai'] },
  { id: 'view.translate', label: '前往：双语翻译', group: '视图', keywords: ['translate', 'fanyi'] },
  { id: 'tool.settings', label: '打开偏好设置', group: '工具', keywords: ['settings', 'preferences'] },
];

test('空查询保持原始顺序返回全部命令', () => {
  const res = filterCommands(SAMPLE, '   ');
  assert.equal(res.length, SAMPLE.length);
  assert.deepEqual(res.map((x) => x.id), SAMPLE.map((x) => x.id));
});

test('中文与英文关键词均可命中命令并按相关度排序', () => {
  assert.deepEqual(filterCommands(SAMPLE, '核对').map((x) => x.id), ['view.review']);
  assert.deepEqual(filterCommands(SAMPLE, 'translate').map((x) => x.id), ['view.translate']);
  assert.deepEqual(filterCommands(SAMPLE, 'pref').map((x) => x.id), ['tool.settings']);
});

test('精确或子串匹配得分高于子序列匹配', () => {
  const exact = fuzzyScore('打开偏好设置', SAMPLE[3]);
  const subseq = fuzzyScore('打设', SAMPLE[3]);
  assert.ok(exact > subseq);
  assert.ok(subseq > 0);
  assert.equal(fuzzyScore('不存在的词', SAMPLE[0]), 0);
});
