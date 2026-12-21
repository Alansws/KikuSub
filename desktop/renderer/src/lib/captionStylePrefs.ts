/**
 * 核对台视频预览字幕样式与词库高亮偏好（纯 TS，零外部运行时依赖）。
 */

export type CaptionStylePreset = 'classic' | 'bilingual' | 'outline';

export interface CaptionStylePrefs {
  preset: CaptionStylePreset;
  wrap: boolean;
  lexiconHighlight: boolean;
}

export const CAPTION_PREFS_STORAGE_KEY = 'kikusub.review.caption_prefs.v1';

export const DEFAULT_CAPTION_PREFS: CaptionStylePrefs = {
  preset: 'classic',
  wrap: false,
  lexiconHighlight: true,
};

function isValidPreset(value: unknown): value is CaptionStylePreset {
  return value === 'classic' || value === 'bilingual' || value === 'outline';
}

function defaultStorage(): Storage | null {
  try {
    return typeof globalThis.localStorage !== 'undefined' ? globalThis.localStorage : null;
  } catch {
    return null;
  }
}

/** 读取本地字幕样式偏好；非法 JSON、未知 preset 或缺失存储时静默回退默认值。 */
export function loadCaptionPrefs(
  storage: Pick<Storage, 'getItem'> | null | undefined = defaultStorage(),
): CaptionStylePrefs {
  if (!storage) return { ...DEFAULT_CAPTION_PREFS };
  try {
    const raw = storage.getItem(CAPTION_PREFS_STORAGE_KEY);
    if (!raw) return { ...DEFAULT_CAPTION_PREFS };
    const parsed = JSON.parse(raw) as Partial<CaptionStylePrefs> | null;
    if (!parsed || typeof parsed !== 'object') return { ...DEFAULT_CAPTION_PREFS };
    return {
      preset: isValidPreset(parsed.preset) ? parsed.preset : DEFAULT_CAPTION_PREFS.preset,
      wrap: typeof parsed.wrap === 'boolean' ? parsed.wrap : DEFAULT_CAPTION_PREFS.wrap,
      lexiconHighlight:
        typeof parsed.lexiconHighlight === 'boolean'
          ? parsed.lexiconHighlight
          : DEFAULT_CAPTION_PREFS.lexiconHighlight,
    };
  } catch {
    return { ...DEFAULT_CAPTION_PREFS };
  }
}

/** 持久化字幕样式偏好；存储不可用或异常时静默忽略。 */
export function saveCaptionPrefs(
  prefs: CaptionStylePrefs,
  storage: Pick<Storage, 'setItem'> | null | undefined = defaultStorage(),
): void {
  if (!storage) return;
  try {
    storage.setItem(CAPTION_PREFS_STORAGE_KEY, JSON.stringify(prefs));
  } catch {
    // 忽略配额或隐私模式异常
  }
}
