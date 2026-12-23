/**
 * 成片导出面板的本地持久化（样式 / 预览文案）。
 *
 * 从 `store.svelte.ts` 拆出来：那个文件有行数预算（只许变短），而「读写
 * localStorage 里的导出样式」是纯函数、与 runes 无关，拆走后 store 只保留接线。
 * 键名与旧版本完全一致，老用户的已保存样式不会丢。
 */

import type { SubtitleStylePayload } from './api';

export const DEFAULT_EXPORT_STYLE: SubtitleStylePayload = {
  preset: 'fansub',
  font: 'pingfang',
  weight: 'bold',
  size: 1,
  outline: 1,
  shadow: true,
  position: 'bottom',
  margin: 4.5,
  fill: '#FFFFFF',
  outline_color: '#000000',
  secondary_scale: 0.78,
  secondary_fill: '#E6E6E6',
  // 双语副行字体：`auto` = 按主字体风格自动配对（Wave 4 / W4-3）。老用户的
  // localStorage 里没有这个键，展开默认值后自然补上，不会读成空字符串。
  secondary_font: 'auto',
  glow: false,
  glow_color: '#CC22C8',
  glow_radius: 1,
};

export const EXPORT_STYLE_KEY = 'kikusub.exportStyle';
export const EXPORT_PREVIEW_TEXT_KEY = 'kikusub.exportPreviewText';

/** 读本地保存的烧录样式；坏数据一律回默认（并标记成未保存）。 */
export function readSavedExportStyle(): { style: SubtitleStylePayload; saved: boolean } {
  if (typeof localStorage === 'undefined') {
    return { style: { ...DEFAULT_EXPORT_STYLE }, saved: false };
  }
  try {
    const raw = JSON.parse(localStorage.getItem(EXPORT_STYLE_KEY) || 'null');
    if (raw && typeof raw === 'object') {
      return { style: { ...DEFAULT_EXPORT_STYLE, ...raw }, saved: true };
    }
  } catch {
    /* 坏数据忽略，回默认 */
  }
  return { style: { ...DEFAULT_EXPORT_STYLE }, saved: false };
}

export function saveExportStyleLocal(style: SubtitleStylePayload): void {
  if (typeof localStorage === 'undefined') return;
  try {
    localStorage.setItem(EXPORT_STYLE_KEY, JSON.stringify(style));
    // 旧版本的「预览文案」键已无用（后台抽帧预览已删除），顺手清掉不留脏数据。
    localStorage.removeItem(EXPORT_PREVIEW_TEXT_KEY);
  } catch {
    /* 存储不可用时忽略：样式本来也只是一次性的界面偏好 */
  }
}

/**
 * 「恢复默认样式」要落到哪一份：优先匹配 `default.preset` 命名的预设，
 * 没有预设就退回后端给的 default，两者都缺返回 null。
 *
 * 纯函数，从 `store.svelte.ts` 抽出来（那里有行数预算，只许变短）。
 */
export function resolveDefaultStyle(
  styles: { presets?: { key: string; style: SubtitleStylePayload }[]; default?: SubtitleStylePayload } | null,
): SubtitleStylePayload | null {
  const fallback = styles?.default;
  const preset = styles?.presets?.find(
    (item) => item.key === (fallback?.preset ?? 'fansub'),
  );
  if (preset) return { ...preset.style };
  return fallback ? { ...fallback } : null;
}
