/**
 * 「筛选进出后重新定位」与「筛选态滚动行号」的纯计算单测（2026-12-09）。
 *
 * 守用户报的那个 bug：在小旗里点开「只看疑难句」、再点一次退出，列表回到第 1 条；
 * 之后在波形上点刚看过的那条字幕，表格也不跟过去（要先点旁边一条再点回来才跳）。
 */
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

import { scrollRowFor, tableProjection } from '../renderer/src/lib/reviewFlagTable.ts';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const readSrc = (rel) => fs.readFileSync(path.join(ROOT, rel), 'utf8');

const cue = (id, start, end, text = 'x') => ({ id, start, end, text });
const flag = (id) => ({ id, start: 0, end: 1, text: 'x', at: 1 });

const CUES = [
  cue('c0', 0, 1),
  cue('c1', 1, 2),
  cue('c2', 2, 3),
  cue('c3', 3, 4),
  cue('c4', 4, 5),
];
const FLAGS = [flag('c1'), flag('c4')];
const ROW_H = 30;

const projection = (only) => tableProjection(CUES, FLAGS, only, 0, CUES.length, ROW_H);

test('全量模式：滚动行号就是真实下标（与筛选前的口径一致）', () => {
  const p = projection(false);
  assert.equal(scrollRowFor(p, 0, false), 0);
  assert.equal(scrollRowFor(p, 3, false), 3);
});

test('筛选态：滚动行号是筛选结果里的行位置，不是真实下标', () => {
  const p = projection(true);
  // 只有 c1 / c4 两行
  assert.deepEqual(p.indices, [1, 4]);
  assert.equal(scrollRowFor(p, 1, true), 0);
  assert.equal(scrollRowFor(p, 4, true), 1);
});

test('筛选态：目标句没被标记时落到行号最近的标记句，不会原地不动', () => {
  const p = projection(true);
  assert.equal(scrollRowFor(p, 0, true), 0); // 最近的是 c1 → 第 0 行
  assert.equal(scrollRowFor(p, 2, true), 0); // 1 比 4 近
  assert.equal(scrollRowFor(p, 3, true), 1); // 4 比 1 近
});

test('筛选态但一条标记都没有：投影退回全量，滚动按真实下标算', () => {
  // `only=true` 但没有标记：tableProjection 内部退回全量（filtered=false），
  // 调用方必须读投影自己的 `filtered` 标志，而不是拿 flagFilter.only 当判据。
  const p = tableProjection(CUES, [], true, 0, CUES.length, ROW_H);
  assert.equal(p.filtered, false);
  assert.equal(scrollRowFor(p, 2, p.filtered), 2);
});

test('非法下标一律返回 -1，调用方据此跳过滚动', () => {
  const p = projection(false);
  assert.equal(scrollRowFor(p, -1, false), -1);
  assert.equal(scrollRowFor(p, -5, true), -1);
});

test('全量模式的行号不受当前虚拟窗口影响（不按 rowStart 平移）', () => {
  // 用户滚到第 3 行时窗口起点是 3；此时要滚到第 4 句，绝对行号仍是 4
  const p = tableProjection(CUES, FLAGS, false, 3, 5, ROW_H);
  assert.equal(scrollRowFor(p, 4, false), 4);
});

test('回归契约：表头 × 退出筛选、右键菜单走 toggleFlagFilter、视图与状态机自动复位', () => {
  const barSrc = readSrc('renderer/src/components/review/UncertainCueBar.svelte');
  assert.match(barSrc, /onclick=\{disableFlagFilter\}/);
  assert.doesNotMatch(barSrc, /clearAllFlags/);

  const menuSrc = readSrc('renderer/src/components/review/ReviewContextMenu.svelte');
  assert.doesNotMatch(menuSrc, /flagFilter\.only\s*=/);
  assert.match(menuSrc, /toggleFlagFilter\(\)/);
  assert.match(menuSrc, /clearAllFlags\(\)/);

  const viewSrc = readSrc('renderer/src/views/ReviewView.svelte');
  assert.match(viewSrc, /const flagFiltered = \$derived\(rows\.filtered\);/);
  assert.match(viewSrc, /syncFlagFilterProjection\(filtered\)/);
  assert.match(viewSrc, /filtered === prevFlagFiltered/);
  const flagEffect = viewSrc.match(/let prevFlagFiltered = false;\s*\$effect\(\(\) => \{([\s\S]*?)\}\);/);
  assert.ok(flagEffect, 'missing flagFiltered $effect block');
  assert.doesNotMatch(flagEffect[1], /resetFlagFilter\(/);
  assert.doesNotMatch(flagEffect[1], /rows\.filtered/);
  assert.match(viewSrc, /resetFlagFilter\(\)/);

  const storeSrc = readSrc('renderer/src/lib/reviewFlags.svelte.ts');
  assert.match(storeSrc, /export function resetFlagFilter\(\)[\s\S]*flagFilter\.only = false;\s*pinnedCue = -1;/);
  assert.match(storeSrc, /export function syncFlagFilterProjection\(filtered: boolean\)[\s\S]*if \(flagFilter\.only && !filtered\) resetFlagFilter\(\);/);
  assert.match(storeSrc, /export async function clearAllFlags\(\)[\s\S]*resetFlagFilter\(\);/);
  assert.match(storeSrc, /export async function toggleFlagAt\([\s\S]*?if \(flagFilter\.only && currentFlagCount\(\) === 0\) resetFlagFilter\(\);/);
  assert.match(storeSrc, /export async function toggleCurrentFlag\([\s\S]*?return toggleFlagAt\(play\.selected/);
});
