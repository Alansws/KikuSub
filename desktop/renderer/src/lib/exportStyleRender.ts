/**
 * 导出监看区的 1:1 字幕样式换算（清单 §4.2 / D3 / Wave 4 W4-5）。
 *
 * 从 `ExportMonitor.svelte` 的模板字符串里抽出来的纯函数：把后端
 * `core/video_export.py::style_metrics()` 的同一套公式搬到浏览器，让「监看画面上的
 * 那一行字」和「烧进成片的那一行字」在字体、字重、字号比例、描边、阴影、边距、
 * 双语副行比例上完全一致——不再靠写死的 `clamp(13px, 2.2vw, 19px)` 猜。
 *
 * **字体栈优先用后端下发的 `css_stack`**（`GET /api/export/styles`）：后端烧录走
 * 逐字回退链（`core/fonts.py::FontFamily.fallback_keys`），前端只有用**同一条链**
 * 才谈得上 1:1——否则「日式放送」在监看里是浏览器自动回退，成片里却是回退链选中的
 * 另一款字体，两边字宽不一样。下面的 `FONT_FAMILY_CSS` 只作离线兜底。
 *
 * 为什么不在后端算：监看是 60fps 的实时叠层，每改一次滑杆都要即时反映；
 * 常量与公式保持同步即可，不需要网络往返。改后端常量时**必须同步这里**，
 * `desktop/test/exportStyleRender.test.mjs` 会比对两边的数字。
 */

import type { SubtitleStylePayload } from './api';

/** 与 `core/video_export.py` 的 `FONT_BASE_RATIO` 完全一致。 */
export const FONT_BASE_RATIO = 0.054;
/** 与 `OUTLINE_RATIO` 一致。 */
export const OUTLINE_RATIO = 0.085;
/** 与 `SHADOW_RATIO` 一致。 */
export const SHADOW_RATIO = 0.05;
/** 与 `GLOW_SPREAD_RATIO` 一致。 */
export const GLOW_SPREAD_RATIO = 0.11;
/** 与 `GLOW_BLUR_RATIO` 一致。 */
export const GLOW_BLUR_RATIO = 0.115;

/**
 * 离线兜底的「后端字体 key → CSS 字体族」。
 *
 * 只是没有后端响应时的退化路径：真源是 `core/fonts.py` 的 `FONT_FAMILIES`
 * （含回退链），后端把整条栈放在 `css_stack` 里下发。
 */
export const FONT_FAMILY_CSS: Record<string, string> = {
  pingfang: '"PingFang SC"',
  lantinghei: '"Lantinghei SC"',
  hiragino: '"Hiragino Sans GB"',
  heiti: '"Heiti SC"',
  yuanti: '"Yuanti SC"',
  songti: '"Songti SC"',
  'biz-ud': '"BIZ UDGothic"',
  'tsukushi-maru': '"Tsukushi B Round Gothic"',
  'hiragino-jp': '"Hiragino Sans"',
  'hiragino-mincho': '"Hiragino Mincho ProN"',
  yumincho: '"YuMincho"',
  // 全字符兜底（不进下拉，但双语副行/意外字体 key 可能指到这里）。
  symbol: '"Arial Unicode MS"',
};

/** 后端 `WEIGHTS` → CSS font-weight。 */
export const FONT_WEIGHT_CSS: Record<string, number> = {
  regular: 400,
  medium: 500,
  bold: 700,
};

/** 后端 `/api/export/styles` 下发的字体数据（可选：没有时退回静态表）。 */
export interface CaptionFonts {
  /** font key → 完整 CSS 字体栈。 */
  stacks?: Record<string, string>;
  /** 主字体 key → `secondary_font: "auto"` 时配对到的副行字体 key。 */
  secondaryAuto?: Record<string, string>;
}

export interface CaptionLayout {
  /** 字号（CSS px，对应画框里的实际渲染尺寸）。 */
  fontPx: number;
  fontWeight: number;
  fontFamily: string;
  /** 双语副行（原文）的字体栈：与主行解耦（Wave 4 / W4-3）。 */
  secondaryFamily: string;
  /** 描边宽度（px）。用 `paint-order: stroke fill` 让描边往外长，不内侵字形。 */
  outlinePx: number;
  /** 阴影 CSS。 */
  textShadow: string;
  /** 双语副行（原文）相对主行的比例与颜色。 */
  secondaryScale: number;
  secondaryFill: string;
  /** 距画框上/下的边距（百分比字符串，直接给 CSS）。 */
  position: 'top' | 'bottom';
  margin: string;
  color: string;
  outlineColor: string;
}

/** 字体 key → CSS 字体栈：后端 `css_stack` 优先，离线时用本地静态表。 */
export function fontStack(key: string, fonts?: CaptionFonts): string {
  const fromBackend = fonts?.stacks?.[key];
  if (fromBackend) return fromBackend;
  const local = FONT_FAMILY_CSS[key];
  return local ? `${local}, var(--font-cue)` : `${FONT_FAMILY_CSS.pingfang}, var(--font-cue)`;
}

/** 双语副行实际用的字体 key：手动指定优先，`auto` 走后端下发的配对表。 */
export function secondaryFontKey(style: SubtitleStylePayload, fonts?: CaptionFonts): string {
  const requested = String(style.secondary_font ?? '').trim();
  if (requested && requested !== 'auto') return requested;
  return fonts?.secondaryAuto?.[style.font] ?? style.font;
}

