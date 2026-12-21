/**
 * 疑难句标记与音频片段的渲染层纯计算单测（2026-12-08）。
 */
import assert from 'node:assert/strict';
import test from 'node:test';

import {
  clipFileName,
  clipSummaryLabel,
  flagCountLabel,
  flagForCue,
  flagStatusOf,
  flagTitle,
  flaggedCount,
  flaggedIds,
  flaggedRows,
  hasFlagDetails,
  isCueFlagged,
  reviewedFlagCount,
  stepFlaggedRow,
  visibleRows,
} from '../renderer/src/lib/reviewFlags.ts';

const cue = (id, start, end, text = 'x') => ({ id, start, end, text });
const flag = (id, start = 0, end = 1, text = 'x') => ({ id, start, end, text, at: 1 });

const CUES = [
  cue('c1', 0, 1),
  cue('c2', 1, 2),
  cue('c3', 2, 3),
  cue('c4', 3, 4),
  cue('c5', 4, 5),
];
const FLAGS = [flag('c2'), flag('c4')];

test('没有标记时计数为 0，筛选回到全量', () => {
  assert.equal(flaggedCount(CUES, []), 0);
  assert.deepEqual(flaggedRows(CUES, []), []);
  assert.deepEqual(visibleRows(CUES, [], true), []);
  assert.deepEqual(visibleRows(CUES, [], false), [0, 1, 2, 3, 4]);
});

test('标记按 id 对到行号，对不上的直接跳过', () => {
  assert.deepEqual(flaggedRows(CUES, FLAGS), [1, 3]);
  // 旧标记指向已删除的句子：不算数，也不制造空行
  assert.deepEqual(flaggedRows(CUES, [...FLAGS, flag('gone')]), [1, 3]);
  assert.equal(flaggedCount(CUES, FLAGS), 2);
});

test('没有 id 的句不会被误判成标记句', () => {
  const noId = [{ start: 0, end: 1, text: 'x' }];
  assert.equal(isCueFlagged(noId[0], [flag('')]), false);
  assert.deepEqual(flaggedRows(noId, [flag('')]), []);
});

test('筛选只改视图，不改行号（表格仍按原下标渲染）', () => {
  assert.deepEqual(visibleRows(CUES, FLAGS, true), [1, 3]);
  assert.deepEqual(visibleRows(CUES, FLAGS, false), [0, 1, 2, 3, 4]);
});

test('上一条 / 下一条按环形走', () => {
  // 当前在第 0 句（不是标记句）→ 下一条是第 1 句
  assert.equal(stepFlaggedRow(CUES, FLAGS, 0, 1), 1);
  // 当前已在最后一条标记句上 → 下一条绕回第一条
  assert.equal(stepFlaggedRow(CUES, FLAGS, 3, 1), 1);
  // 上一条同理
  assert.equal(stepFlaggedRow(CUES, FLAGS, 1, -1), 3);
  assert.equal(stepFlaggedRow(CUES, FLAGS, 4, -1), 3);
  // 中间位置
  assert.equal(stepFlaggedRow(CUES, FLAGS, 1, 1), 3);
  assert.equal(stepFlaggedRow(CUES, FLAGS, 3, -1), 1);
});

test('没有标记时上下一条返回 -1（调用方据此提示而不是乱跳）', () => {
  assert.equal(stepFlaggedRow(CUES, [], 0, 1), -1);
  assert.equal(stepFlaggedRow([], FLAGS, 0, 1), -1);
});

test('计数文案带位置时显示「第 N 条」', () => {
  assert.equal(flagCountLabel(0), '疑难 0');
  assert.equal(flagCountLabel(7), '疑难 7');
  assert.equal(flagCountLabel(7, 2), '疑难 7 · 第 3 条');
  assert.equal(flagCountLabel(7, 99), '疑难 7');
});

test('标记提示说清它是人工状态、不改文本', () => {
  assert.match(flagTitle(true), /取消/);
  assert.match(flagTitle(false), /人工回顾状态/);
  assert.match(flagTitle(false), /不改字幕文本/);
});

test('片段文件名与后端同口径', () => {
  assert.equal(
    clipFileName('测试用_言叶之庭.mkv', 119, 3.48, 5.12),
    '测试用_言叶之庭.mkv - #0120 00m03.480s-00m05.120s.wav',
  );
  assert.equal(clipFileName('', 0, 0, 1), 'clip - #0001 00m00.000s-00m01.000s.wav');
  // 非法字符被替换，冒号不进文件名（拷到别的文件系统不会炸）
  const weird = clipFileName('a/b:c*d', 4, 1, 2);
  assert.ok(!weird.includes('/') && !weird.includes(':') && !weird.includes('*'));
});

test('片段时长文案带留白说明', () => {
  assert.equal(clipSummaryLabel(3, 0.5), '3.00s（含前后各 0.5s 留白）');
  assert.equal(clipSummaryLabel(1, 0), '1.00s');
});

test('flaggedIds 去重且跳过空 id', () => {
  const ids = flaggedIds([flag('a'), flag('a'), flag(''), { id: undefined }]);
  assert.deepEqual([...ids], ['a']);
});

test('v2 flagForCue / flagStatusOf / reviewedFlagCount / hasFlagDetails', () => {
  const v2Flags = [
    { id: 'c1', start: 0, end: 1, text: 'a', at: 1 },
    { id: 'c2', start: 1, end: 2, text: 'b', at: 1, status: 'reviewed', agent_note: '已补全' },
    { id: 'c3', start: 2, end: 3, text: 'c', at: 1, status: 'needs_human', note: '帮听' },
    { id: 'gone', start: 9, end: 10, text: 'x', at: 1, status: 'reviewed' },
  ];
  assert.equal(flagForCue(CUES[1], v2Flags)?.id, 'c2');
  assert.equal(flagForCue(CUES[4], v2Flags), null);
  assert.equal(flagStatusOf(v2Flags[0]), 'open');
  assert.equal(flagStatusOf(v2Flags[1]), 'reviewed');
  assert.equal(flagStatusOf(v2Flags[2]), 'needs_human');
  assert.equal(reviewedFlagCount(CUES, v2Flags), 1);
  assert.equal(hasFlagDetails(v2Flags[0]), false);
  assert.equal(hasFlagDetails(v2Flags[1]), true);
  assert.equal(hasFlagDetails(v2Flags[2]), true);
  assert.equal(hasFlagDetails({ ...v2Flags[0], diff: { ja_before: 'x', ja_after: 'y' } }), true);
});
