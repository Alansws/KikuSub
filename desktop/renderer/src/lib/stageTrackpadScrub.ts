/**
 * 视频监看区 IINA 风格触控板双指横滑关键帧擦洗状态机。
 *
 * 零运行时相对导入：`desktop/test/stageTrackpadScrub.test.mjs` 用 `node --test` 直接加载本文件。
 *
 * 核心机制：
 * 1. 手势起始轴向锁：`|deltaX| >= |deltaY| * 1.15 && |deltaX| >= 0.5` 锁定 `'horizontal'`；
 *    纵向滑动放行且本次手势结束前不再误触发。
 * 2. 符号对齐 IINA：macOS 自然滚动下双指右滑 `deltaX < 0`，取 `TRACKPAD_SCRUB_SIGN = -1`
 *    映射为 `dx > 0` 快进、左滑快退。
 * 3. 方向性穿越吸附：右滑只跳到大于 `displayedTime` 的最大 `kf <= virtualTime`；
 *    左滑只跳到小于 `displayedTime` 的最小 `kf >= virtualTime`；绝不逆向回跳。
 * 4. +1ms 微前移防跌回：预览 seek 对 `kf > 0` 写入 `min(duration, kf + KEYFRAME_SEEK_EPSILON)`，
 *    避免浮点舍入比真实 PTS 小 0.3µs 导致 Chromium 跌回上一 GOP 重解 200+ 帧。
 * 5. 惯性尾段截断 + cooldown 吸收/反转唤醒：连续低幅衰减 ≥ 4 帧后立即收口，
 *    吸收同向衰减尾帧；方向反转或明显加速立即重新唤醒。
 * 6. 大 GOP 内微调兜底：若本次手势全程未跨过关键帧，收口时对 `virtualTime` 做精确落点。
 */

/** macOS 自然滚动下 Chromium deltaX 与 IINA scrollingDeltaX 相反。 */
export const TRACKPAD_SCRUB_SIGN = -1;
/** 预览关键帧 seek 微前移（1ms < 240fps 帧间隔 4.17ms），保证 >= 真实 PTS 不跌回上一 GOP。 */
export const KEYFRAME_SEEK_EPSILON = 0.001;
/** 关键帧单飞最小间隔（~30fps）。 */
export const KEYFRAME_SCRUB_MIN_INTERVAL_MS = 32;

const GESTURE_IDLE_MS = 180;
const COOLDOWN_MS = 120;
const HUD_HIDE_DELAY_MS = 600;
const AXIS_LOCK_RATIO = 1.15;
const FALLBACK_STEP_SEC = 0.5;
const DIR_EPS = 1e-4;

export interface ScrubHudState {
  targetTime: number;
  deltaSec: number;
  keyframe: boolean;
}

export interface WheelLike {
  deltaX: number;
  deltaY: number;
  ctrlKey?: boolean;
  metaKey?: boolean;
}

export interface StageTrackpadScrubberDeps {
  getDuration: () => number;
  getTime: () => number;
  getPlaying: () => boolean;
  getKeyframes: () => readonly number[];
  onBegin?: () => void;
  onEnd?: () => void;
  pause: () => void;
  resume: () => void;
  setTime: (t: number) => void;
  seekKeyframe: (t: number) => void;
  seekFallback: (t: number) => void;
  commitSeek: (t: number, onLanded: () => void) => void;
  onFinish?: (t: number) => void;
  onHud?: (hud: ScrubHudState | null) => void;
  now?: () => number;
}

export interface StageTrackpadScrubber {
  onWheel(e: WheelLike): boolean;
  cancel(): void;
  readonly active: boolean;
}

function clamp(v: number, lo: number, hi: number): number {
  return v < lo ? lo : v > hi ? hi : v;
}

function pad2(n: number): string {
  return String(n).padStart(2, '0');
}

/** 格式化 OSD 偏移量：`<60s` 为 `+12.4s`，`60..3599s` 为 `+1:15`，`>=3600s` 为 `+1:02:05`。 */
export function formatScrubDelta(deltaSec: number): string {
  if (!Number.isFinite(deltaSec) || Math.abs(deltaSec) < 0.05) return '';
  const sign = deltaSec > 0 ? '+' : '-';
  const abs = Math.abs(deltaSec);
  if (abs < 60) {
    return `${sign}${abs.toFixed(1)}s`;
  }
  const total = Math.round(abs);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  if (h > 0) {
    return `${sign}${h}:${pad2(m)}:${pad2(s)}`;
  }
  return `${sign}${m}:${pad2(s)}`;
}

/** 二分查找最接近 `target` 的关键帧索引；空数组返回 -1。 */
export function nearestKeyframeIndex(keyframes: readonly number[], target: number): number {
  const n = keyframes.length;
  if (n === 0) return -1;
  let lo = 0;
  let hi = n - 1;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (keyframes[mid] < target) lo = mid + 1;
    else hi = mid;
  }
  if (lo > 0 && Math.abs(keyframes[lo - 1] - target) <= Math.abs(keyframes[lo] - target)) {
    return lo - 1;
  }
  return lo;
}

