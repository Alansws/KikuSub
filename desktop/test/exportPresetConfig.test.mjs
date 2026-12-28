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
  matchesPreset,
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
  container: 'auto',
  audioTrack: 'auto',
  audioCodec: 'auto',
  fpsMode: 'source',
  cfr: false,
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

// ---------------------------------------------------------------------------
// P5（2026-12-14）：补全 5 个字段 + 脏态判定
// ---------------------------------------------------------------------------

test('P5：container / audioTrack / audioCodec / fpsMode / cfr 往返映射不丢', () => {
  const ui = {
    ...UI,
    container: 'mkv',
    audioTrack: 'all',
    audioCodec: 'aac192',
    fpsMode: 'cap_30',
    cfr: true,
  };
  const config = configFromUi(ui);
  assert.equal(config.container, 'mkv');
  assert.equal(config.audio_track, 'all');
  assert.equal(config.audio_codec, 'aac192');
  assert.equal(config.fps_mode, 'cap_30');
  assert.equal(config.cfr, true);
  // 再套回界面：五个字段都要在补丁里
  const patch = uiPatchFromConfig(config);
  assert.equal(patch.container, 'mkv');
  assert.equal(patch.audioTrack, 'all');
  assert.equal(patch.audioCodec, 'aac192');
  assert.equal(patch.fpsMode, 'cap_30');
  assert.equal(patch.cfr, true);
});

test('P5：默认值不落盘（auto / source / false 都不写）', () => {
  const config = configFromUi(UI);
  assert.equal('container' in config, false);
  assert.equal('audio_track' in config, false);
  assert.equal('audio_codec' in config, false);
  assert.equal('fps_mode' in config, false);
  assert.equal('cfr' in config, false);
});

test('P5：cfr=false 不会被当成空值丢掉（uiPatch 的 is-empty 判定）', () => {
  // 预设显式写 cfr:false 时必须能套回界面，否则「取消固定帧率」套不上
  const patch = uiPatchFromConfig({ cfr: false, fps_mode: '30' });
  assert.equal(patch.cfr, false);
  assert.equal(patch.fpsMode, '30');
});

test('P5：matchesPreset 判定脏态（只比预设里真的写了的字段）', () => {
  const config = { mode: 'burn', codec: 'hevc', quality: 42 };
  assert.equal(matchesPreset({ ...UI, codec: 'hevc', quality: 42 }, config), true);
  // 手改了画质 → 脏
  assert.equal(matchesPreset({ ...UI, codec: 'hevc', quality: 60 }, config), false);
  // 手改了预设没提的字段（字幕轨）→ 不脏
  assert.equal(matchesPreset({ ...UI, track: 'target', codec: 'hevc', quality: 42 }, config), true);
  // 浮点尾巴不算脏
  assert.equal(matchesPreset({ ...UI, codec: 'hevc', quality: 42.4 }, config), true);
  assert.equal(matchesPreset(null, config), false);
  assert.equal(matchesPreset(UI, null), false);
  assert.equal(matchesPreset(UI, {}), false, '空配置不能算「匹配」');
});

test('P5：摘要给非默认容器 / 帧率 / 音轨短标识', () => {
  assert.equal(
    presetSummary({ mode: 'burn', resolution: '1080p', codec: 'hevc', quality: 38, container: 'mkv' }),
    '1080p · H.265 · 硬字幕 · 画质 38 · MKV',
  );
  assert.equal(
    presetSummary({ mode: 'soft', resolution: '1080p', codec: 'h264', quality: 40, fps_mode: 'cap_30', cfr: true }),
    '1080p · H.264 · 软字幕 · 画质 40 · ≤30fps 固定',
  );
  assert.equal(
    presetSummary({ mode: 'copy', resolution: 'source', audio_track: 'all' }),
    '原画 · 仅封装 · 全音轨',
  );
});

test('include_chapter_points：默认 true 不落盘，显式 false 往返保留', () => {
  const defaultCfg = configFromUi({ ...UI, includeChapterPoints: true });
  assert.equal('include_chapter_points' in defaultCfg, false);
  const offCfg = configFromUi({ ...UI, includeChapterPoints: false });
  assert.equal(offCfg.include_chapter_points, false);
  const patch = uiPatchFromConfig(offCfg);
  assert.equal(patch.includeChapterPoints, false);
});

test('nameTemplate ↔ name_template 往返映射与旧 filename_template 兼容', () => {
  const defaultCfg = configFromUi({ ...UI, nameTemplate: '' });
  assert.equal('name_template' in defaultCfg, false);

  const cfg = configFromUi({ ...UI, nameTemplate: '{stem}-{res}{ext}' });
  assert.equal(cfg.name_template, '{stem}-{res}{ext}');
  assert.deepEqual(uiPatchFromConfig(cfg).nameTemplate, '{stem}-{res}{ext}');

  const legacyPatch = uiPatchFromConfig({ filename_template: '{stem}{ext}' });
  assert.equal(legacyPatch.nameTemplate, '{stem}{ext}');
});

