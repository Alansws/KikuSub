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

/**
 * 根据当前播放时间与上一帧时间，决定是否触发「单句末自动暂停」或「跳过静音段」。
 */
export function evaluateCondensedStep(input: CondensedStepInput): CondensedStepResult {
  const { time, lastTime, cues, skipSilence, autoPauseAfterCue, pausedCueId } = input;
  if (!cues.length || (!skipSilence && !autoPauseAfterCue)) {
    return { action: 'none', nextPausedCueId: null };
  }

  // 若用户已从上次自动暂停的句末继续播放并离开该句边界，则清除防重入标记
  let nextPausedCueId = pausedCueId;
  if (pausedCueId) {
    const prevCue = cues.find((c) => cueKey(c) === pausedCueId);
    if (!prevCue || Math.abs(time - prevCue.end) > 0.12) {
      nextPausedCueId = null;
    }
  }

  // 1. 单句自动暂停：刚越过某句末尾（允许从句内跨过边界）
  if (autoPauseAfterCue && time >= lastTime) {
    for (let i = 0; i < cues.length; i += 1) {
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

  return { action: 'none', nextPausedCueId };
}
