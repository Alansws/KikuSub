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

test('按影片名归一后聚合（2026-12-14 T2：时间码与后缀不是影片身份）', () => {
  // 收割写入的出处是**影片名**（`harvestMediaName`），但手工导入的行常带时间码或
  // 媒体后缀。这里与个人词库走同一口径（`lib/filmName.ts` ↔ `core.lexicon_ops.film_name`），
  // 否则同一部片会在「按来源筛选」下拉里裂成十几项。
  const rows = [
    row('1', 'TRACK1 00:01:00'),
    row('2', 'TRACK1 00:05:00'),
    row('3', 'GVH-710'),
    row('4', 'GVH-710_restored.mp4 00:35:22'),
  ];
  const sorted = styleSources(rows);
  assert.deepEqual(sorted, [
    { source: 'TRACK1', count: 2 },
    { source: 'GVH-710', count: 1 },
    { source: 'GVH-710_restored', count: 1 },
  ]);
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

test('同一 .mp3 不同 #N 句号聚合为 1 项', () => {
  const rows = [
    row('1', '1.命乞い色仕掛けと搾精フェラチオ.mp3 #8'),
    row('2', '1.命乞い色仕掛けと搾精フェラチオ.mp3 #17'),
    row('3', '1.命乞い色仕掛けと搾精フェラチオ.mp3 #107'),
  ];
  assert.deepEqual(styleSources(rows), [
    { source: '1.命乞い色仕掛けと搾精フェラチオ', count: 3 },
  ]);
});
