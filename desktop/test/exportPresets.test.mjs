/**
 * 感知画质档位的纯逻辑单测（Wave 5）。
 *
 * 守三件事：
 * 1. 五档顺序与锚点稳定（后端 `QUALITY_TIERS` 的镜像，漂移会让「标准均衡」点下去
 *    却不是 38 分）；
 * 2. 旧 key（small / balanced / high / ultra）平滑映射，历史快照不丢；
 * 3. 未知 key 退回标准均衡——绝不把非法档位发给服务端（422 会让整个导出卡住）。
 */

import assert from 'node:assert/strict';
import test from 'node:test';

import {
  LEGACY_PRESETS,
  PRESET_QUALITY,
  VALID_PRESETS,
  normalizeExportPreset,
} from '../renderer/src/lib/exportPresets.ts';

test('五档顺序与滑杆锚点', () => {
  assert.deepEqual([...VALID_PRESETS], [
    'compact',
    'standard',
    'high',
    'near_lossless',
    'archive',
  ]);
  assert.deepEqual(
    VALID_PRESETS.map((key) => PRESET_QUALITY[key]),
    [12, 38, 58, 79, 95],
  );
  // 锚点必须单调递增：滑杆向右永远是更高画质。
  const anchors = VALID_PRESETS.map((key) => PRESET_QUALITY[key]);
  assert.deepEqual(anchors, [...anchors].sort((a, b) => a - b));
});

test('旧档位平滑映射到新档位', () => {
  assert.equal(normalizeExportPreset('small'), LEGACY_PRESETS.small);
  assert.equal(normalizeExportPreset('balanced'), 'standard');
  assert.equal(normalizeExportPreset('high'), 'high');
  assert.equal(normalizeExportPreset('ultra'), 'near_lossless');
});

test('旧四档的实测画质刚好落在四档上（不是近似猜测）', () => {
  // 旧曲线 51 - 0.35q：small 78 → RF 23.7 / compact 24；balanced 84 → 21.6 / 21.5；
  // high 90 → 19.5；ultra 96 → 17.4 / near_lossless 17.5。
  assert.equal(normalizeExportPreset('small'), 'compact');
  assert.equal(normalizeExportPreset('balanced'), 'standard');
  assert.equal(normalizeExportPreset('ultra'), 'near_lossless');
});

test('未知 / 空值退回标准均衡', () => {
  assert.equal(normalizeExportPreset('turbo'), 'standard');
  assert.equal(normalizeExportPreset(''), 'standard');
  assert.equal(normalizeExportPreset(undefined), 'standard');
  assert.equal(normalizeExportPreset(42), 'standard');
});

test('新档位原样通过（不做二次映射）', () => {
  for (const key of VALID_PRESETS) {
    assert.equal(normalizeExportPreset(key), key);
  }
});
