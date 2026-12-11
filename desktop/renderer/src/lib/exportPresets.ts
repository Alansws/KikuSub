/**
 * 感知画质档位的**单一真源**（Wave 5）。
 *
 * 五个档位 `compact / standard / high / near_lossless / archive` 是后端
 * `core/export_codec.py::QUALITY_TIERS` 的同名镜像：档位只负责「说人话」，
 * 真正换算成 x264/x265 的 CRF 与 VideoToolbox 的 `-q:v` 永远在服务端做，
 * 前端不复制那套刻度（否则两边一漂移，界面显示的引擎值与成片就对不上）。
 *
 * 为什么单独成文件：`exportHelpers.ts` 依赖 `./clipRange`（Node 解析不了无扩展名
 * 的相对导入），而档位归一化要被 `node --test` 直接覆盖，所以放在这个零依赖模块里。
 * 旧档位 key（`small / balanced / high / ultra`）在这里平滑映射——历史快照、
 * 旧桌面端与 CLI 都还会发它们。
 */

import type { ExportPreset } from './api';

export const VALID_PRESETS = ['compact', 'standard', 'high', 'near_lossless', 'archive'] as const;

/**
 * 旧档位 → 新档位。四个旧档位的实测画质刚好落在四档上，不是近似猜测：
 * `small 78 ≈ RF 23.7`（compact 24）、`balanced 84 ≈ RF 21.6`（standard 21.5）、
 * `high 90 = RF 19.5`（high）、`ultra 96 ≈ RF 17.4`（near_lossless 17.5）。
 */
export const LEGACY_PRESETS: Record<string, ExportPreset> = {
  small: 'compact',
  balanced: 'standard',
  high: 'high',
  ultra: 'near_lossless',
};

/** 把任意来源的档位 key 归一成 5 档之一；未知值退回标准均衡。 */
export function normalizeExportPreset(raw: unknown): ExportPreset {
  const key = String(raw ?? '').trim();
  if ((VALID_PRESETS as readonly string[]).includes(key)) return key as ExportPreset;
  return LEGACY_PRESETS[key] ?? 'standard';
}

/** 档位在滑杆上的锚点（与后端 `QUALITY_TIERS[*].quality` 一致，只用于显示与命中断言）。 */
export const PRESET_QUALITY: Record<ExportPreset, number> = {
  compact: 12,
  standard: 38,
  high: 58,
  near_lossless: 79,
  archive: 95,
};