/** 二分找最大索引 i 满足 keyframes[i] <= target；若无返回 -1。 */
function lastIndexLe(keyframes: readonly number[], target: number): number {
  let lo = 0;
  let hi = keyframes.length - 1;
  let ans = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (keyframes[mid] <= target + 1e-6) {
      ans = mid;
      lo = mid + 1;
    } else {
      hi = mid - 1;
    }
  }
  return ans;
}

/** 二分找最小索引 i 满足 keyframes[i] >= target；若无返回 -1。 */
function firstIndexGe(keyframes: readonly number[], target: number): number {
  let lo = 0;
  let hi = keyframes.length - 1;
  let ans = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (keyframes[mid] >= target - 1e-6) {
      ans = mid;
      hi = mid - 1;
    } else {
      lo = mid + 1;
    }
  }
  return ans;
}

/**
 * 方向性穿越关键帧吸附（绝不逆向回跳）。
 * - `dir === 1`：找最大 `kf <= virtualTime`，且严格大于 `displayedTime`。
 * - `dir === -1`：找最小 `kf >= virtualTime`，且严格小于 `displayedTime`。
 */
export function stepDirectionalKeyframe(
  keyframes: readonly number[],
  virtualTime: number,
  displayedTime: number,
  dir: -1 | 1,
  duration: number,
): { time: number; index: number } | null {
  const n = keyframes.length;
  if (n === 0) return null;

  if (dir === 1) {
    if (virtualTime >= duration - 1e-4) {
      const last = n - 1;
      if (keyframes[last] > displayedTime + DIR_EPS) {
        return { time: keyframes[last], index: last };
      }
      return null;
    }
    const idx = lastIndexLe(keyframes, virtualTime);
    if (idx < 0) return null;
    const kf = keyframes[idx];
    if (kf > displayedTime + DIR_EPS) {
      return { time: kf, index: idx };
    }
    return null;
  }

  // dir === -1
  if (virtualTime <= 1e-4) {
    if (displayedTime > DIR_EPS) {
      return { time: keyframes[0] <= 0.05 ? keyframes[0] : 0, index: 0 };
    }
    return null;
  }
  const idx = firstIndexGe(keyframes, virtualTime);
  if (idx < 0) return null;
  const kf = keyframes[idx];
  if (kf < displayedTime - DIR_EPS) {
    return { time: kf, index: idx };
  }
  return null;
}

