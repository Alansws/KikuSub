/**
 * 导出码控两态（画质优先 / 码率优先）的纯逻辑单测。
 *
 * 只测**没有任何相对导入**的纯模块（`exportSpec` / `exportLabels`）：`node --test`
 * 走原生 ESM，`exportHelpers.ts` 里的 `./clipRange`（无扩展名）在 Node 里解析不了，
 * 所以请求体那三个字段由 `tools/shots/verify_export_rate_control.mjs`（无窗口真跑一遍）
 * 与服务端用例（`tests/test_export.py`）守着。
 *
 * 这里守的是「界面怎么说话」：
 * 1. 画质优先说 `CQ 84`，绝不编一个假码率；
 * 2. 码率优先照旧说 Mbps；
 * 3. 试算体积带 `≈` 前缀——那是估算，不是承诺。
 */

import assert from 'node:assert/strict';
import test from 'node:test';

import {
  exportEncoderEngineLabel as exportEngineLabel,
  exportQualityLabel,
  exportRateControlLabel,
} from '../renderer/src/lib/exportLabels.ts';
import { normalizeExportPreset as normalizePreset } from '../renderer/src/lib/exportPresets.ts';
import { exportSpec, exportSpecLabel } from '../renderer/src/lib/exportSpec.ts';

test('画质优先的规格卡说 CQ，不说码率', () => {
  const plan = { width: 1920, height: 1080, video_bitrate: 0, rate_control: 'quality', quality: 84 };
  assert.equal(exportSpec(plan, 'h264').bitrate, 'CQ 84');
  assert.equal(exportSpecLabel(plan, 'h264'), '1920×1080 · CQ 84 · H.264');
});

test('码率优先的规格卡照旧说 Mbps', () => {
  const spec = exportSpec({
    width: 1920,
    height: 1080,
    video_bitrate: 8_000_000,
    rate_control: 'bitrate',
  });
  assert.equal(spec.bitrate, '8.0 Mbps');
});

test('试算体积进规格卡时带 ≈ 前缀（不是确定值）', () => {
  const spec = exportSpec(
    { width: 1920, height: 1080, rate_control: 'quality', quality: 84 },
    'h264',
    46_500_000,
  );
  assert.equal(spec.estimatedBytes, '≈ 44 MB');
});

test('没有试算结果时体积栏是空的，不会拿码率反推一个数', () => {
  const spec = exportSpec({ width: 1920, height: 1080, rate_control: 'quality', quality: 84 });
  assert.equal(spec.estimatedBytes, '');
});

test('档位标签换成 5 档感知档位，旧 key 也能读出人话', () => {
  const presets = [
    { key: 'compact', label: '紧凑分享', quality: 12 },
    { key: 'standard', label: '标准均衡', quality: 38 },
  ];
  assert.equal(exportQualityLabel('standard', presets), '标准均衡');
  // 历史快照里存的是旧 key：归一后再取标签，不把 balanced 原样甩给用户。
  assert.equal(exportQualityLabel('balanced', presets), '标准均衡');
  // 能力表还没加载时退回滑杆锚点值，绝不返回空串。
  assert.equal(exportQualityLabel('ultra', []), '画质 79');
  assert.equal(exportRateControlLabel('quality'), '画质优先');
  assert.equal(exportRateControlLabel('bitrate'), '码率优先');
});

test('编码引擎标签与档位归一化', () => {
  assert.equal(exportEngineLabel('auto'), '智能自动');
  assert.equal(exportEngineLabel('hardware'), '硬件加速');
  assert.equal(exportEngineLabel('software'), '软件精压');
  assert.equal(normalizePreset('small'), 'compact');
  assert.equal(normalizePreset('near_lossless'), 'near_lossless');
  assert.equal(normalizePreset('turbo'), 'standard');
});
