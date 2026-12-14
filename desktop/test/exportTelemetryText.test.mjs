/**
 * 遥测文案（`lib/exportTelemetryText.ts`）。
 *
 * 这些字符串会同时出现在 64px 任务条、底栏胶囊、Dock 与悬停气泡里——
 * 一旦各拼一套就会漂移（「剩 8 分」和「0:08:12」并存），所以钉在这里。
 */

import assert from 'node:assert/strict';
import test from 'node:test';

import { telemetryOf } from '../renderer/src/lib/exportProgress.ts';
import {
  bytesText,
  clockText,
  etaChipText,
  fpsText,
  percentText,
  phaseText,
  progressClockText,
  speedText,
  telemetryDetailRows,
  telemetryLine,
  telemetryTooltip,
} from '../renderer/src/lib/exportTelemetryText.ts';

const FULL = {
  percentFloat: 90.97,
  fps: 114.66,
  avgFps: 130.73,
  speedX: 4.78,
  writtenBytes: 412 * 1024 ** 2,
  bitrateKbps: 6842.3,
  outS: 312,
  elapsedS: 65,
  totalS: 746,
  targetName: 'ep01.zh-Hans.1080p.cq38.hevc.mp4',
  phaseIndex: 2,
  phaseTotal: 2,
  phaseLabel: '视频编码',
  paused: false,
};

test('telemetryOf 对缺字段的状态给全零读数', () => {
  const empty = telemetryOf({});
  assert.equal(empty.percentFloat, 0);
  assert.equal(empty.targetName, '');
  assert.equal(empty.paused, false);
  assert.equal(telemetryOf(null).phaseTotal, 0);
});

test('时间 / 体积 / 百分比格式化', () => {
  assert.equal(clockText(312), '05:12');
  assert.equal(clockText(3723), '1:02:03');
  assert.equal(clockText(-1), '--:--');
  assert.equal(bytesText(412 * 1024 ** 2), '412 MB');
  assert.equal(bytesText(1.4 * 1024 ** 3), '1.4 GB');
  assert.equal(bytesText(0), '');
  assert.equal(percentText(90.97), '91.0%');
  assert.equal(percentText(90.97, 2), '90.97%');
  assert.equal(etaChipText(31), '剩 00:31');
  assert.equal(etaChipText(null), '');
});

test('帧率 / 倍速 / 阶段串', () => {
  assert.equal(fpsText(FULL), '114.7 fps（均 130.7）');
  assert.equal(fpsText({ ...FULL, avgFps: 0 }), '114.7 fps');
  assert.equal(fpsText({ ...FULL, fps: 0 }), '');
  assert.equal(speedText(FULL), '4.8×');
  assert.equal(speedText({ ...FULL, speedX: 0 }), '');
  assert.equal(phaseText(FULL), '阶段 2/2 · 视频编码');
  assert.equal(phaseText({ ...FULL, phaseIndex: 0 }), '');
});

test('行 2 遥测串按密度降级：full → compact → minimal', () => {
  assert.equal(telemetryLine(FULL), '114.7 fps（均 130.7） · 4.8× · 05:12 / 12:26 · 412 MB');
  assert.equal(telemetryLine(FULL, 'compact'), '114.7 fps（均 130.7） · 4.8× · 05:12 / 12:26');
  assert.equal(telemetryLine(FULL, 'minimal'), '114.7 fps（均 130.7） · 4.8×');
  // 没有总时长时只给已编时长，不写 `/ --:--`
  assert.equal(progressClockText({ ...FULL, totalS: 0 }), '05:12');
  assert.equal(progressClockText({ ...FULL, outS: 0 }), '');
});

test('悬停明细带目标文件 / 两位小数 / 管线，且可拼成多行 tooltip', () => {
  const rows = telemetryDetailRows(FULL, {
    stage: '正在烧录字幕并编码…',
    path: '/Users/me/Movies',
    pipeline: 'hevc_videotoolbox · 音频直通',
  });
  const labels = rows.map((row) => row.label);
  assert.ok(labels.includes('目标文件'));
  assert.ok(labels.includes('实时帧率'));
  assert.ok(labels.includes('编码管线'));
  const progress = rows.find((row) => row.label === '进度');
  assert.equal(progress?.value, '90.97%');
  const tooltip = telemetryTooltip(FULL, { pipeline: 'hevc_videotoolbox · 音频直通' });
  assert.ok(tooltip.includes('\n'));
  assert.ok(tooltip.startsWith('目标文件：'));
});
