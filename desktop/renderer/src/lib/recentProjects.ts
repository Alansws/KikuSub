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

/** 中性的媒体资产摘要（不含「文件已移动」与断点进度）。 */
export function recentAssetSpecs(status: RecentStatusItem | undefined): string[] {
  if (!status) return [];
  const parts: string[] = [];
  if (status.draft_count > 0) {
    parts.push(`${status.draft_count} 条`);
    if (status.translation_langs.length > 0) parts.push('译文');
  }
  if (status.alt_exists) parts.push('双引擎');
  if (status.chapter_count > 0) parts.push(`${status.chapter_count} 章节`);
  return parts;
}

export interface RecentBookmarkSummary {
  label: string;
  time: string;
  progress: number | null;
  title: string;
}

function formatClockCompact(seconds: number): string {
  const total = Math.max(0, Math.floor(Number(seconds) || 0));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  const pad = (n: number) => String(n).padStart(2, '0');
  return h > 0 ? `${h}:${pad(m)}:${pad(s)}` : `${pad(m)}:${pad(s)}`;
}

/** 导入页「最近打开」独立的校对进度摘要，去掉毫秒尾巴并计算进度比例。 */
export function recentBookmarkSummary(
  bookmark: { cue_index?: number; time?: number } | null | undefined,
  draftCount = 0,
): RecentBookmarkSummary | null {
  if (!bookmark) return null;
  const index = Number(bookmark.cue_index);
  const rawTime = Number(bookmark.time);
  const hasIndex = Number.isInteger(index) && index >= 0;
  const label = hasIndex ? `第 ${index + 1} 句` : '手动位置';
  const time = Number.isFinite(rawTime) ? formatClockCompact(rawTime) : '';
  const progress =
    hasIndex && draftCount > 0
      ? Math.min(1, Math.max(0.02, (index + 1) / draftCount))
      : null;
  const countPart = hasIndex && draftCount > 0 ? `第 ${index + 1} / ${draftCount} 句` : label;
  const title = time ? `上次校对到${countPart} · ${time}` : `上次校对到${countPart}`;
  return { label, time, progress, title };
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
