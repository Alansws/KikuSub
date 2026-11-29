/**
 * 按媒体路径记忆「当前显示的轨道模式与译文语种」，以及最近一次打开的媒体/字幕指针。
 *
 * 零 runes / 零相对运行时依赖：`node --test` 可以直接加载测纯逻辑。
 */

export type TrackModeChoice = 'source' | 'target' | 'both';

export interface MediaTrackPref {
  track: TrackModeChoice;
  lang: string;
}

const PREFS_KEY = 'kikusub.mediaTrackPrefs';
export const LAST_MEDIA_KEY = 'kikusub.lastMedia';
export const LAST_SUBTITLE_KEY = 'kikusub.lastSubtitle';
const MAX_MEDIA_PREFS = 50;

function safeStorage(): Storage | null {
  try {
    return typeof localStorage !== 'undefined' ? localStorage : null;
  } catch {
    return null;
  }
}

export function rememberLastMedia(path: string): void {
  const ls = safeStorage();
  if (!ls || !path) return;
  try {
    ls.setItem(LAST_MEDIA_KEY, path);
  } catch {
    /* 隐私模式下忽略 */
  }
}

export function readLastMedia(): string {
  const ls = safeStorage();
  if (!ls) return '';
  try {
    return ls.getItem(LAST_MEDIA_KEY) || '';
  } catch {
    return '';
  }
}

export function rememberLastSubtitle(path: string, mediaPath: string): void {
  const ls = safeStorage();
  if (!ls || !path) return;
  try {
    ls.setItem(LAST_SUBTITLE_KEY, JSON.stringify({ path, mediaPath }));
  } catch {
    /* 忽略 */
  }
}

export function savedLastSubtitle(): { path: string; mediaPath: string } | null {
  const ls = safeStorage();
  if (!ls) return null;
  try {
    const raw = JSON.parse(ls.getItem(LAST_SUBTITLE_KEY) || 'null');
    if (raw && typeof raw.path === 'string' && typeof raw.mediaPath === 'string') {
      return raw;
    }
  } catch {
    /* 忽略 */
  }
  return null;
}

function readAllPrefs(): Record<string, MediaTrackPref & { at?: number }> {
  const ls = safeStorage();
  if (!ls) return {};
  try {
    const raw = JSON.parse(ls.getItem(PREFS_KEY) || '{}');
    return raw && typeof raw === 'object' ? raw : {};
  } catch {
    return {};
  }
}

function writeAllPrefs(map: Record<string, MediaTrackPref & { at?: number }>): void {
  const ls = safeStorage();
  if (!ls) return;
  const entries = Object.entries(map)
    .sort((a, b) => Number(b[1]?.at ?? 0) - Number(a[1]?.at ?? 0))
    .slice(0, MAX_MEDIA_PREFS);
  try {
    ls.setItem(PREFS_KEY, JSON.stringify(Object.fromEntries(entries)));
  } catch {
    /* 忽略 */
  }
}

export function readMediaTrackPref(mediaPath: string): MediaTrackPref | null {
  if (!mediaPath) return null;
  const item = readAllPrefs()[mediaPath];
  if (!item || (item.track !== 'source' && item.track !== 'target' && item.track !== 'both')) {
    return null;
  }
  return { track: item.track, lang: String(item.lang || '') };
}

export function writeMediaTrackPref(mediaPath: string, pref: MediaTrackPref): void {
  if (!mediaPath) return;
  const all = readAllPrefs();
  all[mediaPath] = { track: pref.track, lang: pref.lang, at: Date.now() };
  writeAllPrefs(all);
}

export function moveMediaTrackPref(oldPath: string, newPath: string): void {
  if (!oldPath || !newPath || oldPath === newPath) return;
  const all = readAllPrefs();
  if (!all[oldPath]) return;
  if (!all[newPath]) {
    all[newPath] = { ...all[oldPath], at: Date.now() };
  }
  delete all[oldPath];
  writeAllPrefs(all);
}

/**
 * 恢复草稿/会话后，决定核对台该显示哪一轨与哪种语种。
 *
 * - 若这部影片上次明确记过「仅看原文」或某语种双语，且对应语种仍存在，则原样恢复；
 * - 若没有记过偏好（或之前记的是无效旧状态），只要恢复出了译文轨，就默认进「双语」模式。
 */
export function resolveRestoredTrack(
  savedPref: MediaTrackPref | null,
  availableLangs: string[],
  fallbackLang = 'zh-Hans',
): MediaTrackPref {
  const langs = availableLangs.filter(Boolean);
  if (!langs.length) {
    return { track: 'source', lang: savedPref?.lang || fallbackLang };
  }
  if (savedPref) {
    const lang = langs.includes(savedPref.lang) ? savedPref.lang : langs[0];
    if (savedPref.track === 'source') {
      return { track: 'source', lang };
    }
    return { track: savedPref.track, lang };
  }
  const lang = langs.includes(fallbackLang) ? fallbackLang : langs[0];
  return { track: 'both', lang };
}
