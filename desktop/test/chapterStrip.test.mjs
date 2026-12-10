import assert from 'node:assert/strict';
import test from 'node:test';

import { chapterStripItems, nextRangeStart } from '../renderer/src/lib/chapterStrip.ts';

/**
 * 导出页章节色条的区间计算（2026-12-10）。
 *
 * 用户截图里「波形顶部色条在 57:10 / 1:59:42 / 2:10:17 三处被切断、后半段变灰」
 * 的根因是导出页写了 `mark.end ?? duration`：时刻点被当成「从自己画到片尾」的
 * 色条，盖住了真章节。下面这些用例把规则钉死——它必须和后端
 * `core/chapters.py::layout_chapters` 逐字一致。
 */

const DURATION = 7965.19; // 2:12:45.19

/** 用户这部片子的真实数据：3 章 + 3 个时刻点。 */
const MARKS = [
  { id: 'c1', start: 0, end: 2221.61, title: '章节一' },
  { id: 'c2', start: 2221.61, end: 4253.0, title: '章节二' },
  { id: 'p1', start: 3430.0, end: null, title: '口射点' },
  { id: 'c3', start: 4253.0, end: DURATION, title: '章节三' },
  { id: 'p2', start: 7182.0, end: null, title: '后射精点' },
  { id: 'p3', start: 7817.0, end: null, title: '射精' },
];

test('时刻点不吞掉后面的章节：区间章节保留自己声明的 end', () => {
  const items = chapterStripItems(MARKS, DURATION);
  const byId = new Map(items.map((item) => [item.mark.id, item]));

  assert.equal(byId.get('c1').end, 2221.61);
  assert.equal(byId.get('c2').end, 4253.0, '章节二必须结束于 70:53，不是片尾');
  assert.equal(byId.get('c3').end, DURATION);
});

test('时刻点零宽：是标记，不是区间，不会截断所在章节', () => {
  const items = chapterStripItems(MARKS, DURATION);
  const p1 = items.find((item) => item.mark.id === 'p1');
  assert.equal(p1.isPoint, true);
  assert.equal(p1.start, 3430);
  assert.equal(p1.end, 3430, '时刻点在时间轴上是零宽的，不能铺成一段');

  const c2 = items.find((item) => item.mark.id === 'c2');
  assert.equal(c2.end, 4253, '章节二不能被肚子里的口射点截断到 57:10');
});

test('区间章节的覆盖范围连续无空洞（不会出现灰色缺口）', () => {
  const ranges = chapterStripItems(MARKS, DURATION).filter((item) => !item.isPoint);
  for (let i = 1; i < ranges.length; i += 1) {
    assert.equal(
      ranges[i].start,
      ranges[i - 1].end,
      `第 ${i} 段起点必须接上一段终点，否则色条会出现灰色断口`,
    );
  }
  assert.equal(ranges[0].start, 0);
  assert.equal(ranges[ranges.length - 1].end, DURATION);
});

test('输入乱序也按 start 排序，且重叠区间被夹到下一段起点', () => {
  const items = chapterStripItems(
    [
      { id: 'b', start: 100, end: 400, title: 'B' },
      { id: 'a', start: 0, end: 300, title: 'A' },
      { id: 'p', start: 50, end: null, title: 'P' },
    ],
    500,
  );
  assert.deepEqual(
    items.map((item) => item.mark.id),
    ['a', 'p', 'b'],
  );
  assert.equal(items[0].end, 100, 'A 声明到 300，但下一个区间章节在 100');
  assert.equal(items[1].isPoint, true);
  assert.equal(items[2].end, 400);
});

test('片长为 0 时不会算出负区间或 NaN', () => {
  const items = chapterStripItems([{ id: 'x', start: 10, end: null, title: 'X' }], 0);
  assert.equal(items.length, 1);
  assert.equal(items[0].end, 10);
  assert.ok(Number.isFinite(items[0].end));

  const lone = chapterStripItems([{ id: 'y', start: 10, end: 40, title: 'Y' }], 0);
  assert.equal(lone[0].end, 40, '没有下一条也没有片长时，保留自己声明的 end');
});

/**
 * 右端拖拽上限（2026-12-10）。
 *
 * 只把「显示」改成包住时刻点是不够的：拖拽上限若还取「下一条标记」，
 * 一抓章节二右端就会被夹回 3430（口射点），表现为「一抓就缩」。
 */
test('nextRangeStart 跳过中间的时刻点', () => {
  assert.equal(
    nextRangeStart(MARKS, 'c2', DURATION),
    4253,
    '章节二(2221.61–4253) 里有个 3430 的时刻点，上限必须是章节三的 4253',
  );
});

test('nextRangeStart 没有下一个区间章节时返回片长', () => {
  assert.equal(nextRangeStart(MARKS, 'c3', DURATION), DURATION);
});

test('nextRangeStart 末尾只有时刻点时仍返回片长', () => {
  const marks = [
    { id: 'a', start: 0, end: 100, title: 'A' },
    { id: 'p', start: 120, end: null, title: 'P' },
    { id: 'q', start: 160, end: null, title: 'Q' },
  ];
  assert.equal(nextRangeStart(marks, 'a', 300), 300, '时刻点不设上限');
});

test('nextRangeStart 对未知 id 与乱序输入都安全', () => {
  assert.equal(nextRangeStart(MARKS, 'nope', DURATION), DURATION);
  const shuffled = [
    { id: 'c3', start: 4253, end: DURATION, title: '章节三' },
    { id: 'c1', start: 0, end: 2221.61, title: '章节一' },
    { id: 'c2', start: 2221.61, end: 4253, title: '章节二' },
  ];
  assert.equal(nextRangeStart(shuffled, 'c1', DURATION), 2221.61);
});
