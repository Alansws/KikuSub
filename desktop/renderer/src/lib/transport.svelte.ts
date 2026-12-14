/**
 * 核对台播放传输：逐帧 / 逐秒、暂停与倍速。
 *
 * 为什么单独一个模块：`store.svelte.ts` 有行数预算（红线 11），而 `<video>` 引用只
 * 属于核对屏。`ReviewView.bindVideo()` 把元素交给这里，动作层不需要知道组件内部。
 *
 * 关键约定（2026-11-17 用户要求）：
 * - **高速连按以 `play.time` 为基准**：`seekTo()` 会同步更新 `play.time`，而
 *   `video.currentTime` 在异步 seek 完成前还是旧值；用后者会让连按原地踏步。
 * - 步进前先暂停并清掉 `stopAt`，再走统一 `seekTo()`（不另写 seek 路径）。
 */

import { app, play, seekTo, toast } from './store.svelte';
import { FALLBACK_FPS, normalizeFps, stepFrameTime, stepSecondTime } from './frameStep';
import { COARSE_STEP, KEY_STEP, clampRate, speedLabel, stepRate } from './playbackRate';

export const transport = $state({
  video: null as HTMLVideoElement | null,
  /** 当前倍速；Phase 3 由 1/2/3 调整。 */
  rate: 1,
});

let lastPlaybackActive = false;
let unbindPlaybackActive: (() => void) | null = null;

/** 通知主进程当前是否在播放：播放期间关闭后台节流、暂停即恢复省电（同值去重）。 */
function reportPlaybackActive(active: boolean): void {
  const next = Boolean(active);
  if (next === lastPlaybackActive) return;
  lastPlaybackActive = next;
  window.kikusub?.setPlaybackActive?.(next);
}

/** 绑定 `<video>`：新元素（例如切代理后重建）沿用当前倍速，并向主进程同步播放态。 */
export function attachVideo(node: HTMLVideoElement): void {
  unbindPlaybackActive?.();
  transport.video = node;
  node.playbackRate = transport.rate;
  node.preservesPitch = true;
  const onPlay = () => reportPlaybackActive(true);
  const onStop = () => reportPlaybackActive(false);
  node.addEventListener('play', onPlay);
  node.addEventListener('pause', onStop);
  node.addEventListener('ended', onStop);
  reportPlaybackActive(!node.paused && !node.ended);
  unbindPlaybackActive = () => {
    node.removeEventListener('play', onPlay);
    node.removeEventListener('pause', onStop);
    node.removeEventListener('ended', onStop);
    reportPlaybackActive(false);
  };
}

export function detachVideo(node: HTMLVideoElement): void {
  if (transport.video === node) {
    unbindPlaybackActive?.();
    unbindPlaybackActive = null;
    transport.video = null;
  }
}

function mediaDuration(): number {
  const videoDuration = transport.video?.duration;
  return (
    play.duration ||
    app.media?.duration ||
    (typeof videoDuration === 'number' && Number.isFinite(videoDuration) ? videoDuration : 0) ||
    0
  );
}

function pauseForStep(): void {
  const video = transport.video;
  if (video && !video.paused) video.pause();
  play.playing = false;
  play.stopAt = 0;
}

function requireMedia(): boolean {
  if (app.media) return true;
  toast('先导入媒体', 'warn');
  return false;
}

/**
 * 后退 / 前进一帧。
 *
 * 基准永远是同步更新后的 `play.time`——上一次 `seekTo()` 已经把它写成目标值，
 * 即使视频还在解码，下一次按键也不会读到旧 `currentTime`。
 */
export function stepFrames(direction: -1 | 1): void {
  if (!requireMedia()) return;
  pauseForStep();
  const fps = normalizeFps(app.media?.video_fps) || FALLBACK_FPS;
  seekTo(stepFrameTime(play.time, direction, fps, mediaDuration()));
}

