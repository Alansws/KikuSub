/**
 * 风格库的「按来源影片筛选」与批量迁移选择（`lib/styleMemory.svelte.ts` 的纯函数部分）。
 *
 * 实测背景：用户 52 条样本里 TRACK1 22 条、GVH-710 3 条、其余散在别处，
 * 但旧界面只能一条条点开看 `source`——「10 秒把 default 拆清」根本做不到。
 * 这里只锁口径：按影片名聚合、条数降序、空来源不参与。
 */

import assert from 'node:assert/strict';
import test from 'node:test';

import { styleSources } from '../renderer/src/lib/styleList.ts';

function row(id, source) {
  return {
    id,
    profile: 'default',
    jp: `台詞${id}`,
    bad_zh: '',
    good_zh: `译法${id}`,
    reason: '',
    terms: [],
    pinned: false,
    source,
    used_count: 0,
    created_at: 0,
    updated_at: 0,
  };
}

test('按出处字符串原样聚合（不猜、不归一化）', () => {
  // 收割写入的出处是**影片名**（`harvestMediaName`），但手工导入的行可能带时间码。
  // 这里原样聚合：归一化影片名是个人词库那边的口径（`core.lexicon_ops.film_name`），
  // 风格库不擅自改用户的出处文字。
  const rows = [
    row('1', 'TRACK1 00:01:00'),
    row('2', 'TRACK1 00:05:00'),
    row('3', 'GVH-710'),
  ];
  const sorted = styleSources(rows);
  assert.equal(sorted.length, 3);
  assert.ok(sorted.every((item) => item.count === 1));
  assert.deepEqual(
    sorted.map((item) => item.source),
    ['GVH-710', 'TRACK1 00:01:00', 'TRACK1 00:05:00'],
  );
});

test('同一来源按出现次数排序在前', () => {
  const rows = [row('1', 'GVH-710'), row('2', 'TRACK1'), row('3', 'TRACK1')];
  const first = styleSources(rows)[0];
  assert.equal(first.source, 'TRACK1');
  assert.equal(first.count, 2);
});

test('空来源不参与筛选选项', () => {
  const rows = [row('1', ''), row('2', '  '), row('3', 'TRACK1')];
  assert.deepEqual(styleSources(rows), [{ source: 'TRACK1', count: 1 }]);
});
