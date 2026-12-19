/**
 * 核对台精听模式状态（浓缩播放 / 单句自动暂停）。
 *
 * 独立于 `ReviewView.svelte` 与 `store.svelte.ts`，避免消耗大文件行数预算。
 */
import { evaluateCondensedStep } from './condensedPlayback';
import { app, play } from './store.svelte';

export const condensed = $state({
  skipSilence: false,
  autoPauseAfterCue: false,
});

const SEEK_STUCK_GUARD_MS = 1200;
const SAME_TARGET_COOLDOWN_MS = 600;

let lastTickTime = 0;
let pausedCueId: string | null = null;
let lastSeekAt = 0;
let lastSeekTarget: number | null = null;
let seekingTarget: number | null = null;
let seekStartedAt = 0;
let trackedMediaId = '';
let trackedSeekNonce = 0;

export function toggleSkipSilence(): void {
  condensed.skipSilence = !condensed.skipSilence;
  seekingTarget = null;
  seekStartedAt = 0;
  lastSeekAt = 0;
  lastSeekTarget = null;
}

export function toggleAutoPause(): void {
  condensed.autoPauseAfterCue = !condensed.autoPauseAfterCue;
  pausedCueId = null;
  seekingTarget = null;
  seekStartedAt = 0;
  lastSeekAt = 0;
  lastSeekTarget = null;
}

export function resetCondensedTracking(time = 0): void {
  lastTickTime = time;
  pausedCueId = null;
  seekingTarget = null;
  seekStartedAt = 0;
  lastSeekAt = 0;
  lastSeekTarget = null;
}

/**
 * 由 `createPlayheadTracker` 在每帧正常播放时调用。
 * 返回 `true` 表示本帧已执行暂停，tracker 应结束本帧后续处理。
 */
export function stepCondensedPlayback(
  time: number,
  video: HTMLVideoElement,
  seekTo: (target: number, onLanded?: () => void) => void,
): boolean {
  const mid = app.media?.id ?? '';
  if (mid !== trackedMediaId) {
    trackedMediaId = mid;
    trackedSeekNonce = play.seekNonce;
    resetCondensedTracking(time);
  } else if (play.seekNonce !== trackedSeekNonce) {
    trackedSeekNonce = play.seekNonce;
    resetCondensedTracking(time);
  }

  if (!condensed.skipSilence && !condensed.autoPauseAfterCue) {
    lastTickTime = time;
    pausedCueId = null;
    return false;
  }

  // 原生解码器仍在 seek 时绝不二次下发 currentTime 写操作
  if (video.seeking) return false;

  // 在途浓缩 seek 锁：等待上次 seek 的 onLanded 落点回执
  if (seekingTarget !== null) {
    if (
      Math.abs(time - seekingTarget) <= 0.35 ||
      performance.now() - seekStartedAt > SEEK_STUCK_GUARD_MS
    ) {
      seekingTarget = null;
    } else {
      return false;
    }
  }

  const res = evaluateCondensedStep({
    time,
    lastTime: lastTickTime,
    cues: app.cues,
    skipSilence: condensed.skipSilence,
    autoPauseAfterCue: condensed.autoPauseAfterCue,
    pausedCueId,
  });
  lastTickTime = time;

  if (res.action === 'pause') {
    pausedCueId = res.cueId;
    video.pause();
    play.time = res.stopAt;
    play.playing = false;
    if ('stalled' in play) play.stalled = false;
    play.stopAt = 0;
    return true;
  }

  pausedCueId = res.nextPausedCueId;
  if (res.action === 'seek') {
    const now = performance.now();
    const sameTargetCooling =
      lastSeekTarget !== null &&
      Math.abs(res.target - lastSeekTarget) < 0.05 &&
      now - lastSeekAt < SAME_TARGET_COOLDOWN_MS;
    if (now - lastSeekAt > 120 && !sameTargetCooling) {
      lastSeekAt = now;
      lastSeekTarget = res.target;
      seekingTarget = res.target;
      seekStartedAt = now;
      lastTickTime = res.target;
      seekTo(res.target, () => {
        if (seekingTarget === res.target) seekingTarget = null;
      });
    }
  }
  return false;
}
