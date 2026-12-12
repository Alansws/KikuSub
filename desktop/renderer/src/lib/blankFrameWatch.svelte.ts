/**
 * 核对台「黑屏兜底计时」（从 `ReviewView.svelte` 抽出，2026-12-12 · C2 §2.5）。
 *
 * 为什么必须抽：`ReviewView.svelte` 已贴着大文件预算（1762 / 1769），而视频停滞恢复
 * （seekGate / videoHealth）还要往同一个组件里接线。这段计时自成一个生命周期
 * （换片 / 换源即重置、首帧即作废、卸载即清），抽出来既不改变行为，也腾出预算。
 *
 * 行为与原 `$effect` 完全一致：
 * - 计时从「拿到媒体 / 切到代理」开始，**不挂 `loadedmetadata`**——容器卡死时它可能永远不触发；
 * - 元素上已经有解好的帧（复看 / 切回核对台）就不重新计时；
 * - 首帧（`loadeddata` 且 `videoWidth > 0`）一到立刻作废，慢盘误判最多闪一下；
 * - 卸载 / 依赖变化时清掉定时器，暂停态不留唤醒源。
 */

import { BLANK_FRAME_TIMEOUT_MS, hasDecodedFrame, needsBlankFrameWatch } from './videoFallback';

/** 计时只需要媒体上这三项（不绑 `MediaInfo` 全量类型，便于单测夹具）。 */
export interface BlankFrameMedia {
  has_video?: boolean;
  proxy_reason?: string;
  proxy_ready?: boolean;
}

export interface BlankFrameWatchDeps {
  getVideo: () => HTMLVideoElement | null;
  getMedia: () => BlankFrameMedia | null | undefined;
  /** 当前 `<video>` 的 src：换片 / 代理就绪换源都要重新计时。 */
  getSrc: () => string;
  /** 计时重置时顺带清掉宿主自己的「已失败」标记。 */
  onReset?: () => void;
}

export function useBlankFrameWatch(deps: BlankFrameWatchDeps) {
  let decoded = $state(false);
  let timedOut = $state(false);
  let timer: number | undefined;

  function stopTimer(): void {
    if (timer !== undefined) {
      clearTimeout(timer);
      timer = undefined;
    }
  }

  $effect(() => {
    void deps.getSrc();
    const media = deps.getMedia();
    const video = deps.getVideo();
    // 复看 / 切回核对台时元素可能已经缓存了解好的帧，不要重新开计时。
    const decodedNow = Boolean(video && hasDecodedFrame(video.readyState, video.videoWidth));
    deps.onReset?.();
    decoded = decodedNow;
    timedOut = false;
    stopTimer();
    if (
      media &&
      !decodedNow &&
      needsBlankFrameWatch({
        hasMedia: true,
        hasVideo: Boolean(media.has_video),
        proxyReason: media.proxy_reason ?? '',
        proxyReady: Boolean(media.proxy_ready),
      })
    ) {
      timer = window.setTimeout(() => {
        timer = undefined;
        if (!decoded) timedOut = true;
      }, BLANK_FRAME_TIMEOUT_MS);
    }
    return stopTimer;
  });

  return {
    get decoded(): boolean {
      return decoded;
    },
    get timedOut(): boolean {
      return timedOut;
    },
    /**
     * 首帧真的出来了：作废计时与提示。
     *
     * 返回是否真的解出了画面（`videoWidth === 0` 说明容器读到了但视频轨道解不出来，
     * 仍要按黑屏处理，调用方不能据此清掉 `failed`）。
     */
    firstFrame(el: HTMLVideoElement): boolean {
      if (!hasDecodedFrame(el.readyState, el.videoWidth)) return false;
      decoded = true;
      timedOut = false;
      stopTimer();
      return true;
    },
    /** `<video>` 报错：计时作废（提示改由 `videoGateState()` 的 failed 分支负责）。 */
    failed(): void {
      stopTimer();
    },
    /** 卸载 / 手动取消。 */
    cancel: stopTimer,
  };
}
