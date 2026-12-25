import assert from 'node:assert/strict';
import test from 'node:test';

import {
  applyProgressEvent,
  batchLabel,
  emptyTelemetry,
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
  const done = terminalPatch({ type: 'done', job: { result: { name: 'a.mp4' } } });
  assert.equal(done.running, false);
  assert.equal(done.progress, 100);
  assert.equal(done.error, '');
  assert.deepEqual(done.result, { name: 'a.mp4' });
  // 没有上一次遥测时给默认值（浮点百分比同步到 100、ETA 归零）
  assert.equal(done.telemetry.percentFloat, 100);
  assert.equal(done.telemetry.paused, false);
  assert.equal(done.run.etaS, 0);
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

test('terminalPatch：done 保留上一次遥测读数，只把百分比与 ETA 收尾', () => {
  const previous = {
    telemetry: {
      percentFloat: 98.11,
      fps: 24,
      avgFps: 23.5,
      speedX: 1.2,
      writtenBytes: 1024,
      bitrateKbps: 900,
      outS: 12,
      elapsedS: 9,
      totalS: 12.2,
      targetName: 'ep01.mp4',
      phaseIndex: 2,
      phaseTotal: 2,
      phaseLabel: '视频编码',
      paused: false,
    },
    run: { etaS: 0.3, batchIndex: 1, batchTotal: 2, batchLabel: '第 1 章' },
  };
  const patch = terminalPatch({ type: 'done', job: { result: { path: '/o/ep01.mp4' } } }, previous);
  // 98.11% 必须真的变成 100（界面与 Dock 徽标读的是 percentFloat）
  assert.equal(patch.telemetry.percentFloat, 100);
  assert.equal(patch.telemetry.fps, 24, '其它读数不该被抹掉');
  assert.equal(patch.telemetry.targetName, 'ep01.mp4');
  assert.equal(patch.run.etaS, 0);
  assert.equal(patch.run.batchLabel, '第 1 章');
});

test('遥测：progress_pct 给小数百分比，且单调不减', () => {
  const first = applyProgressEvent(EMPTY, { percent: 90, progress_pct: 90.97 });
  assert.equal(first.telemetry.percentFloat, 90.97);
  const back = applyProgressEvent(first, { percent: 90, progress_pct: 90.12 });
  assert.equal(back.telemetry.percentFloat, 90.97, 'ffmpeg 回退一行不能让百分比倒退');
  const forward = applyProgressEvent(back, { percent: 91, progress_pct: 91.4 });
  assert.equal(forward.telemetry.percentFloat, 91.4);
});

test('遥测：fps / 均帧 / 倍速 / 体积 / 阶段 / 目标文件名都透传', () => {
  const next = applyProgressEvent(EMPTY, {
    percent: 50,
    progress_pct: 50.25,
    fps: 114.66,
    avg_fps: 130.73,
    speed_x: 4.78,
    total_size: 142819320,
    bitrate_kbps: 6842.3,
    out_s: 312,
    total_s: 620.9,
    elapsed_s: 65,
    target_name: 'ep01.hevc.mp4',
    phase_index: 2,
    phase_total: 2,
    phase_label: '视频编码',
  });
  const t = next.telemetry;
  assert.equal(t.fps, 114.66);
  assert.equal(t.avgFps, 130.73);
  assert.equal(t.speedX, 4.78);
  assert.equal(t.writtenBytes, 142819320);
  assert.equal(t.bitrateKbps, 6842.3);
  assert.equal(t.targetName, 'ep01.hevc.mp4');
  assert.equal(t.phaseIndex, 2);
  assert.equal(t.phaseTotal, 2);
  assert.equal(t.phaseLabel, '视频编码');
  // 总时长直接使用后端透传真源，不再用百分比反推
  assert.equal(t.totalS, 620.9);
});

test('遥测：burn 模式带 10% 基数时总时长按 total_s 锁定不漂移，且 speed_x 正常透出', () => {
  const next = applyProgressEvent(EMPTY, {
    percent: 34,
    progress_pct: 34.2,
    out_s: 256,
    total_s: 948.167,
    speed_x: 3.75,
  });
  assert.equal(next.telemetry.totalS, 948.167);
  assert.equal(next.telemetry.speedX, 3.75);
  // 缺省 total_s 时不反推假时长（保持 0 由视图层兜底 plan?.duration）
  const fallback = applyProgressEvent(EMPTY, {
    percent: 34,
    progress_pct: 34.2,
    out_s: 256,
  });
  assert.equal(fallback.telemetry.totalS, 0);
});

test('遥测：缺字段保留上一次，暂停态可下发', () => {
  const first = applyProgressEvent(EMPTY, {
    percent: 40,
    fps: 100,
    target_name: 'a.mp4',
    phase_index: 1,
    phase_total: 2,
  });
  const second = applyProgressEvent(first, { percent: 41, paused: true });
  assert.equal(second.telemetry.fps, 100);
  assert.equal(second.telemetry.targetName, 'a.mp4');
  assert.equal(second.telemetry.phaseIndex, 1);
  assert.equal(second.telemetry.paused, true);
  // run 的形状保持不变（既有 11 条断言依赖它）
  assert.deepEqual(Object.keys(second.run).sort(), ['batchIndex', 'batchLabel', 'batchTotal', 'etaS']);
});

test('emptyTelemetry() 每次返回独立归零对象', () => {
  const a = emptyTelemetry();
  assert.deepEqual(a, {
    percentFloat: 0,
    fps: 0,
    avgFps: 0,
    speedX: 0,
    writtenBytes: 0,
    bitrateKbps: 0,
    outS: 0,
    elapsedS: 0,
    totalS: 0,
    targetName: '',
    phaseIndex: 0,
    phaseTotal: 0,
    phaseLabel: '',
    paused: false,
  });
  a.percentFloat = 88.5;
  a.targetName = 'mutated.mp4';
  a.paused = true;
  const b = emptyTelemetry();
  assert.equal(b.percentFloat, 0);
  assert.equal(b.targetName, '');
  assert.equal(b.paused, false);
});

test('取消后重跑：重置 telemetry 后新任务从真实低百分比起步而不卡在旧进度', () => {
  const first = applyProgressEvent(EMPTY, {
    percent: 45,
    progress_pct: 45.2,
    paused: true,
    total_size: 150_000_000,
    target_name: 'old.mp4',
    total_s: 600,
    phase_index: 2,
    phase_total: 2,
    phase_label: '视频编码',
  });
  assert.equal(first.telemetry.percentFloat, 45.2);
  // 模拟取消终态（terminalPatch 本身不抹 telemetry）
  assert.deepEqual(terminalPatch({ type: 'cancelled' }), {
    running: false,
    error: '',
    stage: '已取消',
  });
  assert.equal(first.telemetry.percentFloat, 45.2);

  // 模拟 startExport() 调用 resetExportProgress()
  const reset = { ...EMPTY, telemetry: emptyTelemetry() };
  const second = applyProgressEvent(reset, {
    percent: 1,
    progress_pct: 1.25,
    out_s: 3,
    target_name: 'new.mp4',
    total_s: 240,
  });
  assert.equal(second.telemetry.percentFloat, 1.25);
  assert.equal(second.telemetry.paused, false);
  assert.equal(second.telemetry.targetName, 'new.mp4');
  assert.equal(second.telemetry.writtenBytes, 0);
  assert.equal(second.telemetry.totalS, 240);
  assert.equal(second.telemetry.phaseIndex, 0);
});

test('完成后二次导出：重置 telemetry 后新任务不卡死在 100%', () => {
  const first = applyProgressEvent(EMPTY, { percent: 99, progress_pct: 99.1, target_name: 'done.mp4' });
  const done = terminalPatch({ type: 'done', job: { result: { name: 'done.mp4' } } }, first);
  assert.equal(done.telemetry.percentFloat, 100);

  const reset = { ...EMPTY, telemetry: emptyTelemetry() };
  const second = applyProgressEvent(reset, { percent: 2, progress_pct: 2.5 });
  assert.equal(second.telemetry.percentFloat, 2.5);
});
