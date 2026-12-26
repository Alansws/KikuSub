import assert from 'node:assert/strict';
import test from 'node:test';

import { exportSpec, exportSpecLabel, secondsLabel } from '../renderer/src/lib/exportSpec.ts';
import {
  bytesLabel,
  durationLabel,
  mediaSpec,
  mediaSpecLine,
  orientationLabel,
} from '../renderer/src/lib/mediaSpec.ts';

/**
 * 媒体 / 导出规格的**单一信息源**守卫（2026-12 前端优化 · G1）。
 *
 * 这些规则一旦漂移，用户会在同一屏看到两个不同的帧率（`30fps` 与 `29.970 fps`），
 * 或者看到「导出 640×360」和「源片 1920×1080」被当成同一件事。
 * 纯函数能测，所以直接测函数（`desktop/test/mediaSpec.test.mjs`）。
 */

const MEDIA = {
  video_width: 1920,
  video_height: 1080,
  video_codec: 'h264',
  video_fps: 29.97,
  duration: 4971,
  size: 13_000_000_000,
};

test('分辨率用乘号，编码名统一成 H.264 / H.265', () => {
  const spec = mediaSpec(MEDIA);
  assert.equal(spec.resolution, '1920×1080');
  assert.equal(spec.codec, 'H.264');
  assert.equal(mediaSpec({ ...MEDIA, video_codec: 'hevc' }).codec, 'H.265');
  assert.equal(mediaSpec({ ...MEDIA, video_codec: 'avc1' }).codec, 'H.264');
});

test('帧率只有一个格式：29.970 fps，绝不 round 成 30', () => {
  assert.equal(mediaSpec(MEDIA).fpsLabel, '29.970 fps');
  // 23.976 不能变成 24
  assert.equal(mediaSpec({ ...MEDIA, video_fps: 23.976 }).fpsLabel, '23.976 fps');
  // 整帧率也要保留三位小数
  assert.equal(mediaSpec({ ...MEDIA, video_fps: 30 }).fpsLabel, '30.000 fps');
  // 缺省 / 0 → 空串（不猜）
  assert.equal(mediaSpec({ ...MEDIA, video_fps: 0 }).fpsLabel, '');
  assert.equal(mediaSpec({ ...MEDIA, video_fps: undefined }).fpsLabel, '');
});

test('方向：横屏 / 竖屏 / 方形；宽高缺省不猜', () => {
  assert.equal(mediaSpec(MEDIA).orientation, '横屏');
  assert.equal(mediaSpec({ ...MEDIA, video_width: 1080, video_height: 1920 }).orientation, '竖屏');
  assert.equal(mediaSpec({ ...MEDIA, video_width: 1080, video_height: 1080 }).orientation, '方形');
  assert.equal(orientationLabel(0, 0), '');
});

test('片长：不足一小时 m:ss，超过一小时 h:mm:ss', () => {
  assert.equal(mediaSpec(MEDIA).duration, '1:22:51');
  assert.equal(durationLabel(150), '2:30');
  assert.equal(durationLabel(0), '');
});

test('体积：12 GB', () => {
  assert.equal(mediaSpec(MEDIA).size, '12 GB');
  assert.equal(bytesLabel(740_000), '723 KB');
  assert.equal(bytesLabel(0), '');
});
test('片名悬停气泡一行摘要，缺省字段不进串', () => {
  assert.equal(mediaSpecLine(MEDIA), '1920×1080 · H.264 · 29.970 fps · 1:22:51');
  assert.equal(mediaSpecLine(null), '');
  assert.equal(mediaSpecLine({ video_width: 640, video_height: 360 }), '640×360');
});

test('导出规格：一处派生，输出规格 / 体积耗时 / 色彩空间各有归属', () => {
  const plan = {
    width: 640,
    height: 360,
    video_bitrate: 300_000,
    estimated_bytes: 740_000,
    estimated_seconds: 7,
    tonemap_hdr: false,
  };
  const spec = exportSpec(plan, 'h264');
  assert.equal(spec.resolution, '640×360');
  assert.equal(spec.bitrate, '0.3 Mbps');
  assert.equal(spec.codec, 'H.264');
  assert.equal(spec.colorSpace, '');
  assert.equal(spec.estimatedBytes, '723 KB');
  assert.equal(spec.estimatedSeconds, '7s');
  assert.equal(spec.estimated, '723 KB · 7s');
  // HDR 转码才带 Rec.709
  assert.equal(exportSpec({ ...plan, tonemap_hdr: true }).colorSpace, 'Rec.709');
  // 编码按**用户选择**走，不等服务端计划
  assert.equal(exportSpec(plan, 'hevc').codec, 'H.265');
});

test('导出规格一行：仅封装时说的是另一件事', () => {
  const plan = { width: 640, height: 360, video_bitrate: 300_000 };
  assert.equal(exportSpecLabel(plan, 'h264', 'burn'), '640×360 · 0.3 Mbps · H.264');
  assert.equal(exportSpecLabel(plan, 'h264', 'copy'), '不重编码 · 原始画质');
  // 计划还没回来时不崩、不猜
  assert.equal(exportSpec(null).resolution, '');
  assert.equal(exportSpecLabel(null).includes('undefined'), false);
});

test('耗时标签：秒 / 分秒 / 时分秒', () => {
  assert.equal(secondsLabel(7), '7s');
  assert.equal(secondsLabel(80), '1m 20s');
  assert.equal(secondsLabel(120), '2m');
  assert.equal(secondsLabel(3600), '1h');
  assert.equal(secondsLabel(4520), '1h 15m 20s');
  assert.equal(secondsLabel(7260), '2h 1m');
  assert.equal(secondsLabel(0), '');
});
