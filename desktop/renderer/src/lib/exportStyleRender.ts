/**
 * 导出监看区的 1:1 字幕样式换算（清单 §4.2 / D3）。
 *
 * 从 `ExportMonitor.svelte` 的模板字符串里抽出来的纯函数：把后端
 * `core/video_export.py::style_metrics()` 的同一套公式搬到浏览器，让「监看画面上的
 * 那一行字」和「烧进成片的那一行字」在字体、字重、字号比例、描边、阴影、边距、
 * 双语副行比例上完全一致——不再靠写死的 `clamp(13px, 2.2vw, 19px)` 猜。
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

/** 后端字体 key → CSS font-family 栈。顺序与 `FONT_FAMILIES` 的键一致。 */
export const FONT_FAMILY_CSS: Record<string, string> = {
  pingfang: '"PingFang SC"',
  lantinghei: '"Lantinghei SC"',
  hiragino: '"Hiragino Sans GB"',
  heiti: '"Heiti SC"',
  yuanti: '"Yuanti SC"',
  songti: '"Songti SC"',
  'biz-ud': '"BIZ UDGothic"',
  'tsukushi-maru': '"Tsukushi B Round Gothic"',
};

/** 后端 `WEIGHTS` → CSS font-weight。 */
export const FONT_WEIGHT_CSS: Record<string, number> = {
  regular: 400,
  medium: 500,
  bold: 700,
};

export interface CaptionLayout {
  /** 字号（CSS px，对应画框里的实际渲染尺寸）。 */
  fontPx: number;
  fontWeight: number;
  fontFamily: string;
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
): CaptionLayout {
  const w = Math.max(1, boxW || 1);
  const h = Math.max(1, boxH || 1);
  // 与后端同口径：竖屏按短边算字号，避免按 1920 高度放大 1.8 倍。
  const refH = h > w ? w : h;
  const fontPx = clamp(Math.round(refH * FONT_BASE_RATIO * (style.size || 1)), 8, 240);
  const outlinePx = Math.max(0, Math.round(fontPx * OUTLINE_RATIO * (style.outline ?? 1) * 10) / 10);
  const shadowPx = style.shadow ? Math.max(1, Math.round(fontPx * SHADOW_RATIO)) : 0;
  const shadowBlur = style.shadow ? Math.max(1, Math.round(fontPx * 0.045)) : 0;
  const family = FONT_FAMILY_CSS[style.font] || FONT_FAMILY_CSS.pingfang;
  return {
    fontPx,
    fontWeight: FONT_WEIGHT_CSS[style.weight] ?? 700,
    fontFamily: `${family}, var(--font-cue)`,
    outlinePx,
    textShadow: style.shadow
      ? `0 ${shadowPx}px ${shadowBlur}px rgba(0, 0, 0, 0.85)`
      : 'none',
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
