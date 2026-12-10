/**
 * 校对断点「铅笔」的目标句 —— 用户实际报障的两个 bug 的回归（2026-12-09）。
 *
 * 报障原话：「假设现在是第 310 条字幕，我倒回去之后光标放在 309 的时间区域内，
 * 点铅笔能正确变成 309；但光标放在 309 和 310 中间的空隙时，点铅笔会无脑 +1
 * 变成 311。」
 *
 * 根因：旧实现只判断「断点是否在当前选中句上」，成立就 +1，完全没看光标与断点
 * 的前后关系。于是（a）停在空隙里也 +1；（b）连续点会在两句之间来回横跳。
 */
import assert from 'node:assert/strict';
import test from 'node:test';

import { cueAtPlayhead, markHintFor, planMarkBookmark } from '../renderer/src/lib/reviewBookmarkPlan.ts';

const cue = (start, end, text = 'x') => ({ start, end, text });

/** 5 条字幕，句间留 0.5s 空隙（真实字幕表里到处都是这种空隙）。 */
const CUES = [cue(0, 2), cue(2.5, 4.5), cue(5, 7), cue(7.5, 9.5), cue(10, 12)];

const bookmarkAt = (i) => ({
  time: CUES[i].start,
  cue_index: i,
  cue_start: CUES[i].start,
  cue_end: CUES[i].end,
  text: CUES[i].text,
  at: 1,
});

test('cueAtPlayhead：区间内命中该句（含端点）', () => {
  assert.equal(cueAtPlayhead(CUES, 0), 0);
  assert.equal(cueAtPlayhead(CUES, 2), 0); // 端点算第 1 句
  assert.equal(cueAtPlayhead(CUES, 3.0), 1);
  assert.equal(cueAtPlayhead(CUES, 6.0), 2);
});

test('cueAtPlayhead：空隙里回退到「刚看完的前一句」，不是后一句', () => {
  assert.equal(cueAtPlayhead(CUES, 4.7), 1); // 4.5~5.0 空隙
  assert.equal(cueAtPlayhead(CUES, 5.2), 2);
  assert.equal(cueAtPlayhead(CUES, 9.7), 3); // 9.5~10.0 空隙
});

test('cueAtPlayhead：片头空白落到第 1 句，绝不推 +1', () => {
  assert.equal(cueAtPlayhead(CUES, -5), -1);
  // 播放头在第一条之前：cueAtPlayhead 返回 -1，plan 用选中行兜底
  const plan = planMarkBookmark(CUES, bookmarkAt(2), 2, -5);
  assert.equal(plan.cue_index, 2);
});

test('回归 Bug ①：光标停在两句之间的空隙，断点回退到前一句（不是 +1）', () => {
  // 现场：断点在第 4 句（索引 3），用户回看到第 3 句，光标停在 3 与 4 之间的空隙
  const bookmark = bookmarkAt(3);
  // 选中行还停在断点那一句上（真实情况：空隙里 cueIndex=-1，选中不会自己变）
  const plan = planMarkBookmark(CUES, bookmark, 3, 4.7);
  assert.equal(plan.cue_index, 1, '应落到光标前的第 2 句，而不是 3+1=4');
  assert.equal(plan.onCurrent, false);
  assert.equal(plan.advanced, false);
});

test('回归 Bug ①：光标停在断点句内部，断点不动（不是 +1）', () => {
  const bookmark = bookmarkAt(3);
  const plan = planMarkBookmark(CUES, bookmark, 3, 8.0); // 8.0 在第 4 句 (7.5~9.5) 内
  assert.equal(plan.cue_index, 3);
  assert.equal(plan.onCurrent, true, '已经在这里：onCurrent=true，调用方提示「已在此」');
});

test('回归 Bug ②：连续点铅笔不会来回横跳', () => {
  const bookmark = bookmarkAt(3);
  // 第一次：光标在空隙 → 落到第 2 句
  const p1 = planMarkBookmark(CUES, bookmark, 3, 4.7);
  assert.equal(p1.cue_index, 1);
  // 第二次：断点已更新到第 2 句，光标还在同一位置 → 结果必须一样（幂等）
  const p2 = planMarkBookmark(CUES, bookmarkAt(1), 3, 4.7);
  assert.equal(p2.cue_index, 1);
  assert.equal(p2.onCurrent, true);
  // 第三次也一样
  assert.equal(planMarkBookmark(CUES, bookmarkAt(1), 3, 4.7).cue_index, 1);
});

test('显式推进（Shift 点铅笔）：每次稳定 +1，跨空隙也不横跳', () => {
  const plan = planMarkBookmark(CUES, bookmarkAt(1), 1, 3.0, true);
  assert.equal(plan.cue_index, 2);
  assert.equal(plan.advanced, true);
  // 继续推进
  assert.equal(planMarkBookmark(CUES, bookmarkAt(2), 2, 3.0, true).cue_index, 3);
  // 最后一句：停住，不回片头
  const last = planMarkBookmark(CUES, bookmarkAt(4), 4, 11.0, true);
  assert.equal(last.cue_index, 4);
  assert.equal(last.advanced, false);
});

test('显式推进严格 = 断点 +1，与光标位置无关', () => {
  // 断点在第 4 句、光标在第 1 句：Shift 推进就是 3+1=4，不因为光标在别处而改判
  const plan = planMarkBookmark(CUES, bookmarkAt(3), 3, 1.0, true);
  assert.equal(plan.cue_index, 4);
  assert.equal(plan.advanced, true);
  // 没有断点时的 Shift：等同于普通点击（先落下断点），不会凭空 +1
  const fresh = planMarkBookmark(CUES, null, 0, 1.0, true);
  assert.equal(fresh.cue_index, 0);
  assert.equal(fresh.advanced, false);
});

test('没有字幕时标在播放头', () => {
  const plan = planMarkBookmark([], null, 0, 33.5);
  assert.equal(plan.cue_index, -1);
  assert.equal(plan.time, 33.5);
  assert.equal(plan.onCurrent, false);
});

test('铅笔文案说清「会不会动」', () => {
  // 还没标
  assert.match(markHintFor(CUES, null, 0, 1.0).title, /记成校对进度水位线/);
  // 已在此：提示去用 Shift 推进
  assert.match(markHintFor(CUES, bookmarkAt(1), 1, 3.0).title, /已经在这里/);
  assert.match(markHintFor(CUES, bookmarkAt(1), 1, 3.0).title, /Shift|⇧/);
  // 在别处：说清会更新到第几句
  assert.match(markHintFor(CUES, bookmarkAt(3), 3, 1.0).title, /更新到第 1 句/);
});