/**
 * 画框尺寸 + 样式 → 叠层实际使用的排版参数。
 *
 * `boxW / boxH` 是 `.canvas-box` 的**实际展示**尺寸（由 `ResizeObserver` 测），
 * 不是成片分辨率：监看画面经常被缩放，字号必须跟着画框走才不会一眼假。
 */
export function captionLayout(
  style: SubtitleStylePayload,
  boxW: number,
  boxH: number,
  fonts?: CaptionFonts,
): CaptionLayout {
  const w = Math.max(1, boxW || 1);
  const h = Math.max(1, boxH || 1);
  // 与后端同口径：竖屏按短边算字号，避免按 1920 高度放大 1.8 倍。
  const refH = h > w ? w : h;
  const fontPx = clamp(Math.round(refH * FONT_BASE_RATIO * (style.size || 1)), 8, 240);
  const outlinePx = Math.max(0, Math.round(fontPx * OUTLINE_RATIO * (style.outline ?? 1) * 10) / 10);
  const shadowPx = style.shadow ? Math.max(1, Math.round(fontPx * SHADOW_RATIO)) : 0;
  const shadowBlur = style.shadow ? Math.max(1, Math.round(fontPx * 0.045)) : 0;
  const shadows: string[] = [];
  if (style.glow && (style.glow_radius ?? 1) > 0) {
    const glowRadius = clamp(style.glow_radius ?? 1, 0, 2.4);
    const glowBlur = Math.max(1, Math.round(fontPx * GLOW_BLUR_RATIO * glowRadius));
    const glowColor = style.glow_color || '#CC22C8';
    shadows.push(`0 0 ${glowBlur}px ${glowColor}`, `0 0 ${Math.round(glowBlur * 1.8)}px ${glowColor}`);
  }
  if (style.shadow) {
    shadows.push(`0 ${shadowPx}px ${shadowBlur}px rgba(0, 0, 0, 0.85)`);
  }
  return {
    fontPx,
    fontWeight: FONT_WEIGHT_CSS[style.weight] ?? 700,
    fontFamily: fontStack(style.font, fonts),
    secondaryFamily: fontStack(secondaryFontKey(style, fonts), fonts),
    outlinePx,
    textShadow: shadows.length > 0 ? shadows.join(', ') : 'none',
    secondaryScale: clamp(style.secondary_scale ?? 0.78, 0.55, 1.1),
    secondaryFill: style.secondary_fill || '#E6E6E6',
    position: style.position === 'top' ? 'top' : 'bottom',
    margin: `${style.margin ?? 4.5}%`,
    color: style.fill || '#FFFFFF',
    outlineColor: style.outline_color || '#000000',
  };
}

/** 把排版参数拼成内联 style 字符串（Svelte 模板里直接 `style={...}`）。 */
export function captionStyleVars(layout: CaptionLayout): string {
  const parts = [
    `font-family:${layout.fontFamily}`,
    `font-size:${layout.fontPx}px`,
    `font-weight:${layout.fontWeight}`,
    `color:${layout.color}`,
    `text-shadow:${layout.textShadow}`,
    `--caption-secondary-scale:${layout.secondaryScale}`,
    `--caption-secondary-fill:${layout.secondaryFill}`,
    `--caption-secondary-family:${layout.secondaryFamily}`,
  ];
  if (layout.outlinePx > 0) {
    parts.push(`-webkit-text-stroke:${layout.outlinePx}px ${layout.outlineColor}`);
    parts.push('paint-order:stroke fill');
  } else {
    parts.push('-webkit-text-stroke:0');
  }
  if (layout.position === 'top') {
    parts.push(`top:${layout.margin}`, 'bottom:auto');
  } else {
    parts.push(`bottom:${layout.margin}`, 'top:auto');
  }
  return parts.join(';');
}

function clamp(value: number, lo: number, hi: number): number {
  return Math.max(lo, Math.min(hi, Number.isFinite(value) ? value : lo));
}

function sameNumber(a: number, b: number): boolean {
  return Math.abs(a - b) < 0.005;
}

/** 比对当前样式与预设样式是否一致（glow 关闭时不因默认颜色/强度差异导致预设失配）。 */
export function styleMatches(a: SubtitleStylePayload, b: SubtitleStylePayload): boolean {
  const glowA = Boolean(a.glow);
  const glowB = Boolean(b.glow);
  if (glowA !== glowB) return false;
  if (glowB) {
    if ((a.glow_color ?? '#CC22C8').toUpperCase() !== (b.glow_color ?? '#CC22C8').toUpperCase()) {
      return false;
    }
    if (!sameNumber(a.glow_radius ?? 1, b.glow_radius ?? 1)) return false;
  }
  return (
    a.font === b.font &&
    a.weight === b.weight &&
    sameNumber(a.size, b.size) &&
    sameNumber(a.outline, b.outline) &&
    a.shadow === b.shadow &&
    a.position === b.position &&
    sameNumber(a.margin, b.margin) &&
    a.fill.toUpperCase() === b.fill.toUpperCase() &&
    a.outline_color.toUpperCase() === b.outline_color.toUpperCase()
  );
}
