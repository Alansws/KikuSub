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
 *
 * 编排本体在 `lib/monitorFlow.ts`（零依赖、可注入），这里只把真实的
 * `window.kikusub` 桥与 `api` 接进去——这样无头单测能覆盖整条链路，不必打开
 * 原生文件弹窗。见 `desktop/test/monitorSourceFlow.test.mjs`。
 */

import { api, logEvent } from './api';
import { monitorFilePath } from './mediaPath';
import {
  runClearMonitor,
  runRevealMonitor,
  runSwitchMonitor,
  type MonitorDeps,
} from './monitorFlow';
import { app, refreshMedia, toast } from './store.svelte';

function busyWithProxy(): boolean {
  return (
    app.jobKind === 'proxy' &&
    (app.job?.status === 'running' || app.job?.status === 'queued')
  );
}

/** 真实副作用：主进程原生框 + HTTP 代理接口 + 媒体刷新。 */
function liveDeps(): MonitorDeps {
  return {
    pickMedia: (opts) => window.kikusub.pickMedia(opts),
    attach: (mediaId, path, opts) => api.attachProxy(mediaId, path, opts?.fit),
    detach: (mediaId) => api.detachProxy(mediaId),
    refreshMedia: () => refreshMedia(),
    reveal: (path) => window.kikusub.revealInFinder(path),
    log: (kind, topic, detail) => logEvent(kind as 'info', topic, detail),
    toast: (message, level) => toast(message, level),
  };
}

/**
 * 选一个文件当监看画面（视频或封面图）。
 *
 * `purpose` 决定原生框的过滤器：`visual-video` 只选视频、`image` 只选图片、
 * 缺省两者都能选。不校验「是不是软件压的代理」：用户想让核对台看原片、
 * 自己的剪辑或一张封面图，都是合理选择。唯一的拦截是「代理任务正在跑」——
 * 那时换源会和压制写盘抢同一块状态。
 */
export async function switchMonitorVideo(purpose?: 'visual-video' | 'image' | 'visual') {
  if (!app.media) {
    toast('请先导入媒体', 'warn');
    return;
  }
  if (busyWithProxy()) {
    toast('已经有一个代理任务在跑，等它完成或先打断', 'warn');
    return;
  }
  const mediaId = app.media.id;
  app.busy = true;
  try {
    // 换封面图时沿用当前的摆放方式（换图不该把 [适应] 悄悄改成 [铺满]）；
    // 第一次挂封面图默认「铺满」—— 按原图比例贴合画框，零黑边零裁切（D3）。
    const firstCover = app.media?.monitor_visual !== 'image';
    await runSwitchMonitor({ id: mediaId }, liveDeps(), {
      purpose,
      fit: purpose === 'image' ? (firstCover ? 'cover' : (app.media?.monitor_fit ?? 'cover')) : undefined,
    });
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
    await runClearMonitor({ id: app.media.id, monitor_kind: app.media.monitor_kind }, liveDeps());
  } finally {
    app.busy = false;
  }
}

/** 切换封面图的摆放方式（[适应 | 铺满]）：同一份 path 再 attach 一次即可，无需新端点。 */
export async function setMonitorFit(fit: 'contain' | 'cover') {
  const media = app.media;
  if (!media || media.monitor_visual !== 'image' || !media.monitor_path) return;
  if (media.monitor_fit === fit) return;
  app.busy = true;
  try {
    await api.attachProxy(media.id, media.monitor_path, fit);
    await refreshMedia();
  } catch (err) {
    toast(`切换画面摆放失败：${(err as Error).message}`, 'error');
  } finally {
    app.busy = false;
  }
}

/** 在 Finder 里定位并高亮当前核对台实际播放的那个媒体文件。 */
export async function revealMonitorFile() {
  await runRevealMonitor(app.media, liveDeps(), monitorFilePath);
}