/** 后退 / 前进一秒。 */
export function stepSeconds(direction: -1 | 1): void {
  if (!requireMedia()) return;
  pauseForStep();
  seekTo(stepSecondTime(play.time, direction, mediaDuration()));
}

/** 当前媒体的有效帧率；界面提示用。 */
export function effectiveFps(): number {
  return normalizeFps(app.media?.video_fps) || FALLBACK_FPS;
}

function applyRate(rate: number): void {
  transport.rate = rate;
  const video = transport.video;
  if (video) {
    video.playbackRate = rate;
    // 日语台词变速不变调；Chromium 默认 true，这里显式写死，别依赖默认值。
    video.preservesPitch = true;
  }
}

function playIfPaused(): void {
  const video = transport.video;
  if (video?.paused) void video.play().catch(() => {});
}

/**
 * 播放 / 暂停切换（空格、走带条按钮、菜单、`api_play`）。
 *
 * **乐观写 `play.playing`**：帧泵只在真的需要帧时才跑（暂停态 0fps），所以
 * 「按下暂停」之后可能再也不会有一帧来纠正镜像。镜像一旦停在 true，离开核对台的
 * 守卫（`App.svelte` 切页 effect）就会读到「还在播」，把暂停的视频重新拉起来。
 */
export function togglePlayback(): void {
  const video = transport.video;
  if (!video) return;
  if (video.paused) {
    play.playing = true;
    void video.play().catch(() => {
      play.playing = false;
    });
  } else {
    video.pause();
    play.playing = false;
  }
}

/**
 * 只暂停，不切换（离开核对台时用）。
 *
 * 必须是幂等的：对已暂停的元素再 `pause()` 什么都不发生。用 `play.playing` 做前置
 * 条件只会把「镜像说谎」变成「自己开播」——现场就是点左下角「风格校准」时暂停着的
 * 片子自己开始播。
 */
export function pausePlayback(): void {
  const video = transport.video;
  if (video && !video.paused) video.pause();
  play.playing = false;
  play.stopAt = 0;
}

/**
 * 设成任意倍速（2026-12-11：档位表改成连续区间 0.25×–4×）。
 *
 * **不 `requireMedia()`**：没有媒体时也该能先把倍速摆好，`attachVideo()` 会在
 * 视频元素回来时把当前值带上——否则「先调速度、再导片」这条路直接断掉。
 * `notify` 由调用方给：滑杆 `oninput` 每帧都触发，那里 toast 会刷屏。
 */
export function setRate(rate: number, opts: { notify?: boolean } = {}): void {
  applyRate(clampRate(rate));
  if (opts.notify) toast(`倍速 ${speedLabel(transport.rate)}`);
}

/** 降一档倍速（`−0.1`）并播放。 */
export function speedDown(): void {
  if (!requireMedia()) return;
  setRate(stepRate(transport.rate, -KEY_STEP), { notify: true });
  playIfPaused();
}

/** 升一档倍速（`+0.1`）并播放。 */
export function speedUp(): void {
  if (!requireMedia()) return;
  setRate(stepRate(transport.rate, KEY_STEP), { notify: true });
  playIfPaused();
}

/** 粗调降（`⇧1`，`−0.5`）并播放。 */
export function speedDownCoarse(): void {
  if (!requireMedia()) return;
  setRate(stepRate(transport.rate, -COARSE_STEP), { notify: true });
  playIfPaused();
}

/** 粗调升（`⇧3`，`+0.5`）并播放。 */
export function speedUpCoarse(): void {
  if (!requireMedia()) return;
  setRate(stepRate(transport.rate, COARSE_STEP), { notify: true });
  playIfPaused();
}

/** 暂停并保留当前倍速。 */
export function pauseSpeed(): void {
  const video = transport.video;
  if (video && !video.paused) video.pause();
  play.playing = false;
}

/** 归 1×；换片时用 `notify=false` 静默复位。 */
export function resetRate(notify = true): void {
  setRate(1, { notify });
}
