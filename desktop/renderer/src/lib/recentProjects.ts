/**
 * 「最近打开」列表的进度格式化与媒体重连迁移（纯逻辑，零 runes）。
 */

export const MAX_RECENTS = 20;

export interface RecentItem {
  path: string;
  name: string;
  size: number;
  duration: number;
  at: number;
}

export interface RecentStatusItem {
  exists: boolean;
  draft_count: number;
  draft_saved_at: number;
  translation_langs: string[];
  alt_exists: boolean;
  chapter_count: number;
}

export function formatRecentProgress(
  status: RecentStatusItem | undefined,
  bookmarkHint = '',
): string {
  if (!status) return bookmarkHint;
  const parts: string[] = [];
  if (!status.exists) parts.push('文件已移动');
  if (status.draft_count > 0) {
    parts.push(`${status.draft_count} 条`);
    if (status.translation_langs.length > 0) parts.push('含译文');
  }
  if (status.alt_exists) parts.push('双引擎');
  if (status.chapter_count > 0) parts.push(`${status.chapter_count} 章节`);
  if (bookmarkHint) parts.push(bookmarkHint);
  return parts.join(' · ');
}

export function relinkRecentEntries(
  recents: RecentItem[],
  oldPath: string,
  newPath: string,
  meta?: Partial<Pick<RecentItem, 'name' | 'size' | 'duration'>>,
): RecentItem[] {
  const name = meta?.name || newPath.split(/[\\/]/).pop() || newPath;
  const existing = recents.find((r) => r.path === oldPath);
  const nextItem: RecentItem = {
    path: newPath,
    name,
    size: meta?.size ?? existing?.size ?? 0,
    duration: meta?.duration ?? existing?.duration ?? 0,
    at: Date.now(),
  };
  return [
    nextItem,
    ...recents.filter((r) => r.path !== oldPath && r.path !== newPath),
  ].slice(0, MAX_RECENTS);
}

/**
 * 媒体重连时，把浏览器本地按路径索引的偏好（轨模式、波形视窗、断点缓存）一起搬到新路径。
 */
export function migrateLocalMediaState(oldPath: string, newPath: string): void {
  if (!oldPath || !newPath || oldPath === newPath) return;
  try {
    if (typeof localStorage === 'undefined') return;
    // 1. 轨模式偏好
    const prefsRaw = localStorage.getItem('kikusub.mediaTrackPrefs');
    if (prefsRaw) {
      const prefs = JSON.parse(prefsRaw);
      if (prefs && typeof prefs === 'object' && prefs[oldPath]) {
        if (!prefs[newPath]) prefs[newPath] = { ...prefs[oldPath], at: Date.now() };
        delete prefs[oldPath];
        localStorage.setItem('kikusub.mediaTrackPrefs', JSON.stringify(prefs));
      }
    }
    // 2. 波形视窗快照
    const vpRaw = localStorage.getItem('kikusub.reviewViewports');
    if (vpRaw) {
      const vps = JSON.parse(vpRaw);
      if (vps && typeof vps === 'object' && vps[oldPath]) {
        if (!vps[newPath]) vps[newPath] = vps[oldPath];
        delete vps[oldPath];
        localStorage.setItem('kikusub.reviewViewports', JSON.stringify(vps));
      }
    }
    // 3. 本地断点缓存
    const bmRaw = localStorage.getItem('kikusub.reviewBookmarks');
    if (bmRaw) {
      const bms = JSON.parse(bmRaw);
      if (bms && typeof bms === 'object' && bms[oldPath]) {
        if (!bms[newPath]) bms[newPath] = bms[oldPath];
        delete bms[oldPath];
        localStorage.setItem('kikusub.reviewBookmarks', JSON.stringify(bms));
      }
    }
    // 4. lastMedia
    if (localStorage.getItem('kikusub.lastMedia') === oldPath) {
      localStorage.setItem('kikusub.lastMedia', newPath);
    }
  } catch {
    /* 忽略 localStorage 异常 */
  }
}
