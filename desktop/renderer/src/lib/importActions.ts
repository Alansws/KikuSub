/**
 * ImportView 的纯工具与异步编排辅助函数（Phase 3 拆瘦）。
 * 保持单向依赖：`views/ImportView.svelte` → `lib/importActions.ts` → `lib/*`。
 */
import { api } from './api';
import { collectionApi } from './collectionApi';
import { consolidateMedia, importMediaWithMode, type MediaImportMode } from './mediaImportApi';
import { storageApi } from './storageApi';
import {
  clearLocalMediaState,
  migrateLocalMediaState,
  relinkRecentEntries,
  type RecentItem,
} from './recentProjects';
import { formatBytes } from './time';

const RECENT_KEY = 'kikusub.recent';
const VIEW_KEY = 'kikusub.recent.view';

export type RecentView = 'list' | 'grid';

export function readStoredRecents(): RecentItem[] {
  try {
    const raw = JSON.parse(localStorage.getItem(RECENT_KEY) || '[]');
    return Array.isArray(raw) ? raw.filter((r) => r && typeof r.path === 'string') : [];
  } catch {
    return [];
  }
}

export function writeStoredRecents(next: RecentItem[]): void {
  try {
    localStorage.setItem(RECENT_KEY, JSON.stringify(next));
  } catch {
    /* 隐私模式 / 存储满 */
  }
}

export function readStoredRecentView(): RecentView | null {
  try {
    const saved = localStorage.getItem(VIEW_KEY);
    return saved === 'grid' || saved === 'list' ? saved : null;
  } catch {
    return null;
  }
}

export function writeStoredRecentView(next: RecentView): void {
  try {
    localStorage.setItem(VIEW_KEY, next);
  } catch {
    /* 同上 */
  }
}

export function importSubtitleFor(mode: MediaImportMode): string {
  if (mode === 'copy') return '拖入或选择媒体将自动拷贝到受管资源库，删原片不影响工程。';
  if (mode === 'ask') return '导入视频或音频时将询问「保留在原位」或「拷贝到资源库」。';
  return '拖入视频、音频或字幕即可打开，不会复制原文件。';
}

