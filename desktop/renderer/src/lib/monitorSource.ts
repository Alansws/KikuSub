/**
 * 核对台 `<video>` 的流地址。
 *
 * 为什么单独一个文件：`mediaPath.ts` 被 `node --test` 直接加载（零运行时相对
 * 导入），而这里要用 `mediaUrl()`——它来自 `api.ts`，后者会拖进 `.svelte.ts`
 * 的 runes，Node 的测试加载器吃不下。
 */

import { mediaUrl } from './api';

/**
 * 有监看来源（缓存代理 / 用户指定的文件）就走 `?proxy=1`，否则播原片。
 * `proxy_version` 让换文件后浏览器真的换源。
 */
export function monitorSrc(
  media: { id: string; proxy_ready: boolean; proxy_version?: string } | null | undefined,
): string {
  return media ? mediaUrl(media.id, Boolean(media.proxy_ready), media.proxy_version) : '';
}
