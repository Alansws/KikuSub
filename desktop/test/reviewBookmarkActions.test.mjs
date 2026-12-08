/**
 * 校对断点按钮动作的单测（2026-12-08）。
 *
 * 这一组守的是「用户报障过的那条语义」：徽章 = 跳回，铅笔 = 更新 / 推进，
 * × = 清除。任何把「点徽章变成更新」或「没断点时铅笔写成更新」的改动都会红。
 */
import assert from 'node:assert/strict';
import test from 'node:test';

import {
  gotoHintFor,
  markActionFor,
  markHintFor,
} from '../renderer/src/lib/reviewBookmarkActions.ts';
import { bookmarkLabel } from '../renderer/src/lib/reviewBookmark.ts';

const cue = (start, end, text = 'x') => ({ start, end, text });

test('没有断点时铅笔是「设置」', () => {
  assert.equal(markActionFor(false, false, 3), 'set');
  const hint = markHintFor(false, false, 3);
  assert.equal(hint.action, 'set');
  assert.equal(hint.ariaLabel, '标记校对断点');
  assert.match(hint.title, /水位线/);
});

test('没有字幕时铅笔文案改成「标播放头」，不说成「记下这一句」', () => {
  const hint = markHintFor(false, false, -1);
  assert.equal(hint.action, 'set');
  assert.match(hint.title, /播放头/);
});

test('断点在别的句子上 → 铅笔是「更新」（覆盖旧水位线）', () => {
  assert.equal(markActionFor(true, false, 7), 'update');
  const hint = markHintFor(true, false, 7);
  assert.equal(hint.ariaLabel, '更新校对断点到当前句');
  assert.match(hint.title, /覆盖旧水位线/);
});

test('断点就在当前句 → 铅笔是「推进到下一句」', () => {
  assert.equal(markActionFor(true, true, 7), 'advance');
  const hint = markHintFor(true, true, 7);
  assert.equal(hint.ariaLabel, '推进校对断点到下一句');
  assert.match(hint.title, /推进到下一句/);
});

test('有断点时铅笔绝不写成「标记」：三种状态的动作互不相同', () => {
  assert.notEqual(markActionFor(true, false, 0), 'set');
  assert.notEqual(markActionFor(true, true, 0), 'set');
});

test('徽章本体永远是「跳回」，文案里点名旁边的铅笔才是更新', () => {
  const hint = gotoHintFor('第 12 句 · 00:47.000');
  assert.match(hint.ariaLabel, /^跳回校对断点/);
  assert.match(hint.title, /铅笔/);
  assert.ok(!/更新到当前句/.test(hint.ariaLabel), '徽章不该自称更新');
});

test('徽章句号跟「跳回会落在哪一句」一致，而不是快照里的旧下标', () => {
  const cues = [cue(0, 2), cue(2, 4), cue(4, 6)];
  const bookmark = {
    time: 4,
    cue_index: 2,
    cue_start: 4,
    cue_end: 6,
    text: '第三句',
    at: 1,
  };
  // 表里删掉了后面的句子：下标 2 已经越界，但时间码仍落在第 2 句上
  const shorter = [cue(0, 3.5), cue(3.6, 4.4)];
  assert.equal(bookmarkLabel(bookmark, undefined, cues), '第 3 句 · 00:04.000');
  assert.equal(bookmarkLabel(bookmark, undefined, shorter), '第 2 句 · 00:04.000');
  // 不传 cues 时保持旧口径（导入页摘要等只读场景没有字幕表）
  assert.equal(bookmarkLabel(bookmark), '第 3 句 · 00:04.000');
});
