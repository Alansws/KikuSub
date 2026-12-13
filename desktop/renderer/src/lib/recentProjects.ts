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
  /**
   * 该工程是否挂了封面图（纯音频工程的封面绑定只存在于 `monitor/*.monitor.json`，
   * 不在媒体元数据里）。缩略图 URL 的版本号要靠 `cover_version`。
   */
  has_cover?: boolean;
  /** 封面图的 `大小-mtime_ns`；没有封面时是空串。 */
  cover_version?: string;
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

/**
 * 「最近打开」缩略图 URL 的版本号：媒体大小 + 封面图版本（2026-12-13 · D2）。
 *
 * 纯音频工程的封面图绑定只存在于 `monitor/{stem}.{digest}.monitor.json`，媒体文件
 * 本身一个字节都没变。旧实现只把 `media.size` 拼进 URL，于是「在核对台选好封面图
 * 再切回导入页」时 URL 一字不变，被 `Cache-Control: private, max-age=86400`
 * 锁在旧结果（甚至 404）上，小框永远是胶片图标。
 */
export function thumbVersion(size: number, status?: RecentStatusItem | null): string {
  const cover = String(status?.cover_version ?? '').trim();
  return cover ? `${size}-${cover}` : String(size);
}

/**
 * 「当前工程」缩略图的版本号。
 *
 * 与 :func:`thumbVersion` 的区别是数据来源：当前工程读的是 `MediaInfo`
 * （`proxy_version` 就是监看文件的 `大小-mtime_ns`），最近打开读的是
 * `recent-status` 的 `cover_version`。两者语义一致，各自取近处的那份。
 */
export function activeThumbVersion(
  media:
    | { size: number; monitor_visual?: string; proxy_version?: string }
    | null
    | undefined,
): string {
  if (!media) return '';
  const version =
    media.monitor_visual === 'image' ? String(media.proxy_version ?? '').trim() : '';
  return version ? `${media.size}-${version}` : String(media.size);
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

/**
 * 一行「最近打开」要显示的全部派生信息（2026-12 前端优化 · P1-3）。
 *
 * 旧代码在 `ImportView` 的**列表视图**与**画廊视图**里各算一遍
 * `{@const specs}` / `{@const progressText}` / `{@const bm}` / `{@const missing}`
 * —— 同一份逻辑写两遍，改一处忘一处是必然的。现在一个对象、两处共用。
 */
export interface RecentRowMeta {
  /** 字幕与章节的中性摘要片段（不含「文件已移动」）。 */
  specs: string[];
  /** 进度文案（`12 条 · 含译文 · 双引擎`）。 */
  progressText: string;
  /** 校对断点摘要；没有断点时是 null。 */
  bookmark: RecentBookmarkSummary | null;
  /** 媒体文件已经不在了。 */
  missing: boolean;
}

export function recentRowMeta(
  item: Pick<RecentItem, 'path'>,
  status: RecentStatusItem | undefined,
  bookmark: { cue_index?: number; time?: number } | null | undefined,
): RecentRowMeta {
  return {
    specs: recentAssetSpecs(status),
    progressText: formatRecentProgress(status),
    bookmark: recentBookmarkSummary(bookmark, status?.draft_count),
    missing: status?.exists === false,
  };
}

/**
 * 「最近打开」要过滤掉**当前已经打开的那个工程**（2026-12 · P1-1）。
 *
 * 旧界面上「当前工程」卡与「最近打开 #1」是同一文件、同一缩略图、同一时刻，
 * 用户看到的是同一件事说两遍。现在按 path 比对把当前工程剔掉。
 *
 * 注意：**只比 path**，不比 size / duration —— 文件被替换过（同名不同内容）
 * 也仍然算「当前打开的那一个」，因为工程是按 path 绑定的。
 */
export function excludeCurrentProject<T extends { path: string }>(
  recents: T[],
  currentPath: string | null | undefined,
): T[] {
  const path = String(currentPath ?? '').trim();
  if (!path) return recents;
  return recents.filter((item) => item.path !== path);
}
