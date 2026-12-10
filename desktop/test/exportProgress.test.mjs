import assert from 'node:assert/strict';
import test from 'node:test';

import {
  applyProgressEvent,
  batchLabel,
  etaLabel,
  isTerminalEvent,
  progressPercent,
  terminalPatch,
} from '../renderer/src/lib/exportProgress.ts';

const EMPTY = {
  percent: 0,
  stage: '',
  outS: 0,
  speed: '',
  run: { etaS: null, batchIndex: 0, batchTotal: 0, batchLabel: '' },
};

test('progressPercent 优先 job_percent，其次 percent，最后 ratio', () => {
  assert.equal(progressPercent({ job_percent: 42, percent: 10, ratio: 0.1 }), 42);
  assert.equal(progressPercent({ percent: 10, ratio: 0.1 }), 10);
  assert.equal(progressPercent({ ratio: 0.5 }), 50);
  assert.equal(progressPercent({}), 0);
  // 异常值不越界
  assert.equal(progressPercent({ percent: 999 }), 100);
  assert.equal(progressPercent({ percent: -5 }), 0);
});

test('百分比单调不减：ffmpeg 回退一行也不会让进度倒退', () => {
  const first = applyProgressEvent(EMPTY, { percent: 40 });
  assert.equal(first.percent, 40);
  const back = applyProgressEvent(first, { percent: 35 });
  assert.equal(back.percent, 40);
  const forward = applyProgressEvent(back, { percent: 55 });
  assert.equal(forward.percent, 55);
});

test('ETA 缺失或负数时降级为 null（不显示「还剩 NaN」）', () => {
  assert.equal(applyProgressEvent(EMPTY, { percent: 10 }).run.etaS, null);
  assert.equal(applyProgressEvent(EMPTY, { percent: 10, eta_s: -3 }).run.etaS, null);
  assert.equal(applyProgressEvent(EMPTY, { percent: 10, eta_s: Number.NaN }).run.etaS, null);
  assert.equal(applyProgressEvent(EMPTY, { percent: 10, eta_s: 62.5 }).run.etaS, 62.5);
});

test('单文件导出：不写批次字段，run 保持 0 / 0', () => {
  const next = applyProgressEvent(EMPTY, { percent: 30, stage: '正在编码…', out_s: 12, speed: '3.2x' });
  assert.equal(next.stage, '正在编码…');
  assert.equal(next.outS, 12);
  assert.equal(next.speed, '3.2x');
  assert.equal(next.run.batchIndex, 0);
  assert.equal(next.run.batchTotal, 0);
  assert.equal(next.run.batchLabel, '');
});

test('拆章导出：带 batch_index 时写入第几章 / 共几章 / 章名', () => {
  const next = applyProgressEvent(EMPTY, {
    percent: 60,
    batch_index: 2,
    batch_total: 3,
    current_label: '章节三',
    eta_s: 40,
  });
  assert.deepEqual(next.run, {
    etaS: 40,
    batchIndex: 2,
    batchTotal: 3,
    batchLabel: '章节三',
  });
});

test('拆章事件之间保留上一章批次：不带 batch_index 的常规进度不会把它清掉', () => {
  const withBatch = applyProgressEvent(EMPTY, {
    percent: 50,
    batch_index: 2,
    batch_total: 3,
    current_label: '章节三',
  });
  const plain = applyProgressEvent(withBatch, { percent: 58, eta_s: 20 });
  assert.equal(plain.run.batchIndex, 2);
  assert.equal(plain.run.batchTotal, 3);
  assert.equal(plain.run.batchLabel, '章节三');
  assert.equal(plain.percent, 58);
});

test('stage / speed 只在事件里有时才更新（缺省保留上一次）', () => {
  const first = applyProgressEvent(EMPTY, { percent: 10, stage: '正在编码…', speed: '2x' });
  const second = applyProgressEvent(first, { percent: 20 });
  assert.equal(second.stage, '正在编码…');
  assert.equal(second.speed, '2x');
  const third = applyProgressEvent(second, { percent: 30, stage: '正在写入章节…' });
  assert.equal(third.stage, '正在写入章节…');
});

test('etaLabel 覆盖秒 / 分秒 / 小时三档，未知返回空串', () => {
  assert.equal(etaLabel(null), '');
  assert.equal(etaLabel(0), '');
  assert.equal(etaLabel(45), '预计还剩 45 秒');
  assert.equal(etaLabel(188), '预计还剩 3 分 08 秒');
  assert.equal(etaLabel(3700), '预计还剩 1 小时 1 分');
});

test('batchLabel 单文件返回空串，多章带章名', () => {
  assert.equal(batchLabel(0, 0), '');
  assert.equal(batchLabel(1, 1), '');
  assert.equal(batchLabel(2, 3, '章节三'), '第 2 / 3 章 · 章节三');
  assert.equal(batchLabel(2, 3), '第 2 / 3 章');
});

test('isTerminalEvent 只认 done / error / cancelled', () => {
  assert.equal(isTerminalEvent({ type: 'progress' }), false);
  assert.equal(isTerminalEvent({ type: 'done' }), true);
  assert.equal(isTerminalEvent({ type: 'error' }), true);
  assert.equal(isTerminalEvent({ type: 'cancelled' }), true);
});

test('terminalPatch：done 置 100 并带结果，error 带原因，cancelled 改文案', () => {
  assert.deepEqual(terminalPatch({ type: 'done', job: { result: { name: 'a.mp4' } } }), {
    running: false,
    progress: 100,
    error: '',
    result: { name: 'a.mp4' },
  });
  assert.deepEqual(terminalPatch({ type: 'error', message: '磁盘满了' }), {
    running: false,
    error: '磁盘满了',
  });
  assert.deepEqual(terminalPatch({ type: 'cancelled' }), {
    running: false,
    error: '',
    stage: '已取消',
  });
  assert.equal(terminalPatch({ type: 'progress' }), null);
});
