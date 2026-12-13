/**
 * 导出预设 ↔ 界面状态的映射（纯函数，`node --test` 直接覆盖）。
 *
 * 为什么需要一层映射：后端存的是 `snake_case` 的请求体字段（`fit_mode` /
 * `encoder_engine` / `rate_control`），界面用的是驼峰（`fitMode` / `engine` /
 * `rateControl`）。两边各自拼一份必然漂移——切了预设却漏掉一个字段，用户看到的是
 * 「预设没生效」而不是报错。
 *
 * 所以：**只在这一处**做双向映射，保存与套用都走它。
 */

import type { ExportPresetConfig } from './exportPresetsApi';

/** 导出面板的可预设字段（与 `exporter` 的同名字段一一对应）。 */
export interface ExportUiSnapshot {
  mode: 'burn' | 'soft' | 'copy';
  track: 'source' | 'target' | 'both';
  lang: string;
  resolution: string;
  preset: string;
  rateControl: 'quality' | 'bitrate';
  quality: number;
  bitrateKbps: number;
  engine: 'auto' | 'hardware' | 'software';
  aspect: string;
  fitMode: 'cover' | 'blur' | 'pad';
  codec: 'h264' | 'hevc';
  colorSpace: 'auto' | 'bt709' | 'keep';
  performance: 'quiet' | 'balanced' | 'max';
  exportSrt: boolean;
  writeChapters: boolean;
  splitByChapter: boolean;
  style?: Record<string, unknown>;
}

/** 后端字段名 → 界面字段名。 */
const BACKEND_TO_UI: Record<string, keyof ExportUiSnapshot> = {
  mode: 'mode',
  track: 'track',
  lang: 'lang',
  resolution: 'resolution',
  preset: 'preset',
  rate_control: 'rateControl',
  quality: 'quality',
  bitrate_kbps: 'bitrateKbps',
  encoder_engine: 'engine',
  aspect: 'aspect',
  fit_mode: 'fitMode',
  codec: 'codec',
  color_space: 'colorSpace',
  performance: 'performance',
  export_srt: 'exportSrt',
  write_chapters: 'writeChapters',
  split_by_chapter: 'splitByChapter',
  style: 'style',
};

/** 界面状态 → 一条预设配置（保存用）。 */
export function configFromUi(ui: ExportUiSnapshot): ExportPresetConfig {
  const config: ExportPresetConfig = {
    mode: ui.mode,
    track: ui.track,
    lang: ui.lang,
    resolution: ui.resolution as ExportPresetConfig['resolution'],
    rate_control: ui.rateControl,
    quality: ui.quality,
    bitrate_kbps: ui.bitrateKbps,
    encoder_engine: ui.engine,
    aspect: ui.aspect as ExportPresetConfig['aspect'],
    fit_mode: ui.fitMode,
    codec: ui.codec,
    color_space: ui.colorSpace,
    performance: ui.performance,
    export_srt: ui.exportSrt,
    write_chapters: ui.writeChapters,
    split_by_chapter: ui.splitByChapter,
  };
  // 只有非默认的画质档位才写进去：避免预设把「以后改默认档」也钉死。
  if (ui.preset && ui.preset !== 'standard') config.preset = ui.preset;
  if (ui.style) config.style = ui.style;
  return config;
}

/** 一条预设配置 → 可写回界面的补丁（套用用）。只含存在的键。 */
export function uiPatchFromConfig(config: ExportPresetConfig | null | undefined): Partial<ExportUiSnapshot> {
  const patch: Record<string, unknown> = {};
  if (!config) return patch as Partial<ExportUiSnapshot>;
  for (const [backend, uiKey] of Object.entries(BACKEND_TO_UI)) {
    const value = (config as Record<string, unknown>)[backend];
    if (value === undefined || value === null || value === '') continue;
    patch[uiKey] = value;
  }
  return patch as Partial<ExportUiSnapshot>;
}

const MODE_LABEL: Record<string, string> = {
  burn: '硬字幕',
  soft: '软字幕',
  copy: '仅封装',
};

const CODEC_LABEL: Record<string, string> = { h264: 'H.264', hevc: 'H.265' };

/** 预设摘要：`1080p · H.265 · 硬字幕 · 画质 42`（右栏一行读得下）。 */
export function presetSummary(config: ExportPresetConfig | null | undefined): string {
  if (!config) return '';
  const parts: string[] = [];
  const res = config.resolution === 'source' ? '原画' : String(config.resolution || '').replace('2160p', '4K').replace('1440p', '2K');
  if (res) parts.push(res);
  if (config.codec && config.mode !== 'copy') parts.push(CODEC_LABEL[config.codec] ?? config.codec);
  if (config.mode) parts.push(MODE_LABEL[config.mode] ?? config.mode);
  if (config.mode !== 'copy') {
    if (config.rate_control === 'bitrate' && config.bitrate_kbps) {
      parts.push(`${Math.round(config.bitrate_kbps / 1000)} Mbps`);
    } else if (typeof config.quality === 'number') {
      parts.push(`画质 ${Math.round(config.quality)}`);
    }
  }
  return parts.filter(Boolean).join(' · ');
}

/** 预设名与备注拼成的 `title`（悬停看全）。 */
export function presetTitle(preset: { name: string; note?: string; builtin?: boolean }): string {
  const head = preset.builtin ? `${preset.name}（出厂预设）` : preset.name;
  return preset.note ? `${head}\n${preset.note}` : head;
}
