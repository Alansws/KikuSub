/**
 * 核对台监看画面的三个动作（2026-11-27 用户要求）：
 *
 * - `switchMonitorVideo()`：「导入代理」= 指定核对台放哪个文件。原片、软件压的
 *   代理、任意本地视频都合法——画面放什么完全由用户决定，不再有「不许选原片」
 *   的拦截。服务端只记指针，**不复制、不硬链接、不改写**用户的文件。
 * - `clearMonitorOverride()`：丢掉用户指定的指针，回到「缓存代理 → 原片」的
 *   自动选择。只删指针 JSON，不碰任何视频。
 * - `revealMonitorFile()`：点标题栏的「监看代理」胶囊，直接在 Finder 里定位
 *   当前核对台**真正在放**的那个文件（在放代理就定位代理，在放原片/自选视频
 *   就定位那个文件）。生成代理 / 管理仍在「⋯」菜单里。
 *
 * 为什么单独一个文件：`store.svelte.ts` 有行数预算（红线 11，只许变短），
 * 而这三个动作只服务核对台标题栏与「⋯」菜单。
 */

import { api, logEvent } from './api';
import { monitorFilePath } from './mediaPath';
import { app, refreshMedia, toast } from './store.svelte';

function busyWithProxy(): boolean {
  return (
    app.jobKind === 'proxy' &&
    (app.job?.status === 'running' || app.job?.status === 'queued')
  );
}

function baseName(path: string): string {
  const parts = String(path || '').split(/[\\/]/);
  return parts[parts.length - 1] || path;
}

/**
 * 选一个视频文件当监看画面。
 *
 * 不校验「是不是软件压的代理」：用户想让核对台看原片或自己的剪辑，都是合理选择。
 * 唯一的拦截是「代理任务正在跑」——那时换源会和压制写盘抢同一块状态。
 */
export async function switchMonitorVideo() {
  if (!app.media) {
    toast('请先导入媒体', 'warn');
    return;
  }
  if (busyWithProxy()) {
    toast('已经有一个代理任务在跑，等它完成或先打断', 'warn');
    return;
  }
  const mediaId = app.media.id;
  const file = await window.kikusub.pickMedia();
  if (!file) return;
  app.busy = true;
  try {
    logEvent('info', 'monitor-switch', file);
    await api.attachProxy(mediaId, file);
    await refreshMedia();
    toast(`监看画面已切换到「${baseName(file)}」（只记路径，原文件未被改动）`);
  } catch (err) {
    toast(`切换监看画面失败：${(err as Error).message}`, 'error');
  } finally {
    app.busy = false;
  }
}

/** 丢掉用户指定的监看文件，回到缓存代理 / 原片的自动选择。 */
export async function clearMonitorOverride() {
  if (!app.media) return;
  if (app.media.monitor_kind !== 'external') {
    toast('当前监看画面不是手动指定的文件');
    return;
  }
  app.busy = true;
  try {
    await api.detachProxy(app.media.id);
    await refreshMedia();
    toast('已清除监看文件选择，回到自动选择的画面');
  } catch (err) {
    toast(`清除监看文件失败：${(err as Error).message}`, 'error');
  } finally {
    app.busy = false;
  }
}

/** 在 Finder 里定位并高亮当前核对台实际播放的那个媒体文件。 */
export async function revealMonitorFile() {
  const path = monitorFilePath(app.media);
  if (!path) {
    toast('还没有可定位的媒体文件', 'warn');
    return;
  }
  logEvent('info', 'monitor-reveal', path);
  try {
    await window.kikusub.revealInFinder(path);
  } catch (err) {
    toast(`无法在 Finder 中定位：${(err as Error).message}`, 'error');
  }
}
