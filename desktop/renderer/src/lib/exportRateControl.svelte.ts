/**
 * 码控相关的导出设置动作（画质优先 / 码率优先 / 快捷档 / 平均码率）。
 *
 * 为什么单独成文件：`store.svelte.ts` 已经贴着大文件预算（红线 #11，只许变短），
 * 而这一组动作全是「改两个字段 + 记一步历史」的薄包装，没有状态。
 * 依赖方向：组件 → 本文件 → store（`editExportUi` / `exporter`）。
 */

import type { ExportUiState } from './exportHelpers';
import { exportQualityLabel, exportRateControlLabel } from './exportLabels';
import { invalidateEstimate } from './estimateState.svelte';
import { editExportUi, exporter } from './store.svelte';

/**
 * 快捷档：轻量 / 平台 / 高画质 / 母版。点它写的是**画质值**，不再是码率倍率
 * （档位 → 78 / 84 / 90 / 96，见 `core/video_export.py` 的 PRESETS）。
 */
export function setExportQualityPreset(preset: ExportUiState['preset']) {
  editExportUi(
    'quality',
    (from, to) =>
      `${exportQualityLabel(from.preset, exporter.options?.presets)} → ${exportQualityLabel(to.preset, exporter.options?.presets)}`,
    () => {
      exporter.preset = preset;
      exporter.rateControl = 'quality';
      const target = exporter.options?.presets?.find((item) => item.key === preset)?.quality;
      if (typeof target === 'number') exporter.quality = target;
      invalidateEstimate();
    },
  );
}

/** 画质滑杆（0–100，高 = 好）。连续拖动会在 1.2 秒内合并成一步历史。 */
export function setExportQuality(quality: number) {
  const next = Math.min(100, Math.max(0, Math.round(quality)));
  editExportUi(
    'quality.value',
    (from, to) => `导出画质 ${from.quality} → ${to.quality}`,
    () => {
      exporter.quality = next;
      exporter.rateControl = 'quality';
      invalidateEstimate();
    },
  );
}

export function setExportRateControl(rateControl: ExportUiState['rateControl']) {
  editExportUi(
    'rateControl',
    (from, to) =>
      `码控 ${exportRateControlLabel(from.rateControl)} → ${exportRateControlLabel(to.rateControl)}`,
    () => {
      exporter.rateControl = rateControl;
    },
  );
}

/** 平均码率（kbps）。填 0 = 交回档位阶梯自动。 */
export function setExportBitrate(kbps: number) {
  const next = Math.min(100_000, Math.max(0, Math.round(kbps)));
  editExportUi(
    'bitrate',
    (from, to) => `平均码率 ${from.bitrateKbps || '自动'} → ${to.bitrateKbps || '自动'} kbps`,
    () => {
      exporter.bitrateKbps = next;
      exporter.rateControl = 'bitrate';
      invalidateEstimate();
    },
  );
}
