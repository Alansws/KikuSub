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
  /** 纯音频（没有视频轨）：决定缩略图占位图标与「能不能设封面」。 */
  is_audio?: boolean;
  /** 已绑定的封面图绝对路径；没有时为空串。 */
  cover_path?: string;
  /** 封面图摆放方式；没有封面时为空串。 */
  cover_fit?: 'cover' | 'contain' | '';
  /** 是否已位于受管媒体资源库内。 */
  managed?: boolean;
}

export function formatRecentProgress(
  status: RecentStatusItem | undefined,
  bookmarkHint = '',
): string {
  if (!status) return bookmarkHint;
  const parts: string[] = [];
  if (!status.exists) parts.push('文件已移动');
  if (status.draft_count > 0) {
    parts.push(
      status.translation_langs.length > 0
        ? `${status.draft_count} 条（含译文）`
        : `${status.draft_count} 条`,
    );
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
  // 无封面时也要带一个稳定的「none」段：否则「曾经有封面 → 清掉封面」后 URL 退回
  // `v={size}`，与最早的 404 缓存同键，浏览器会继续显示旧图（P7）。
  return cover ? `${size}-${cover}` : `${size}-none`;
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

/**
 * 导入页右键菜单的动作（2026-12-13 · D1）。
 *
 * 为什么要建一张描述符表而不是在模板里写 `{#if}`：菜单项随四种状态变化
 * （当前工程 / 最近打开 × 文件在 / 文件已移动），加上「纯音频才有设置封面」，
 * 组合数比看上去多。抽成纯函数后可以用 `node --test` 直接锁住每一格，
 * 模板只负责渲染 + 派发。
 */
export type ImportMenuAction =
  | 'open-media'
  | 'resume-review'
  | 'goto-transcribe'
  | 'relink'
  | 'reveal'
  | 'copy-path'
  | 'set-cover'
  | 'apply-cover-siblings'
  | 'consolidate'
  | 'reset-project'
  | 'delete-project';

export interface ImportMenuItem {
  action: ImportMenuAction;
  label: string;
  /** `Icon.svelte` 的图标名。 */
  icon: string;
  /** 右侧灰字副注。 */
  hint?: string;
  disabled?: boolean;
  danger?: boolean;
  /** 在这一项之前画一条分隔线。 */
  sep?: boolean;
}

export interface ImportMenuOptions {
  /** 这一行就是当前打开的工程（`app.media.path` 与之相同）。 */
  isCurrent: boolean;
  /** 媒体文件已经不在了。 */
  missing: boolean;
  /** 该路径还在「最近打开」列表里（决定要不要给「移除记录」）。 */
  inRecents: boolean;
  /**
   * 纯音频（没有视频轨）。
   *
   * 2026-12-14 P7：**非当前项也要传真实值**。旧实现导入页对「最近打开」硬编码
   * `false`，于是同专辑的 `TRACK2..5` 在列表里连「设置封面图」都不给——用户只能
   * 挨个打开工程再挂图。
   */
  isAudioOnly: boolean;
  /** 同目录还有几条其它音频（>0 时给「应用此封面到同目录音频」）。 */
  siblingCount?: number;
  /** 是否已位于受管媒体资源库内。 */
  managed?: boolean;
}

/**
 * 生成导入页右键菜单的条目。
 *
 * 「当前工程」与「最近打开」的差异只在一处语义：前者**已经在打开了**，
 * 所以「打开素材」换成「继续核对 / 前往转写」；其余文件级动作（访达定位、
 * 复制路径、移除记录）完全一致。
 */
export function buildImportContextMenu(opts: ImportMenuOptions): ImportMenuItem[] {
  const items: ImportMenuItem[] = [];
  if (opts.missing) {
    items.push({ action: 'relink', label: '重新关联文件', icon: 'refresh' });
    items.push({
      action: 'reveal',
      label: '在访达中显示',
      icon: 'folder',
      hint: '文件已移动',
      disabled: true,
    });
  } else if (opts.isCurrent) {
    items.push({ action: 'resume-review', label: '继续核对', icon: 'play' });
    items.push({ action: 'goto-transcribe', label: '前往转写', icon: 'mic' });
    items.push({ action: 'reveal', label: '在访达中显示', icon: 'folder' });
  } else {
    items.push({ action: 'open-media', label: '打开素材', icon: 'play' });
    items.push({ action: 'reveal', label: '在访达中显示', icon: 'folder' });
  }
  items.push({ action: 'copy-path', label: '复制文件路径', icon: 'copy' });
  if (opts.isAudioOnly && !opts.missing) {
    items.push({ action: 'set-cover', label: '选择封面图', icon: 'swatch' });
    // 同专辑多轨（ASMR / 广播剧 / 有声书）几乎一定共用一张封面：
    // 一条音频挂完图，直接把同目录其余轨也写掉，省得挨个右键。
    // 目录里还有几条只有后端知道（`include_siblings`），所以计数是「已知的」。
    const count = opts.siblingCount ?? 0;
    items.push({
      action: 'apply-cover-siblings',
      label: count > 0 ? `此封面应用到同目录 ${count} 条音频` : '应用此封面到同目录音频',
      icon: 'grid',
    });
  }
  if (!opts.missing && opts.managed === false) {
    items.push({
      action: 'consolidate',
      label: '拷贝原片到资源库',
      icon: 'folder',
      hint: '防原片丢失',
    });
  }
  if (!opts.missing) {
    items.push({
      action: 'reset-project',
      label: '重置工程进度',
      icon: 'refresh',
      hint: '保留原片与导出',
      sep: true,
    });
  }
  if (opts.inRecents || opts.isCurrent) {
    items.push({
      action: 'delete-project',
      label: '删除工程',
      icon: 'trash',
      hint: '不删原媒体',
      danger: true,
      sep: opts.missing,
    });
  }
  return items;
}

/** 菜单尺寸常量：与 `ImportView.svelte` 里 `.ctx-head` / `.ctx-item` / `.ctx-sep` 一致。 */
const MENU_HEAD_H = 30;
const MENU_ITEM_H = 28;
const MENU_SEP_H = 9;
const MENU_PAD_H = 8;

/**
 * 按条目数估算菜单高度。
 *
 * 旧实现把 `menuH` 硬编码成 184（约 5 项），可「当前工程 + 纯音频 + 在最近打开里」
 * 会长到 6 项 —— 菜单贴底时被窗口边缘截断，最后一项点不到。
 */
export function importMenuHeight(items: ImportMenuItem[]): number {
  const separators = items.filter((item) => item.sep).length;
  return MENU_PAD_H + MENU_HEAD_H + items.length * MENU_ITEM_H + separators * MENU_SEP_H;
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

/** 清理单个工程在 localStorage 中缓存的轨偏好、视窗、断点与上次字幕引用。 */
export function clearLocalMediaState(path: string, opts: { clearLastMedia?: boolean } = {}): void {
  if (!path) return;
  try {
    if (typeof localStorage === 'undefined') return;
    for (const key of [
      'kikusub.mediaTrackPrefs',
      'kikusub.reviewViewports',
      'kikusub.reviewBookmarks',
    ]) {
      const raw = localStorage.getItem(key);
      if (!raw) continue;
      const obj = JSON.parse(raw);
      if (obj && typeof obj === 'object' && path in obj) {
        delete obj[path];
        localStorage.setItem(key, JSON.stringify(obj));
      }
    }
    const lastSubRaw = localStorage.getItem('kikusub.lastSubtitle');
    if (lastSubRaw) {
      const lastSub = JSON.parse(lastSubRaw);
      if (lastSub && typeof lastSub === 'object' && lastSub.mediaPath === path) {
        localStorage.removeItem('kikusub.lastSubtitle');
      }
    }
    if (opts.clearLastMedia && localStorage.getItem('kikusub.lastMedia') === path) {
      localStorage.removeItem('kikusub.lastMedia');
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