export function formatRecentWhen(at: number): string {
  const d = new Date(at);
  const today = new Date();
  if (d.toDateString() === today.toDateString()) {
    return `今天 ${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
  }
  return `${d.getMonth() + 1} 月 ${d.getDate()} 日`;
}

export function thumbIconFor(name: string): 'wave' | 'doc' | 'film' {
  const ext = (name.split('.').pop() || '').toLowerCase();
  if (['wav', 'mp3', 'flac', 'm4a', 'aac', 'ogg', 'opus', 'wma', 'aiff', 'aif'].includes(ext)) {
    return 'wave';
  }
  if (['srt', 'vtt', 'txt'].includes(ext)) return 'doc';
  return 'film';
}

export async function relinkMediaEntry(params: {
  oldPath: string;
  recents: RecentItem[];
  persistRecents: (next: RecentItem[]) => void;
  openMedia: (path: string) => Promise<void>;
  toast: (msg: string, level?: 'info' | 'warn' | 'error') => void;
}): Promise<void> {
  const newPath = await window.kikusub.pickMedia();
  if (!newPath) return;
  try {
    const res = await api.relinkMedia(params.oldPath, newPath);
    migrateLocalMediaState(params.oldPath, res.new_path);
    params.persistRecents(relinkRecentEntries(params.recents, params.oldPath, res.new_path));
    params.toast(
      res.migrated.length
        ? `已重新关联媒体并迁移 ${res.migrated.length} 项进度`
        : '已更新媒体路径',
    );
    await params.openMedia(res.new_path);
  } catch (err) {
    params.toast(`重新关联失败：${(err as Error).message}`, 'error');
  }
}

export async function executePurgeProject(params: {
  target: { path: string; name: string; mode: 'reset' | 'delete' };
  deleteExports: boolean;
  recents: RecentItem[];
  persistRecents: (next: RecentItem[]) => void;
  syncAfterProjectPurge: (path: string, mode: 'reset' | 'delete') => Promise<void>;
  refreshCollections: () => Promise<void>;
  refreshRecentStatus: () => Promise<void>;
  toast: (msg: string, level?: 'info' | 'warn' | 'error') => void;
}): Promise<boolean> {
  const { target } = params;
  try {
    const res = await storageApi.purgeProject({
      media_path: target.path,
      mode: target.mode,
      delete_exports: target.mode === 'delete' ? params.deleteExports : false,
    });
    await params.syncAfterProjectPurge(target.path, target.mode);
    clearLocalMediaState(target.path, { clearLastMedia: target.mode === 'delete' });
    if (target.mode === 'delete') {
      params.persistRecents(params.recents.filter((r) => r.path !== target.path));
    }
    await params.refreshCollections();
    await params.refreshRecentStatus();
    const freedLabel = res.freed > 0 ? `，释放 ${formatBytes(res.freed)}` : '';
    const prunedSuffix =
      (res.pruned_collections?.length ?? 0) > 0 ? '；空文件夹已自动清理' : '';
    params.toast(
      target.mode === 'delete'
        ? `已删除工程「${target.name}」（清理 ${res.removed} 个文件${freedLabel}；原媒体与词库/风格库未动${prunedSuffix}）`
        : `已重置「${target.name}」的工程进度（清理 ${res.removed} 个文件${freedLabel}）`,
    );
    return true;
  } catch (err) {
    params.toast(
      `${target.mode === 'delete' ? '删除工程' : '重置进度'}失败：${(err as Error).message}`,
      'error',
    );
    return false;
  }
}

export async function consolidateMediaEntry(params: {
  path: string;
  isCurrent: boolean;
  recents: RecentItem[];
  persistRecents: (next: RecentItem[]) => void;
  openMedia: (path: string) => Promise<void>;
  toast: (msg: string, level?: 'info' | 'warn' | 'error') => void;
}): Promise<void> {
  try {
    const res = await consolidateMedia(params.path);
    migrateLocalMediaState(params.path, res.new_path);
    params.persistRecents(relinkRecentEntries(params.recents, params.path, res.new_path));
    params.toast(
      res.migrated.length
        ? `已拷贝到资源库并迁移 ${res.migrated.length} 项进度`
        : '已拷贝原片到资源库',
    );
    if (params.isCurrent) await params.openMedia(res.new_path);
  } catch (err) {
    params.toast(`拷贝入库失败：${(err as Error).message}`, 'error');
  }
}

export async function copyMediaAndOpen(
  file: string,
  openMedia: (path: string) => Promise<void>,
  toast: (msg: string, level?: 'info' | 'warn' | 'error') => void,
): Promise<void> {
  try {
    const info = await importMediaWithMode(file, 'copy');
    await openMedia(info.path);
  } catch (err) {
    toast(`拷贝入库失败：${(err as Error).message}`, 'error');
  }
}

export async function bindMediaCoverBatch(params: {
  paths: string[];
  coverPath: string;
  includeSiblings: boolean;
  fit?: 'cover' | 'contain';
  currentMediaPath?: string;
  refreshRecentStatus: () => Promise<void>;
  refreshMedia: () => Promise<void>;
  toast: (msg: string, level?: 'info' | 'warn' | 'error') => void;
}): Promise<void> {
  try {
    const res = await api.bindMediaCover({
      paths: params.paths,
      cover_path: params.coverPath,
      fit: params.fit ?? 'cover',
      include_siblings: params.includeSiblings,
    });
    await params.refreshRecentStatus();
    const currentNorm = params.currentMediaPath?.normalize('NFC');
    if (currentNorm && (res.written ?? []).some((p) => p.normalize('NFC') === currentNorm)) {
      await params.refreshMedia();
    }
    if (params.includeSiblings && (res.siblings_blocked?.length ?? 0) > 0) {
      params.toast(
        '文件位于下载/桌面等通用目录，仅应用到当前音频（放入独立作品文件夹即可一键同步同目录）',
        'warn',
      );
      return;
    }
    const count = res.written?.length ?? 0;
    params.toast(
      count === 0
        ? '封面没能写入，检查图片格式或文件权限'
        : count > 1
          ? `已给 ${count} 条音频设为同一张封面`
          : '已设置封面图',
      count === 0 ? 'warn' : 'info',
    );
  } catch (err) {
    params.toast(`设置封面失败：${(err as Error).message}`, 'error');
  }
}

export async function removeCollectionMember(
  collectionId: string,
  projectId: string,
  refreshCollections: () => Promise<void>,
  toast: (msg: string, level?: 'info' | 'warn' | 'error') => void,
): Promise<void> {
  try {
    await collectionApi.removeMember(collectionId, projectId);
    await refreshCollections();
    toast('已从作品文件夹移出');
  } catch (err) {
    toast(`移出失败：${(err as Error).message}`, 'error');
  }
}

export async function addMediaToCollection(
  collectionId: string,
  path: string,
  name: string,
  refreshCollections: () => Promise<void>,
  toast: (msg: string, level?: 'info' | 'warn' | 'error') => void,
): Promise<void> {
  try {
    await collectionApi.addMembers(collectionId, { media_paths: [path] });
    await refreshCollections();
    toast(`已将「${name}」移入作品文件夹`);
  } catch (err) {
    toast(`移入失败：${(err as Error).message}`, 'error');
  }
}

export async function renameCollectionEntry(
  collectionId: string,
  name: string,
  refreshCollections: () => Promise<void>,
  toast: (msg: string, level?: 'info' | 'warn' | 'error') => void,
): Promise<void> {
  try {
    await collectionApi.updateCollection(collectionId, { name });
    await refreshCollections();
    toast('已重命名作品文件夹');
  } catch (err) {
    toast(`重命名失败：${(err as Error).message}`, 'error');
  }
}

export async function updateCollectionStyleEntry(
  collectionId: string,
  profileId: string,
  refreshCollections: () => Promise<void>,
  toast: (msg: string, level?: 'info' | 'warn' | 'error') => void,
): Promise<void> {
  try {
    await collectionApi.updateCollection(collectionId, { style_profile_id: profileId });
    await refreshCollections();
    toast(profileId ? '已切换绑定风格分组' : '已解除绑定风格分组');
  } catch (err) {
    toast(`更新风格分组失败：${(err as Error).message}`, 'error');
  }
}

export async function disbandCollectionEntry(
  collectionId: string,
  name: string,
  refreshCollections: () => Promise<void>,
  toast: (msg: string, level?: 'info' | 'warn' | 'error') => void,
): Promise<void> {
  try {
    await collectionApi.deleteCollection(collectionId);
    await refreshCollections();
    toast(`已解散文件夹「${name}」（原媒体、工程进度与风格/词库均已保留）`);
  } catch (err) {
    toast(`解散失败：${(err as Error).message}`, 'error');
  }
}