export function createStageTrackpadScrubber(deps: StageTrackpadScrubberDeps): StageTrackpadScrubber {
  const now =
    deps.now ?? (() => (typeof performance !== 'undefined' ? performance.now() : Date.now()));

  type Axis = 'pending' | 'horizontal' | 'vertical' | 'cooldown';
  let axis: Axis = 'pending';
  let active = false;
  let wasPlaying = false;
  let sessionSeq = 0;
  let lastEventAt = 0;
  let hasLastEvent = false;

  let startTime = 0;
  let virtualTime = 0;
  let displayedTime = 0;
  let lastKfIndex = -1;
  let jumpedKeyframe = false;

  let lastAbsX = 0;
  let lastSign = 0;
  let decayCount = 0;

  let idleTimer: ReturnType<typeof setTimeout> | undefined;
  let cooldownTimer: ReturnType<typeof setTimeout> | undefined;
  let hudTimer: ReturnType<typeof setTimeout> | undefined;

  function clearIdle(): void {
    if (idleTimer !== undefined) {
      clearTimeout(idleTimer);
      idleTimer = undefined;
    }
  }

  function clearCooldown(): void {
    if (cooldownTimer !== undefined) {
      clearTimeout(cooldownTimer);
      cooldownTimer = undefined;
    }
  }

  function clearHudTimer(): void {
    if (hudTimer !== undefined) {
      clearTimeout(hudTimer);
      hudTimer = undefined;
    }
  }

  function scheduleHudHide(): void {
    clearHudTimer();
    hudTimer = setTimeout(() => {
      hudTimer = undefined;
      if (!active) deps.onHud?.(null);
    }, HUD_HIDE_DELAY_MS);
  }

  function armCooldown(): void {
    clearCooldown();
    cooldownTimer = setTimeout(() => {
      cooldownTimer = undefined;
      if (axis === 'cooldown') {
        axis = 'pending';
        decayCount = 0;
        lastAbsX = 0;
        lastSign = 0;
      }
    }, COOLDOWN_MS);
  }

  function finish(enterCooldown: boolean): void {
    clearIdle();
    if (!active) return;
    const token = sessionSeq;
    const resumeAfter = wasPlaying;
    const finalTime = jumpedKeyframe ? displayedTime : virtualTime;

    active = false;
    wasPlaying = false;
    axis = enterCooldown ? 'cooldown' : 'pending';
    if (enterCooldown) {
      armCooldown();
    } else {
      decayCount = 0;
      lastAbsX = 0;
      lastSign = 0;
    }

    deps.setTime(finalTime);
    deps.onHud?.({
      targetTime: finalTime,
      deltaSec: finalTime - startTime,
      keyframe: jumpedKeyframe,
    });
    deps.commitSeek(finalTime, () => {
      if (token !== sessionSeq) return;
      deps.onEnd?.();
      if (resumeAfter) deps.resume();
    });
    deps.onFinish?.(finalTime);
    scheduleHudHide();
  }

  function armIdle(): void {
    clearIdle();
    idleTimer = setTimeout(() => {
      idleTimer = undefined;
      finish(false);
    }, GESTURE_IDLE_MS);
  }

  function beginSession(duration: number): void {
    sessionSeq += 1;
    clearHudTimer();
    clearCooldown();
    active = true;
    wasPlaying = deps.getPlaying();
    startTime = clamp(deps.getTime(), 0, duration);
    virtualTime = startTime;
    displayedTime = startTime;
    lastKfIndex = -1;
    jumpedKeyframe = false;
    lastAbsX = 0;
    lastSign = 0;
    decayCount = 0;
    deps.onBegin?.();
    if (wasPlaying) deps.pause();
  }

  function cancel(): void {
    sessionSeq += 1;
    clearIdle();
    clearCooldown();
    clearHudTimer();
    const wasActive = active;
    active = false;
    wasPlaying = false;
    axis = 'pending';
    lastAbsX = 0;
    lastSign = 0;
    decayCount = 0;
    jumpedKeyframe = false;
    if (wasActive) deps.onEnd?.();
    deps.onHud?.(null);
  }

  function onWheel(e: WheelLike): boolean {
    if (e.ctrlKey || e.metaKey) return false;
    const duration = deps.getDuration();
    if (!Number.isFinite(duration) || duration <= 0) return false;

    const absX = Math.abs(e.deltaX);
    const absY = Math.abs(e.deltaY);
    if (absX === 0) return false;

    const tNow = now();
    const dtMs = hasLastEvent ? tNow - lastEventAt : Infinity;
    hasLastEvent = true;
    lastEventAt = tNow;

    const dx = TRACKPAD_SCRUB_SIGN * e.deltaX;
    const sign = dx > 0 ? 1 : -1;

    if (axis === 'cooldown') {
      const reversed = lastSign !== 0 && sign !== lastSign;
      const accelerated = absX > Math.max(2.5, lastAbsX * 1.8);
      if (!reversed && !accelerated && absX <= Math.max(1.2, lastAbsX + 0.5)) {
        lastAbsX = absX;
        armCooldown();
        return true;
      }
      // 反向或明显加速 → 立即唤醒进入新一轮擦洗
      axis = 'horizontal';
      beginSession(duration);
    } else if (dtMs > GESTURE_IDLE_MS && !active) {
      axis = 'pending';
    }

    if (axis === 'vertical') return false;

    if (axis === 'pending') {
      if (absY > absX * AXIS_LOCK_RATIO) {
        axis = 'vertical';
        return false;
      }
      if (absX >= absY * AXIS_LOCK_RATIO && absX >= 0.5) {
        axis = 'horizontal';
        beginSession(duration);
      } else {
        return false;
      }
    }

    // axis === 'horizontal'
    if (!active) beginSession(duration);

    // 惯性尾段检测：低幅且连续单调衰减 ≥ 4 帧 → 立即收口并吸收尾帧
    if (absX < 1.0 && lastSign === sign && absX <= lastAbsX + 0.05) {
      decayCount += 1;
    } else {
      decayCount = 0;
    }
    lastAbsX = absX;
    lastSign = sign;

    if (decayCount >= 4) {
      finish(true);
      return true;
    }

    const baseSecPerPx = clamp(duration / 900, 0.035, 0.22);
    const speedBoost = 1 + Math.min(1.8, Math.abs(dx) / 48);
    const deltaT = dx * baseSecPerPx * speedBoost;
    virtualTime = clamp(virtualTime + deltaT, 0, duration);

    const keyframes = deps.getKeyframes();
    if (keyframes.length > 0) {
      const hit = stepDirectionalKeyframe(keyframes, virtualTime, displayedTime, sign, duration);
      if (hit && hit.index !== lastKfIndex) {
        displayedTime = hit.time;
        lastKfIndex = hit.index;
        jumpedKeyframe = true;
        const previewT = hit.time > 0 ? Math.min(duration, hit.time + KEYFRAME_SEEK_EPSILON) : 0;
        deps.seekKeyframe(previewT);
        deps.setTime(hit.time);
      }
    } else if (Math.abs(virtualTime - displayedTime) >= FALLBACK_STEP_SEC) {
      displayedTime = virtualTime;
      deps.seekFallback(virtualTime);
      deps.setTime(virtualTime);
    }

    const hudTarget = jumpedKeyframe ? displayedTime : virtualTime;
    deps.onHud?.({
      targetTime: hudTarget,
      deltaSec: hudTarget - startTime,
      keyframe: jumpedKeyframe,
    });
    armIdle();
    return true;
  }

  return {
    onWheel,
    cancel,
    get active() {
      return active;
    },
  };
}
