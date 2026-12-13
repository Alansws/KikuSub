/**
 * 导出预设 ↔ 界面状态的映射（`lib/exportPresetConfig.ts`）。
 *
 * 守两件事：1. 保存时**不写默认值**（否则以后改默认档会被旧预设钉死）；
 * 2. 套用时只覆盖预设里真的有的键（不会把手调的字幕轨一起重置）。
 */

import assert from 'node:assert/strict';
import test from 'node:test';

import {
  configFromUi,
  presetSummary,
  presetTitle,
  uiPatchFromConfig,
} from '../renderer/src/lib/exportPresetConfig.ts';

const UI = {
  mode: 'burn',
  track: 'both',
  lang: 'zh-Hans',
  resolution: '1080p',
  preset: 'standard',
  rateControl: 'quality',
  quality: 42,
  bitrateKbps: 0,
  engine: 'auto',
  aspect: 'source',
  fitMode: 'cover',
  codec: 'hevc',
  colorSpace: 'auto',
  performance: 'balanced',
  exportSrt: true,
  writeChapters: true,
  splitByChapter: false,
};

test('configFromUi 用后端字段名，默认档位不落盘', () => {
  const config = configFromUi(UI);
  assert.equal(config.mode, 'burn');
  assert.equal(config.rate_control, 'quality');
  assert.equal(config.encoder_engine, 'auto');
  assert.equal(config.fit_mode, 'cover');
  assert.equal(config.quality, 42);
  // standard 是默认档：不写进预设，以后改默认档不会被旧预设钉死
  assert.equal('preset' in config, false);
  assert.equal(configFromUi({ ...UI, preset: 'archive' }).preset, 'archive');
});

test('uiPatchFromConfig 只覆盖存在的键', () => {
  const patch = uiPatchFromConfig({
    mode: 'copy',
    codec: 'hevc',
    quality: 55,
  });
  assert.deepEqual(patch, { mode: 'copy', codec: 'hevc', quality: 55 });
  // 预设没提的字段（字幕轨 / 分辨率）不出现，套用后保持用户当前值
  assert.equal('track' in patch, false);
  assert.equal('resolution' in patch, false);
  assert.deepEqual(uiPatchFromConfig(null), {});
});

test('presetSummary 一行读得下（右栏 348px）', () => {
  assert.equal(
    presetSummary({ mode: 'burn', resolution: '1080p', codec: 'hevc', quality: 42 }),
    '1080p · H.265 · 硬字幕 · 画质 42',
  );
  assert.equal(presetSummary({ mode: 'copy', resolution: 'source' }), '原画 · 仅封装');
  assert.equal(
    presetSummary({ mode: 'soft', resolution: '2160p', codec: 'h264', rate_control: 'bitrate', bitrate_kbps: 8000 }),
    '4K · H.264 · 软字幕 · 8 Mbps',
  );
  assert.equal(presetSummary(null), '');
});

test('presetTitle 标出出厂预设并带备注', () => {
  assert.equal(presetTitle({ name: 'A', builtin: true }), 'A（出厂预设）');
  assert.equal(presetTitle({ name: 'A', note: '备注' }), 'A\n备注');
});
