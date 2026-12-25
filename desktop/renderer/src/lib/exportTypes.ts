/**
 * 导出域（烧录样式 / 字幕导出 / 成片导出）的请求体形状。
 *
 * 2026-12 从 `api.ts` 抽出来（红线 11：`api.ts` 已贴死大文件预算，只许变短）。
 * `api.ts` 原样再导出，所有旧的 `import { SubtitleStylePayload } from './api'` 不用改。
 */

/** 烧录硬字幕的样式（只对 mode='burn' 生效）。 */
export interface SubtitleStylePayload {
  preset: string;
  font: string;
  weight: 'regular' | 'medium' | 'bold';
  size: number;
  outline: number;
  shadow: boolean;
  position: 'bottom' | 'top';
  margin: number;
  fill: string;
  outline_color: string;
  secondary_scale?: number;
  secondary_fill?: string;
  /** 双语副行（日文原文）字体；`auto` = 按主字体风格自动配对日文字体。 */
  secondary_font?: string;
  glow?: boolean;
  glow_color?: string;
  glow_radius?: number;
}

export interface ExportStylePreset {
  key: string;
  label: string;
  hint: string;
  style: SubtitleStylePayload;
}

export interface ExportFontOption {
  key: string;
  label: string;
  hint: string;
  available: boolean;
  /** 下拉分组：`full` 内置中日全覆盖 / `japanese` 内置日式风格 / `user` 本机字体。 */
  group: 'full' | 'japanese' | 'user';
  group_label: string;
  /** `builtin` | `user`（用户自己装的字体）。 */
  source: string;
  /** 与后端回退链完全一致的 CSS 字体栈（监看 1:1 靠它）。 */
  css_stack: string;
  /** 覆盖标签，如「中日全覆盖」「日语风格 · 中文自动补全」「本机字体」。 */
  coverage: string;
  /** 缺字自动回退的目标链（人话），例如「缺字自动补全：日文冬青黑 → 全字符兜底」。 */
  fallback_label: string;
  script_tags: string[];
  weights: { key: string; label: string }[];
}

export interface ExportStyleOptions {
  presets: ExportStylePreset[];
  fonts: ExportFontOption[];
  /** 主字体 → `secondary_font: "auto"` 时配对到的副行字体。 */
  secondary_auto: Record<string, string>;
  default: SubtitleStylePayload;
  weights: { key: string; label: string }[];
  ranges: {
    size: [number, number];
    outline: [number, number];
    margin: [number, number];
    secondary_scale?: [number, number];
    glow_radius?: [number, number];
  };
  fonts_ok: boolean;
  font_error: string;
}

/** 独立字幕导出的选项（成片导出与字幕导出共用同一套片段/多段口径）。 */
export interface CueExportOptions {
  track?: 'source' | 'target' | 'both';
  lang?: string;
  clipStart?: number;
  clipEnd?: number;
  clipLabel?: string;
  /** 多选章节：多段窗口（服务端按累计偏移重排）。 */
  segments?: { start: number; end: number; label?: string; chapterId?: string }[];
  /** 片段导出时保留原片绝对时间轴（不归零）。 */
  keepAbsolute?: boolean;
  style?: SubtitleStylePayload;
  /** 用户在导出页底部 Dock 临时指定的导出目录；空则跟随全局设置。 */
  outDir?: string;
}
