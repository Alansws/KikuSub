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

let lastTickTime = 0;
let pausedCueId: string | null = null;
let lastSeekAt = 0;

export function toggleSkipSilence(): void {
  condensed.skipSilence = !condensed.skipSilence;
}

export function toggleAutoPause(): void {
  condensed.autoPauseAfterCue = !condensed.autoPauseAfterCue;
  pausedCueId = null;
}

export function resetCondensedTracking(time = 0): void {
  lastTickTime = time;
  pausedCueId = null;
}

/**
 * 由 `createPlayheadTracker` 在每帧正常播放时调用。
 * 返回 `true` 表示本帧已执行暂停，tracker 应结束本帧后续处理。
 */
export function stepCondensedPlayback(
  time: number,
  video: HTMLVideoElement,
  seekTo: (target: number) => void,
): boolean {
  if (!condensed.skipSilence && !condensed.autoPauseAfterCue) {
    lastTickTime = time;
    pausedCueId = null;
    return false;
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
    if (now - lastSeekAt > 180) {
      lastSeekAt = now;
      lastTickTime = res.target;
      seekTo(res.target);
    }
  }
  return false;
}
