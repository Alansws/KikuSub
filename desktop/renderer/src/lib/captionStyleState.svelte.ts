/**
 * 核对台画面字幕样式与个人词库高亮的响应式全局状态。
 */

import {
  loadCaptionPrefs,
  saveCaptionPrefs,
  type CaptionStylePrefs,
  type CaptionStylePreset,
} from './captionStylePrefs';

export const captionPrefs = $state<CaptionStylePrefs>(loadCaptionPrefs());

export function setCaptionPreset(preset: CaptionStylePreset): void {
  if (captionPrefs.preset === preset) return;
  captionPrefs.preset = preset;
  saveCaptionPrefs(captionPrefs);
}

export function setCaptionWrap(wrap: boolean): void {
  if (captionPrefs.wrap === wrap) return;
  captionPrefs.wrap = wrap;
  saveCaptionPrefs(captionPrefs);
}

export function toggleLexiconHighlight(): void {
  captionPrefs.lexiconHighlight = !captionPrefs.lexiconHighlight;
  saveCaptionPrefs(captionPrefs);
}
