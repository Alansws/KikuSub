/**
 * 影片名的唯一口径（`lib/filmName.ts`）。
 *
 * 用例全部来自本机真实数据（2026-12-14 实测）：
 *
 * - `lexicon.json` 115 张卡的 `source` 有 **48 种原始字符串**，归一后只有 **3 部片**
 *   （`TRACK1 …` 80 张 / `GVH-710_restored` 15 张 / `DMOW-132_restored` 10 张）；
 * - `translation_style.json` 52 条样本的 `source` 有 **25 种原始字符串**，归一后
 *   **2 部片**（带 `.mp4` / `.wav` 后缀）。
 *
 * 页头「来源 48 部片」与风格库来源下拉裂成十几项，根因都是没走这一层。
 */

import assert from 'node:assert/strict';
import test from 'node:test';

import { filmName, filmNames } from '../renderer/src/lib/filmName.ts';

test('剥尾部时间码（HH:MM:SS / MM:SS / 毫秒）', () => {
  const cases = [
    ['TRACK1 开始执行强制舔耳之刑 00:10:17', 'TRACK1 开始执行强制舔耳之刑'],
    ['GVH-710_restored 00:29:40', 'GVH-710_restored'],
    ['DMOW-132 1:02:03', 'DMOW-132'],
    ['DMOW-132 02:03', 'DMOW-132'],
    ['DMOW-132 00:00:10.500', 'DMOW-132'],
    ['DMOW-132 00:00:10,25', 'DMOW-132'],
  ];
  for (const [raw, expected] of cases) assert.equal(filmName(raw), expected, raw);
});

test('剥媒体后缀（时间码先剥、后缀后剥）', () => {
  const cases = [
    ['GVH-710_restored.mp4 00:35:22', 'GVH-710_restored'],
    ['TRACK1 开始执行强制舔耳之刑.wav 00:02:49', 'TRACK1 开始执行强制舔耳之刑'],
    ['dmow-132.MKV', 'dmow-132'],
    ['track1.flac', 'track1'],
    ['1.命乞い色仕掛けと搾精フェラチオ.mp3 #107', '1.命乞い色仕掛けと搾精フェラチオ'],
    ['TRACK1.wav #8 00:02:49', 'TRACK1'],
    ['TRACK1 00:02:49 #8', 'TRACK1'],
  ];
  for (const [raw, expected] of cases) assert.equal(filmName(raw), expected, raw);
});

test('没有时间码与后缀时原样返回（只去首尾空白）', () => {
  assert.equal(filmName('DMOW-132'), 'DMOW-132');
  assert.equal(filmName('  TRACK1  '), 'TRACK1');
  assert.equal(filmName(''), '');
  assert.equal(filmName(null), '');
  assert.equal(filmName(undefined), '');
});

test('只有时间码或孤立句号的串不剥（剥完会变成空串，反而丢信息）', () => {
  // 与后端 `core/lexicon_ops.film_name` 行为一致：`_FILM_TAIL` 要求时间码或 #N 前有空白。
  assert.equal(filmName('00:10:17'), '00:10:17');
  assert.equal(filmName('#107'), '#107');
});

test('词库 48 种原始来源归一成 3 部片（本机真实样本）', () => {
  const raw = [
    'TRACK1 开始执行强制舔耳之刑 00:10:17',
    'TRACK1 开始执行强制舔耳之刑 00:08:47',
    'TRACK1 开始执行强制舔耳之刑 00:04:39',
    'GVH-710_restored 00:29:40',
    'GVH-710_restored 00:00:10',
    'DMOW-132_restored 01:02:03',
  ];
  const films = new Set(raw.map(filmName));
  assert.equal(films.size, 3);
  assert.deepEqual([...films].sort(), [
    'DMOW-132_restored',
    'GVH-710_restored',
    'TRACK1 开始执行强制舔耳之刑',
  ]);
});

test('风格库 25 种原始来源归一成 2 部片（本机真实样本）', () => {
  const raw = [
    'GVH-710_restored.mp4 00:35:22',
    'GVH-710_restored.mp4 00:47:14',
    'TRACK1 开始执行强制舔耳之刑.wav 00:02:49',
    'TRACK1 开始执行强制舔耳之刑.wav 00:10:50',
  ];
  assert.deepEqual([...new Set(raw.map(filmName))].sort(), [
    'GVH-710_restored',
    'TRACK1 开始执行强制舔耳之刑',
  ]);
});

test('filmNames 按卡去重（一张卡跨两部片只算两个名字，重复出现不叠加）', () => {
  assert.deepEqual(
    filmNames(['TRACK1 00:10:17', 'TRACK1 00:08:47', 'GVH-710 00:00:10', '', null]),
    ['TRACK1', 'GVH-710'],
  );
  assert.deepEqual(filmNames([]), []);
});
