/**
 * 视频监看区关键帧 PTS 索引响应式加载与缓存器。
 *
 * 按 `${mediaId}|${useProxy ? '1' : '0'}|${proxyVersion}` 缓存（上限 12 条）；
 * 换片、代理就绪或切换外部监看源时自动重拉；请求失败静默降级为 `[]`。
 */

import { api } from './api';

const MAX_CACHE = 12;

export interface StageKeyframesSyncArgs {
  mediaId: string;
  useProxy: boolean;
  proxyVersion: string;
  hasVisualVideo: boolean;
}

export function createStageKeyframesLoader() {
  let list = $state<number[]>([]);
  let currentKey = '';
  let reqSeq = 0;
  const cache = new Map<string, number[]>();

  function remember(key: string, values: number[]): void {
    if (cache.size >= MAX_CACHE && !cache.has(key)) {
      const oldest = cache.keys().next().value;
      if (oldest !== undefined) cache.delete(oldest);
    }
    cache.set(key, values);
  }

  function sync(args: StageKeyframesSyncArgs): void {
    if (!args.mediaId || !args.hasVisualVideo) {
      reqSeq += 1;
      currentKey = '';
      list = [];
      return;
    }
    const key = `${args.mediaId}|${args.useProxy ? '1' : '0'}|${args.proxyVersion}`;
    if (key === currentKey) return;
    currentKey = key;

    const hit = cache.get(key);
    if (hit) {
      list = hit;
      return;
    }

    list = [];
    const seq = ++reqSeq;
    api
      .keyframes(args.mediaId, args.useProxy)
      .then((res) => {
        if (seq !== reqSeq) return;
        const kfs = Array.isArray(res?.keyframes) ? res.keyframes : [];
        if (kfs.length > 0) remember(key, kfs);
        list = kfs;
      })
      .catch(() => {
        if (seq !== reqSeq) return;
        list = [];
      });
  }

  return {
    get list() {
      return list;
    },
    sync,
  };
}
