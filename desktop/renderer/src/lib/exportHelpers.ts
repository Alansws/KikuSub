/**
 * 成片导出的纯计算与文案辅助（无 runes / 无 DOM 依赖）。
 *
 * 从 `store.svelte.ts` 拆出，守住大文件预算（红线 #11），同时方便 `node --test` 单测覆盖。
 */

import type {
  ExportAspect,
  ExportCodec,
  ExportColorSpace,
  ExportEncoderEngine,
  ExportFitMode,
  ExportJobPayload,
  ExportPerformance,
  ExportPreset,
  ExportRateControl,
  ExportStyleOptions,
  SubtitleStylePayload,
} from './api';
import { normalizeClip, type ClipScope } from './clipRange';
import { LEGACY_PRESETS, normalizeExportPreset, VALID_PRESETS } from './exportPresets.ts';

// 旧名继续从这里导出：面板与历史恢复都只 import 这一处。
export { LEGACY_PRESETS, normalizeExportPreset, VALID_PRESETS };

export interface ExportUiState {
  mode: 'burn' | 'soft' | 'copy';
  track: 'source' | 'target' | 'both' | 'none';
  lang: string;
  resolution: 'source' | '2160p' | '1440p' | '1080p' | '720p' | '480p';
  preset: ExportPreset;
  /** 码控两态：quality = 恒定质量；bitrate = 平均码率。 */
  rateControl: ExportRateControl;
  /** 统一画质刻度 0–100（高 = 好）。 */
  quality: number;
  /** 平均码率（kbps）；0 = 按档位阶梯自动。 */
  bitrateKbps: number;
  /** 编码引擎策略（auto = 智能推荐；hardware = 强制硬编；software = 强制软编）。 */
  engine: ExportEncoderEngine;
  aspect: ExportAspect;
  fitMode: ExportFitMode;
  codec: ExportCodec;
  colorSpace: ExportColorSpace;
  performance: ExportPerformance;
  exportSrt: boolean;
  writeChapters: boolean;
  includeChapterPoints: boolean;
  splitByChapter: boolean;
  /** 输出文件名（E5）；空 = 默认模板。 */
  outputName: string;
  /** 文件名模板（`{stem}` / `{res}` …）；空 = 默认模板。 */
  nameTemplate: string;
  /** 帧率策略（E8）：source / cap_30 / cap_24 / 30 / 60。 */
  fpsMode: string;
  /** 固定帧率（E8）。 */
  cfr: boolean;
  /** 容器（E9）：auto / mp4 / mkv。 */
  container: string;
  /** 音轨（E9）：auto / all / none / 流序号。 */
  audioTrack: string;
  /** 音频编码（E9）：auto / aac192 / aac128 / none。 */
  audioCodec: string;
  outDir: string;
  style: SubtitleStylePayload;
  clip: ClipScope;
}

export const VALID_MODES = ['burn', 'soft', 'copy'] as const;
export const VALID_TRACKS = ['source', 'target', 'both', 'none'] as const;
export const VALID_RESOLUTIONS = ['source', '2160p', '1440p', '1080p', '720p', '480p'] as const;
export const VALID_RATE_CONTROLS = ['quality', 'bitrate'] as const;
export const VALID_ASPECTS = ['source', '9:16', '16:9', '3:4', '4:5', '1:1'] as const;
export const VALID_FIT_MODES = ['cover', 'blur', 'pad'] as const;
export const VALID_CODECS = ['h264', 'hevc'] as const;
export const VALID_COLOR_SPACES = ['auto', 'bt709', 'keep'] as const;
export const VALID_PERFORMANCES = ['quiet', 'balanced', 'max'] as const;
export const VALID_ENCODER_ENGINES = ['auto', 'hardware', 'software'] as const;

export function exportUiStatesEqual(a: ExportUiState, b: ExportUiState): boolean {
  return JSON.stringify(a) === JSON.stringify(b);
}

export function sameStyleValue(a: unknown, b: unknown): boolean {
  if (typeof a === 'number' && typeof b === 'number') return Math.abs(a - b) < 0.0005;
  return a === b;
}

export function exportStylePresetLabel(preset: string, styles: ExportStyleOptions | null): string {
  return styles?.presets.find((item) => item.key === preset)?.label ?? preset;
}

function styleFontLabel(font: string, styles: ExportStyleOptions | null): string {
  return styles?.fonts.find((item) => item.key === font)?.label ?? font;
}

/** 副行字体：`auto` 显示成「自动匹配」，不把内部哨兵值暴露给用户。 */
function styleSecondaryFontLabel(font: string | undefined, styles: ExportStyleOptions | null): string {
  if (!font || font === 'auto') return '自动匹配';
  return styleFontLabel(font, styles);
}

function styleWeightLabel(weight: string, styles: ExportStyleOptions | null): string {
  return (
    styles?.weights.find((item) => item.key === weight)?.label ??
    ({ regular: '常规', medium: '中等', bold: '粗体' } as Record<string, string>)[weight] ??
    weight
  );
}

