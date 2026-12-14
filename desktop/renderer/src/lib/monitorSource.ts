/**
 * 核对台 / 各视图里 `<video>` 与 `<img>` 的流地址。
 *
 * 为什么单独一个文件：`mediaPath.ts` 被 `node --test` 直接加载（零运行时相对
 * 导入），而这里要用 `mediaUrl()`——它来自 `api.ts`，后者会拖进 `.svelte.ts`
 * 的 runes，Node 的测试加载器吃不下。
 *
 * **为什么还要区分 video / poster（2026-12-12 问题三 B）**：`proxy_ready` 的语义
 * 已经扩展成「`?proxy=1` 有内容可读」，封面图也算。于是「有代理就拼 `?proxy=1`」这条
 * 老规则会把 **JPEG 喂进 `<audio>` / `<video>`**，行内试听与波形全部失效。所有拿
 * `?proxy=1` 当播放源的地方都必须走这里，而不是自己拼 URL。
 */

import { mediaUrl } from './api';

interface MonitorMedia {
  id: string;
  proxy_ready: boolean;
  proxy_version?: string;
  monitor_visual?: 'video' | 'image';
}

/**
 * 舞台的两个源：
 * - `video`：真正的播放源（原片或 480p 代理）。挂了封面图时退回原片——
 *   声音仍要从原片出，只是画面被 `<img>` 盖住。
 * - `poster`：封面图的 `?proxy=1` 地址；没有封面图时是空串。
 */
export function monitorVisual(
  media: MonitorMedia | null | undefined,
): { video: string; poster: string } {
  if (!media) return { video: '', poster: '' };
  const isImage = media.monitor_visual === 'image';
  return {
    video: mediaUrl(media.id, Boolean(media.proxy_ready) && !isImage, media.proxy_version),
    poster: isImage ? mediaUrl(media.id, true, media.proxy_version) : '',
  };
}

/**
 * 播放源（行内试听 / 舞台 `<video>`）。`proxy_version` 让换文件后浏览器真的换源。
 *
 * 内部转调 `monitorVisual().video`：`ExportView` 等既有调用方因此自动变安全。
 */
export function monitorSrc(media: MonitorMedia | null | undefined): string {
  return monitorVisual(media).video;
}
