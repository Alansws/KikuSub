/**
 * 码控相关的导出设置动作（画质优先 / 码率优先 / 快捷档 / 平均码率）。
 *
 * 为什么单独成文件：`store.svelte.ts` 已经贴着大文件预算（红线 #11，只许变短），
 * 而这一组动作全是「改两个字段 + 记一步历史」的薄包装，没有状态。
 * 依赖方向：组件 → 本文件 → store（`editExportUi` / `exporter`）。
 */

import type { ExportCodec, ExportEncoderEngine, ExportPerformance } from './api';
import type { ExportUiState } from './exportHelpers';
import {
  exportCodecLabel,
  exportEncoderEngineLabel,
  exportPerformanceLabel,
  exportQualityLabel,
  exportRateControlLabel,
} from './exportLabels';
import { invalidateEstimate } from './estimateState.svelte';
import { editExportUi, exporter } from './store.svelte';

/**
 * 感知档位：紧凑分享 / 标准均衡 / 高清细节 / 视觉无损 / 母版收藏。
 *
 * 点它写的是**画质值**，不再是码率倍率（档位 → 12 / 38 / 58 / 79 / 95，见
 * `core/export_codec.py` 的 QUALITY_TIERS）。真正换算成 RF / VT CQ 的永远在服务端。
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

/**
 * 画质滑杆（安全带 1–100，高 = 好）。连续拖动会在 1.2 秒内合并成一步历史。
 *
 * `0` 只为兼容旧客户端的持久化值：夹到 1，绝不允许出现「RF 51 的马赛克档」。
 */
export function setExportQuality(quality: number) {
  const next = Math.min(100, Math.max(1, Math.round(quality)));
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

/** 按原片码率的相对快捷档（0.7× / 1.0× / 1.25×）：一键把 ABR 拉回安全带。 */
export function setExportBitrateRatio(ratio: number, sourceBitrate: number) {
  if (!sourceBitrate || sourceBitrate <= 0) return;
  setExportBitrate(Math.round((sourceBitrate * ratio) / 1000));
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

// ---- 编码格式 / 性能档位 / 编码引擎 --------------------------------------------
//
// 这三个动作与码控同族（都改「编码器怎么跑」），从 `store.svelte.ts` 搬来这里，
// 让那个文件守住大文件预算。store 仍再导出它们，组件不用改 import。

export function setExportCodec(codec: ExportCodec) {
  editExportUi(
    'codec',
    (from, to) => `视频编码 ${exportCodecLabel(from.codec)} → ${exportCodecLabel(to.codec)}`,
    () => {
      exporter.codec = codec;
      invalidateEstimate();
    },
  );
}

export function setExportPerformance(performance: ExportPerformance) {
  editExportUi(
    'performance',
    (from, to) =>
      `CPU 占用 ${exportPerformanceLabel(from.performance)} → ${exportPerformanceLabel(to.performance)}`,
    () => {
      exporter.performance = performance;
    },
  );
}

export function setExportEngine(engine: ExportEncoderEngine) {
  editExportUi(
    'engine',
    (from, to) =>
      `编码引擎 ${exportEncoderEngineLabel(from.engine)} → ${exportEncoderEngineLabel(to.engine)}`,
    () => {
      exporter.engine = engine;
      invalidateEstimate();
    },
  );
}