function stylePositionLabel(position: string): string {
  return position === 'top' ? '顶部' : '底部';
}

/** 一次改动可能同时动多个样式字段（恢复默认 / 套预设），逐个翻成可读历史说明。 */
export function describeStyleChange(
  from: SubtitleStylePayload,
  to: SubtitleStylePayload,
  keys: (keyof SubtitleStylePayload)[],
  styles: ExportStyleOptions | null,
): string {
  const parts: string[] = [];
  for (const key of keys) {
    if (sameStyleValue(from[key], to[key])) continue;
    switch (key) {
      case 'font':
        parts.push(`字体 ${styleFontLabel(from.font, styles)} → ${styleFontLabel(to.font, styles)}`);
        break;
      case 'weight':
        parts.push(`字重 ${styleWeightLabel(from.weight, styles)} → ${styleWeightLabel(to.weight, styles)}`);
        break;
      case 'size':
        parts.push(`字号 ${Math.round(from.size * 100)}% → ${Math.round(to.size * 100)}%`);
        break;
      case 'outline':
        parts.push(`描边 ${Math.round(from.outline * 100)}% → ${Math.round(to.outline * 100)}%`);
        break;
      case 'margin':
        parts.push(`边距 ${from.margin.toFixed(1)}% → ${to.margin.toFixed(1)}%`);
        break;
      case 'shadow':
        parts.push(`阴影 ${from.shadow ? '开' : '关'} → ${to.shadow ? '开' : '关'}`);
        break;
      case 'position':
        parts.push(`位置 ${stylePositionLabel(from.position)} → ${stylePositionLabel(to.position)}`);
        break;
      case 'fill':
        parts.push(`文字色 ${from.fill} → ${to.fill}`);
        break;
      case 'outline_color':
        parts.push(`描边色 ${from.outline_color} → ${to.outline_color}`);
        break;
      case 'secondary_scale':
        parts.push(
          `原文比例 ${Math.round((from.secondary_scale ?? 0.78) * 100)}% → ${Math.round((to.secondary_scale ?? 0.78) * 100)}%`,
        );
        break;
      case 'secondary_fill':
        parts.push(`原文色 ${from.secondary_fill ?? '#E6E6E6'} → ${to.secondary_fill ?? '#E6E6E6'}`);
        break;
      case 'secondary_font':
        parts.push(
          `原文字体 ${styleSecondaryFontLabel(from.secondary_font, styles)} → ${styleSecondaryFontLabel(to.secondary_font, styles)}`,
        );
        break;
      case 'glow':
        parts.push(`外发光 ${from.glow ? '开' : '关'} → ${to.glow ? '开' : '关'}`);
        break;
      case 'glow_color':
        parts.push(`发光色 ${from.glow_color ?? '#CC22C8'} → ${to.glow_color ?? '#CC22C8'}`);
        break;
      case 'glow_radius':
        parts.push(
          `发光强度 ${Math.round((from.glow_radius ?? 1) * 100)}% → ${Math.round((to.glow_radius ?? 1) * 100)}%`,
        );
        break;
      case 'preset':
        parts.push('自定义样式');
        break;
    }
  }
  return parts.length ? parts.join('、') : '调整字幕样式';
}

/**
 * 结合目标成片宽高（或源片宽高 + 画幅比例），计算样式预览接口要请求的 PNG 尺寸。
 * 保持长边约 960–1280px，横屏 16:9 → 1280×720，竖屏 9:16 → 540×960，所见即所得。
 */
export function previewCanvasSize(
  planWidth: number,
  planHeight: number,
  sourceWidth = 1280,
  sourceHeight = 720,
  aspect: ExportAspect = 'source',
): { width: number; height: number } {
  let w = planWidth > 0 && planHeight > 0 ? planWidth : sourceWidth;
  let h = planWidth > 0 && planHeight > 0 ? planHeight : sourceHeight;
  if (!(planWidth > 0 && planHeight > 0) && aspect !== 'source') {
    const map: Record<string, [number, number]> = {
      '9:16': [9, 16],
      '16:9': [16, 9],
      '3:4': [3, 4],
      '4:5': [4, 5],
      '1:1': [1, 1],
    };
    const pair = map[aspect];
    if (pair) {
      w = pair[0] * 100;
      h = pair[1] * 100;
    }
  }
  if (w <= 0 || h <= 0) return { width: 1280, height: 720 };
  const ratio = w / h;
  const maxLong = ratio < 1 ? 960 : 1280;
  let outW: number;
  let outH: number;
  if (ratio >= 1) {
    outW = maxLong;
    outH = Math.round(maxLong / ratio);
  } else {
    outH = maxLong;
    outW = Math.round(maxLong * ratio);
  }
  outW = Math.max(240, Math.min(1920, Math.floor(outW / 2) * 2));
  outH = Math.max(240, Math.min(1920, Math.floor(outH / 2) * 2));
  return { width: outW, height: outH };
}

