/**
 * 导出面板的文案标签（纯函数，无状态）。
 *
 * 从 `store.svelte.ts` 拆出来：`editExportUi` 的历史步骤说明要拼这些标签，
 * 而它们只是「key → 人话」的映射。拆走后 store 不再为每次新增档位变长。
 */
import { normalizeExportPreset } from './exportPresets.ts';

export function shortPath(path: string): string {
  if (!path) return '—';
  const parts = path.split('/').filter(Boolean);
  return parts.length ? parts[parts.length - 1] : path;
}

export function exportModeLabel(mode: string): string {
  return (
    ({ burn: '烧录硬字幕', soft: '软字幕 MP4', copy: '仅封装' } as Record<string, string>)[mode] ?? mode
  );
}

export function exportTrackLabel(track: string): string {
  return (
    ({ source: '原文', target: '译文', both: '双语', none: '无字幕' } as Record<string, string>)[
      track
    ] ?? track
  );
}

/**
 * 形式选项卡里那一行「代价」短句（2026-12-10）。
 *
 * 后端的 `hint` 是一整句（`字幕画进画面，任何播放器都能看；需要重新编码。`），
 * 塞进 348px 检查器的卡片里必然折成两行、末行只剩「编码。」两个孤字。
 * 所以卡片只显示**三个短语**，完整句子留给 `title` 与 `ⓘ`。
 * 事实来源仍是后端 `server/routes_export.py::export_options`，这里只做压缩。
 */
export function exportModeHint(mode: string): string {
  return (
    ({
      burn: '画进画面 · 需重编码',
      soft: '可开关 · 仍需编码',
      copy: '不重编码 · 几秒出片',
    } as Record<string, string>)[mode] ?? ''
  );
}

export function exportResolutionLabel(resolution: string): string {
  return ({ source: '原始', '2160p': '4K', '1440p': '2K' } as Record<string, string>)[resolution] ?? resolution;
}

/**
 * 画质档位标签：`标准均衡` / `紧凑分享`（Wave 5 的 5 档感知档位）。
 *
 * 旧 key（`small / balanced / high / ultra`）先归一再取标签——历史快照里存的是旧名字，
 * 但用户看到的应该始终是新档位的人话。找不到档位时退回「画质 N」的旧口径。
 */
export function exportQualityLabel(
  preset: string,
  presets: { key: string; label: string; quality?: number }[] = [],
): string {
  const key = normalizeExportPreset(preset);
  const hit = presets.find((item) => item.key === key);
  if (hit) return hit.label;
  const fallback: Record<string, number> = {
    compact: 12,
    standard: 38,
    high: 58,
    near_lossless: 79,
    archive: 95,
  };
  return fallback[key] ? `画质 ${fallback[key]}` : preset;
}

/** 编码引擎标签：`智能自动` / `硬件加速` / `软件精压`。 */
export function exportEncoderEngineLabel(engine: string): string {
  return (
    ({ auto: '智能自动', hardware: '硬件加速', software: '软件精压' } as Record<string, string>)[
      engine
    ] ?? engine
  );
}

/** 码控标签：`画质优先` / `码率优先`。 */
export function exportRateControlLabel(rateControl: string): string {
  return ({ quality: '画质优先', bitrate: '码率优先' } as Record<string, string>)[rateControl] ?? rateControl;
}

export function exportAspectLabel(aspect: string): string {
  return (
    ({
      source: '原比例',
      '9:16': '9:16 竖屏',
      '16:9': '16:9 横屏',
      '3:4': '3:4 竖图',
      '4:5': '4:5 竖屏',
      '1:1': '1:1 方形',
    } as Record<string, string>)[aspect] ?? aspect
  );
}

export function exportFitModeLabel(fitMode: string): string {
  return (
    ({ cover: '居中裁切', blur: '模糊背景', pad: '黑边保留' } as Record<string, string>)[fitMode] ?? fitMode
  );
}

export function exportCodecLabel(codec: string): string {
  return ({ h264: 'H.264', hevc: 'H.265 (HEVC)' } as Record<string, string>)[codec] ?? codec;
}

export function exportColorSpaceLabel(colorSpace: string): string {
  return (
    ({
      auto: '自动（HDR 转 Rec.709）',
      bt709: '转 Rec.709 (SDR)',
      keep: '保持原色彩',
    } as Record<string, string>)[colorSpace] ?? colorSpace
  );
}

export function exportPerformanceLabel(perf: string): string {
  return (
    ({ quiet: '后台流畅', balanced: '平衡', max: '性能拉满' } as Record<string, string>)[perf] ?? perf
  );
}

/**
 * 码率的「人话」标签（2026-12-13 · D4）。
 *
 * 静态封面的安全下限约 150 kbps，旧写法 `(kbps/1000).toFixed(1) + ' Mbps'` 会把它
 * 显示成「修正为 0.2 Mbps」——一个看着像 bug 的数字。低于 1000 kbps 一律按 kbps 显示。
 */
export function bitrateLabel(kbps: number): string {
  const value = Math.max(0, Math.round(Number(kbps) || 0));
  if (value <= 0) return '—';
  return value >= 1000 ? `${(value / 1000).toFixed(1)} Mbps` : `${value} kbps`;
}
