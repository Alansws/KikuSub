/**
 * 疑难句筛选的表格行投影单测（2026-12-08）。
 *
 * 守两件事：筛选关闭时行为与改动前**完全一致**（虚拟窗口的 padTop/padBottom 必须
 * 还原到原来的公式），以及筛选开启时行号是 `app.cues` 的真实下标而不是 0..n。
 */
import assert from 'node:assert/strict';
import test from 'node:test';

import {
  flagPosition,
  projectRows,
  tableProjection,
} from '../renderer/src/lib/reviewFlagTable.ts';

const cue = (id, start, end, text = 'x') => ({ id, start, end, text });
const flag = (id) => ({ id, start: 0, end: 1, text: 'x', at: 1 });

const CUES = [
  cue('c0', 0, 1),
  cue('c1', 1, 2),
  cue('c2', 2, 3),
  cue('c3', 3, 4),
  cue('c4', 4, 5),
  cue('c5', 5, 6),
];
const FLAGS = [flag('c1'), flag('c4')];
const ROW_H = 30;

test('全量模式：padTop/padBottom 与旧公式一致', () => {
  const rows = CUES.slice(2, 4); // 虚拟窗口的第 2–3 行
  const p = projectRows(CUES, rows, 2, ROW_H, false);
  assert.deepEqual(p.indices, [2, 3]);
  assert.equal(p.padTop, 2 * ROW_H);
  assert.equal(p.padBottom, 2 * ROW_H);
  assert.equal(p.total, CUES.length);
  assert.equal(p.rows.length, 2);
});

test('全量模式：越界 rowStart 被夹住，不产生负占位', () => {
  const p = projectRows(CUES, CUES, 99, ROW_H, false);
  assert.equal(p.padTop, 6 * ROW_H);
  assert.equal(p.padBottom, 0);
});

test('筛选模式：只返回标记行，行号是真实下标', () => {
  const rows = [CUES[1], CUES[4]];
  const p = projectRows(CUES, rows, 0, ROW_H, true);
  assert.deepEqual(p.indices, [1, 4]);
  assert.equal(p.padTop, 0);
  assert.equal(p.padBottom, 0);
  assert.equal(p.total, 2);
});

test('没有 id 的旧响应按「起止+文本」找回下标', () => {
  const legacy = [{ start: 1, end: 2, text: 'b' }, { start: 4, end: 5, text: 'e' }];
  const rows = [{ start: 1, end: 2, text: 'b' }];
  const p = projectRows(legacy, rows, 0, ROW_H, true);
  assert.deepEqual(p.indices, [0]);
});

test('tableProjection：筛选关闭时原样返回窗口切片', () => {
  const p = tableProjection(CUES, FLAGS, false, 1, 3, ROW_H);
  assert.deepEqual(p.indices, [1, 2]);
  assert.deepEqual([...p.flagged], [1, 4]);
  assert.equal(p.padTop, ROW_H);
});

test('tableProjection：筛选开启时只剩标记行，且仍带 flagged 集合', () => {
  const p = tableProjection(CUES, FLAGS, true, 0, 6, ROW_H);
  assert.deepEqual(p.indices, [1, 4]);
  assert.deepEqual([...p.flagged], [1, 4]);
  assert.deepEqual(p.rows.map((c) => c.id), ['c1', 'c4']);
});

test('tableProjection：没有标记时即使开了筛选也退回全量', () => {
  const p = tableProjection(CUES, [], true, 0, 6, ROW_H);
  assert.equal(p.rows.length, 6);
  assert.equal(p.flagged.size, 0);
});

test('tableProjection：标记指向已删除的句子时不制造空行', () => {
  const p = tableProjection(CUES, [flag('gone')], true, 0, 6, ROW_H);
  assert.equal(p.rows.length, 6); // 没有有效标记 → 视作无筛选
  assert.equal(p.flagged.size, 0);
});

test('flagPosition 给出「当前句在疑难列表里的第几个」', () => {
  const list = [1, 4];
  assert.equal(flagPosition(list, 1), 0);
  assert.equal(flagPosition(list, 4), 1);
  assert.equal(flagPosition(list, 0), -1);
});
