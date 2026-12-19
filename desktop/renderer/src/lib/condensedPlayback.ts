/**
 * 浓缩播放（跳过长静音段）与单句自动暂停（Auto-Pause）的纯逻辑控制器。
 *
 * 借鉴 asbplayer 的精听工作流，零 Svelte/DOM 依赖，可直接由 `node --test` 验证。
 */

export interface CondensedCue {
  id?: string | number;
  start: number;
  end: number;
}

function cueKey(cue: CondensedCue): string {
  return cue.id != null ? String(cue.id) : `${cue.start}:${cue.end}`;
}

export interface CondensedStepInput {
  time: number;
  lastTime: number;
  cues: readonly CondensedCue[];
  skipSilence: boolean;
  autoPauseAfterCue: boolean;
  pausedCueId: string | null;
}

export type CondensedStepResult =
  | { action: 'none'; nextPausedCueId: string | null }
  | { action: 'pause'; stopAt: number; cueId: string }
  | { action: 'seek'; target: number; nextPausedCueId: string | null };

export const MIN_SILENCE_GAP_SEC = 0.6;
export const PRE_CUE_LEAD_SEC = 0.1;
const CUE_END_EPSILON = 0.02;

const LOOKBACK_WINDOW = 64;
const LINEAR_SCAN_THRESHOLD = 32;

/** 返回首个满足 `cues[i].start > limit` 的下标（假设按 `start` 非降序）。 */
function upperBoundStart(cues: readonly CondensedCue[], limit: number): number {
  let lo = 0;
  let hi = cues.length;
  while (lo < hi) {
    const mid = (lo + hi) >>> 1;
    if (cues[mid].start <= limit) lo = mid + 1;
    else hi = mid;
  }
  return lo;
}

function findCueEnd(cues: readonly CondensedCue[], id: string, hintIdx: number): number | null {
  const start = Math.max(0, hintIdx - LOOKBACK_WINDOW);
  const end = Math.min(cues.length, hintIdx + 4);
  for (let i = start; i < end; i += 1) {
    if (cueKey(cues[i]) === id) return cues[i].end;
  }
  for (let i = 0; i < cues.length; i += 1) {
    if (cueKey(cues[i]) === id) return cues[i].end;
  }
  return null;
}

/**
 * 根据当前播放时间与上一帧时间，决定是否触发「单句末自动暂停」或「跳过静音段」。
 */
export function evaluateCondensedStep(input: CondensedStepInput): CondensedStepResult {
  const { time, lastTime, cues, skipSilence, autoPauseAfterCue, pausedCueId } = input;
  if (!cues.length || (!skipSilence && !autoPauseAfterCue)) {
    return { action: 'none', nextPausedCueId: null };
  }

  const useBinary = cues.length > LINEAR_SCAN_THRESHOLD;
  const timeUpper = useBinary ? upperBoundStart(cues, time) : cues.length;

  // 若用户已从上次自动暂停的句末继续播放并离开该句边界，则清除防重入标记
  let nextPausedCueId = pausedCueId;
  if (pausedCueId) {
    const prevEnd = useBinary
      ? findCueEnd(cues, pausedCueId, timeUpper)
      : (cues.find((c) => cueKey(c) === pausedCueId)?.end ?? null);
    if (prevEnd === null || Math.abs(time - prevEnd) > 0.12) {
      nextPausedCueId = null;
    }
  }

  // 1. 单句自动暂停：刚越过某句末尾（允许从句内跨过边界）
  if (autoPauseAfterCue && time >= lastTime) {
    let lo = useBinary ? Math.max(0, timeUpper - LOOKBACK_WINDOW) : 0;
    if (useBinary) {
      while (lo > 0 && cues[lo - 1].end >= time - 0.35) lo -= 1;
    }
    const hi = useBinary ? timeUpper : cues.length;
    for (let i = lo; i < hi; i += 1) {
      const cue = cues[i];
      const key = cueKey(cue);
      if (key === nextPausedCueId) continue;
      if (lastTime < cue.end - CUE_END_EPSILON && time >= cue.end - CUE_END_EPSILON && time <= cue.end + 0.35) {
        return { action: 'pause', stopAt: cue.end, cueId: key };
      }
    }
  }

  // 2. 浓缩播放：当前不在任何字幕区间内，且距离下一句超过 0.6s 时跳到下一句前 0.1s
  if (skipSilence) {
    const leadLimit = time + PRE_CUE_LEAD_SEC + 0.03;
    if (useBinary) {
      const upper = upperBoundStart(cues, leadLimit);
      let insideCue = false;
      for (let i = upper - 1; i >= 0; i -= 1) {
        const cue = cues[i];
        if (time >= cue.start - PRE_CUE_LEAD_SEC - 0.03 && time <= cue.end + CUE_END_EPSILON) {
          insideCue = true;
          break;
        }
        if (upper - i > LOOKBACK_WINDOW && cue.end < time - CUE_END_EPSILON) {
          break;
        }
      }
      const nextCue = upper < cues.length ? cues[upper] : null;
      if (!insideCue && nextCue && nextCue.start - time > MIN_SILENCE_GAP_SEC) {
        const target = Math.max(time, nextCue.start - PRE_CUE_LEAD_SEC);
        return { action: 'seek', target, nextPausedCueId };
      }
    } else {
      let insideCue = false;
      let nextCue: CondensedCue | null = null;
      for (let i = 0; i < cues.length; i += 1) {
        const cue = cues[i];
        if (time >= cue.start - PRE_CUE_LEAD_SEC - 0.03 && time <= cue.end + CUE_END_EPSILON) {
          insideCue = true;
          break;
        }
        if (cue.start > time && (!nextCue || cue.start < nextCue.start)) {
          nextCue = cue;
        }
      }
      if (!insideCue && nextCue && nextCue.start - time > MIN_SILENCE_GAP_SEC) {
        const target = Math.max(time, nextCue.start - PRE_CUE_LEAD_SEC);
        return { action: 'seek', target, nextPausedCueId };
      }
    }
  }

  return { action: 'none', nextPausedCueId };
}