/** 计算给定画幅（或源尺寸）的数值宽高比，用于监看画框精确塑形。 */
export function targetAspectRatio(
  aspect: ExportAspect,
  srcW: number,
  srcH: number,
  planW = 0,
  planH = 0,
): number {
  if (planW > 0 && planH > 0) return planW / planH;
  const map: Record<string, number> = {
    '9:16': 9 / 16,
    '16:9': 16 / 9,
    '3:4': 3 / 4,
    '4:5': 4 / 5,
    '1:1': 1,
  };
  if (aspect !== 'source' && map[aspect]) return map[aspect];
  if (srcW > 0 && srcH > 0) return srcW / srcH;
  return 16 / 9;
}

/** 把服务端回放的导出面板快照安全合并到本地状态对象（纯赋值逻辑）。 */
export function patchExportFromServer(
  target: ExportUiState,
  raw: Record<string, any> | null | undefined,
  duration = 0,
): boolean {
  if (!raw || typeof raw !== 'object') return false;
  if ((VALID_MODES as readonly string[]).includes(raw.mode)) target.mode = raw.mode;
  if ((VALID_TRACKS as readonly string[]).includes(raw.track)) target.track = raw.track;
  if (typeof raw.lang === 'string' && raw.lang) target.lang = raw.lang;
  if ((VALID_RESOLUTIONS as readonly string[]).includes(raw.resolution)) target.resolution = raw.resolution;
  if (raw.preset !== undefined) target.preset = normalizeExportPreset(raw.preset);
  if ((VALID_RATE_CONTROLS as readonly string[]).includes(raw.rateControl)) {
    target.rateControl = raw.rateControl;
  }
  if (typeof raw.quality === 'number' && Number.isFinite(raw.quality)) {
    target.quality = Math.min(100, Math.max(0, raw.quality));
  }
  if (typeof raw.bitrateKbps === 'number' && Number.isFinite(raw.bitrateKbps)) {
    target.bitrateKbps = Math.max(0, Math.round(raw.bitrateKbps));
  }
  if ((VALID_ASPECTS as readonly string[]).includes(raw.aspect)) target.aspect = raw.aspect;
  if ((VALID_FIT_MODES as readonly string[]).includes(raw.fitMode)) target.fitMode = raw.fitMode;
  if ((VALID_CODECS as readonly string[]).includes(raw.codec)) target.codec = raw.codec;
  if ((VALID_COLOR_SPACES as readonly string[]).includes(raw.colorSpace)) target.colorSpace = raw.colorSpace;
  if ((VALID_PERFORMANCES as readonly string[]).includes(raw.performance)) target.performance = raw.performance;
  if ((VALID_ENCODER_ENGINES as readonly string[]).includes(raw.engine)) target.engine = raw.engine;
  if (typeof raw.exportSrt === 'boolean') target.exportSrt = raw.exportSrt;
  if (typeof raw.writeChapters === 'boolean') target.writeChapters = raw.writeChapters;
  if (typeof raw.includeChapterPoints === 'boolean') target.includeChapterPoints = raw.includeChapterPoints;
  if (typeof raw.splitByChapter === 'boolean') target.splitByChapter = raw.splitByChapter;
  if (typeof raw.outDir === 'string') target.outDir = raw.outDir;
  if (typeof raw.nameTemplate === 'string') target.nameTemplate = raw.nameTemplate;
  if (raw.style && typeof raw.style === 'object') target.style = { ...target.style, ...raw.style };
  if (raw.clip && typeof raw.clip === 'object') {
    target.clip = normalizeClip({ ...target.clip, ...raw.clip }, duration);
  }
  return true;
}

/** 构造 `/api/export/plan` 与 `/api/export` 共用的请求体。 */
export function buildExportJobPayload(mediaId: string, state: ExportUiState): ExportJobPayload {
  return {
    media_id: mediaId,
    mode: state.mode,
    track: state.track,
    lang: state.track === 'source' || state.track === 'none' ? '' : state.lang,
    resolution: state.resolution,
    preset: state.preset,
    rate_control: state.rateControl,
    quality: state.quality,
    bitrate_kbps: state.bitrateKbps,
    aspect: state.aspect,
    fit_mode: state.fitMode,
    codec: state.codec,
    encoder_engine: state.engine,
    color_space: state.colorSpace,
    performance: state.performance,
    export_srt: state.track === 'none' ? false : state.exportSrt,
    write_chapters: state.writeChapters,
    include_chapter_points: state.includeChapterPoints,
    split_by_chapter: state.splitByChapter,
    clip_start: state.clip.start,
    clip_end: state.clip.end,
    clip_label: state.clip.label,
    segments: state.clip.segments?.map((segment) => ({
      start: segment.start,
      end: segment.end,
      label: segment.label,
      chapter_id: segment.chapterId,
    })),
    out_dir: state.outDir,
    output_name: state.outputName,
    name_template: state.nameTemplate,
    fps_mode: state.fpsMode,
    cfr: state.cfr,
    container: state.container,
    audio_track: state.audioTrack,
    audio_codec: state.audioCodec,
    style: state.style,
  };
}
