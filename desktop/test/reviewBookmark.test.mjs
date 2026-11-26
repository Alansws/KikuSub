import assert from 'node:assert/strict';
import test from 'node:test';

import {
  bookmarkFromCue,
  bookmarkFromPlayhead,
  bookmarkLabel,
  bookmarkOnCue,
  nextBookmarkTarget,
  resolveBookmarkIndex,
  resumeHint,
} from '../renderer/src/lib/reviewBookmark.ts';

function cue(start, end, text = '') {
  return { start, end, text };
}

const bookmark = (overrides = {}) => ({
  time: 10,
  cue_index: 1,
  cue_start: 10,
  cue_end: 12,
  text: '第二句',
  at: 1,
  ...overrides,
});

test('bookmarkFromCue：时间码 = 这一句的入点，原文截 200 字', () => {
  const anchor = bookmarkFromCue(cue(10.0004, 12.5, 'x'.repeat(400)), 3, 7);
  assert.equal(anchor.time, 10);
  assert.equal(anchor.cue_index, 3);
  assert.equal(anchor.cue_start, 10);
  assert.equal(anchor.cue_end, 12.5);
  assert.equal(anchor.text.length, 200);
  assert.equal(anchor.at, 7);
});

test('bookmarkFromPlayhead：没有字幕时按播放头记', () => {
  const anchor = bookmarkFromPlayhead(-3, 2);
  assert.deepEqual(anchor, {
    time: 0,
    cue_index: -1,
    cue_start: 0,
    cue_end: 0,
    text: '',
    at: 2,
  });
});

test('resolveBookmarkIndex：下标还指同一句时直接用下标', () => {
  const cues = [cue(0, 2), cue(10, 12), cue(14, 16)];
  assert.equal(resolveBookmarkIndex(cues, bookmark()), 1);
  // 起止轻微挪动（局部重转）仍然认下标
  assert.equal(
    resolveBookmarkIndex([cue(0, 2), cue(10.3, 12.3), cue(14, 16)], bookmark()),
    1,
  );
});

test('resolveBookmarkIndex：下标漂了按时间码就近落回', () => {
  // 在前面插了一句，原下标 1 现在指向 14 秒那句；时间码 10 秒落在新表第 2 句
  const cues = [cue(0, 2), cue(3, 4), cue(10, 12), cue(14, 16)];
  assert.equal(resolveBookmarkIndex(cues, bookmark()), 2);
});

test('resolveBookmarkIndex：整表重写后按时间 / 文本兜底，不丢断点', () => {
  const cues = [cue(8, 9, '前一句'), cue(10.5, 12, '第二句'), cue(20, 21, '后一句')];
  // 时间码落在 10.5–12 里 → 第 2 句
  assert.equal(resolveBookmarkIndex(cues, bookmark()), 1);
  // 时间对不上但起点离锚点最近 → 仍然给出最近的一句
  assert.equal(
    resolveBookmarkIndex([cue(30, 31), cue(9, 9.5)], bookmark({ cue_index: -1 })),
    1,
  );
  assert.equal(resolveBookmarkIndex([], bookmark()), -1);
});

test('bookmarkOnCue / bookmarkLabel / resumeHint', () => {
  const cues = [cue(0, 2), cue(10, 12)];
  assert.equal(bookmarkOnCue(cues, bookmark(), 1), true);
  assert.equal(bookmarkOnCue(cues, bookmark(), 0), false);
  assert.equal(bookmarkLabel(bookmark()), '第 2 句 · 00:10.000');
  assert.equal(bookmarkLabel(bookmark({ cue_index: -1, text: '' })), '00:10.000');
  assert.equal(bookmarkLabel(null), '');
  assert.equal(resumeHint(bookmark()), '上次校对到第 2 句 · 00:10.000');
  assert.equal(resumeHint(bookmark({ cue_index: -1 })), '上次校对到手动位置 · 00:10.000');
  assert.equal(resumeHint(null), '');
});

test('nextBookmarkTarget：不在当前句就标当前句，已经在这一句就推进到下一句', () => {
  const cues = [cue(0, 2), cue(10, 12), cue(14, 16)];
  assert.deepEqual(nextBookmarkTarget(cues, null, 0, 0), { time: 0, cue_index: 0 });
  // 断点已经在第 2 句（下标 1），再按一次 → 第 3 句
  assert.deepEqual(nextBookmarkTarget(cues, bookmark(), 1, 10), {
    time: 14,
    cue_index: 2,
  });
  // 已经在最后一句：停在本句，不跳回片头
  const last = bookmark({ cue_index: 2, cue_start: 14, cue_end: 16, time: 14 });
  assert.deepEqual(nextBookmarkTarget(cues, last, 2, 14), { time: 14, cue_index: 2 });
  // 没有字幕：标播放头
  assert.deepEqual(nextBookmarkTarget([], null, 0, 33.5), { time: 33.5, cue_index: -1 });
});
