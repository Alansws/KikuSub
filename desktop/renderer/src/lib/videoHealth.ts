/**
 * 视频停滞看门狗 + 分级恢复（2026-12-13 Q3 · Audio-First 窄范围守护）。
 *
 * 为什么不能只看 `video.currentTime`：用户报障的典型现象是「字幕跟着走、画面不动」——
 * 此时解码时钟还在推进，`currentTime` 一直在涨，单看它永远判「正常」。所以判活是
 * **双轨**的：`currentTime` 必须前进，且 `getVideoPlaybackQuality().totalVideoFrames`
 * 必须真的增加过。只有「时间在走、帧数不动」才抓得住合成层/解码器停住。
 *
 * 纯状态机：不碰 DOM、不读时钟（`now` 由采样方给），`node --test` 用假时钟驱动。
 * 恢复动作由调用方执行（无音频代价合成层重排 nudge / reload），本模块只负责
 * 「什么时候该做什么」以及「reload 后要恢复到哪」（`state.resume`，含 `playbackRate`）。
 *
 * 分级恢复（阈值全部可注入，测试锁死）：
 *
 * ```
 * 正常 ──2.5s 无有效推进──▶ nudge（无音频代价重排）──2.5s 仍不动──▶ reload ──2 次无效──▶ give-up
 * ```
 *
 * 五条不可违反的 Audio-First 红线：
 * - **纯音频永不介入**：`!hasVideo` 一律复位并返回 `none`（纯音频不存在画面冻结）；
 * - **不可见 / 失焦 / 封面图 / 关画面一律停表**：`paused / ended / hidden / visible===false` 一律复位；
 * - **回跳自愈**：`currentTime < lastTime - backwardJumpEpsilon` 立刻重建基线并判健康，
 *   绝不让旧高位毒化 `lastTime` 导致连环误杀；
 * - `seeking` 宽限 4 秒、`readyState < 2` 宽限 6 秒，宽限内只报「缓冲中」，不判停滞；
 * - `give-up` 之后停止自动重试（避免死循环），由用户手动处理。
 */

export type HealthAction = 'none' | 'nudge' | 'reload' | 'give-up';

export interface VideoHealthSample {
  now: number;
  paused: boolean;
  ended: boolean;
  seeking: boolean;
  readyState: number;
  currentTime: number;
  /** 视频总解码帧数（`video.getVideoPlaybackQuality()?.totalVideoFrames`）。 */
  videoFrames?: number;
  hasVideo: boolean;
  hidden: boolean;
  /** 画面实际可见（未关监看舞台、未盖封面图）；缺省视为 true。 */
  visible?: boolean;
  /** 媒体时长（秒）。 */
  duration?: number;
  /** 当前倍速：reload 后要原样恢复（`video.load()` 会重置成 1.0）。 */
  playbackRate?: number;
}

export interface VideoHealthThresholds {
  /** `currentTime` 前进多少才算「动了」；要小于 30fps 一帧（0.033）。 */
  progressEpsilon: number;
  /** 回跳判定阈值：当前时间比上次基线早超过该值即视为回跳/重播，立刻自愈重建基线。 */
  backwardJumpEpsilon: number;
  /** 多久没有有效推进就触发第 1 级无音频代价合成层 nudge。 */
  stallMs: number;
  /** nudge 之后再等多久仍不动就升级 reload。 */
  reloadMs: number;
  /** seek 宽限：seek 期间画面本来就不动。 */
  seekingGraceMs: number;
  /** 缓冲宽限：`readyState < 2` 时只提示，不 reload。 */
  bufferingGraceMs: number;
  /** 连续 reload 多少次无效就放弃自动重试。 */
  maxReloads: number;
}

export const VIDEO_HEALTH_THRESHOLDS: VideoHealthThresholds = {
  progressEpsilon: 0.02,
  backwardJumpEpsilon: 0.05,
  stallMs: 2500,
  reloadMs: 2500,
  seekingGraceMs: 4000,
  bufferingGraceMs: 6000,
  maxReloads: 2,
};

export type HealthStage = 'ok' | 'nudged' | 'reloaded' | 'gaveup';

export type StallReason = '' | 'frames-frozen' | 'time-frozen' | 'buffering-timeout' | 'seek-timeout';

export interface VideoHealthState {
  /** 上一次有效推进（或复位）的时刻；-1 = 还没建立基线。 */
  lastAt: number;
  lastTime: number;
  lastFrames: number | undefined;
  /** 本次停滞的起点；0 = 当前没有停滞。 */
  stallSince: number;
  stage: HealthStage;
  /** 已经 reload 过几次（有效恢复后归零）。 */
  reloads: number;
  /** reload 前记下的恢复点：`video.load()` 之后必须还原 currentTime / playbackRate / 播放态。 */
  resume: { t: number; playing: boolean; rate: number } | null;
  /** `readyState < 2` 且在宽限内：UI 可显示「缓冲中…」。 */
  buffering: boolean;
  /** 本次停滞原因（供诊断日志输出）。 */
  reason: StallReason;
  seekSince: number;
  bufferSince: number;
}

export function createVideoHealthState(): VideoHealthState {
  return {
    lastAt: -1,
    lastTime: 0,
    lastFrames: undefined,
    stallSince: 0,
    stage: 'ok',
    reloads: 0,
    resume: null,
    buffering: false,
    reason: '',
    seekSince: 0,
    bufferSince: 0,
  };
}

function sync(s: VideoHealthState, sample: VideoHealthSample): VideoHealthState {
  return {
    ...s,
    lastAt: sample.now,
    lastTime: sample.currentTime,
    lastFrames: sample.videoFrames,
  };
}

/** 暂停 / 播完 / 后台 / 纯音频 / 画面不可见：整体复位（含 reload 计数）。 */
function reset(): VideoHealthState {
  return createVideoHealthState();
}

export function assessVideoHealth(
  state: VideoHealthState,
  sample: VideoHealthSample,
  overrides?: Partial<VideoHealthThresholds>,
): { action: HealthAction; state: VideoHealthState } {
  const th = overrides ? { ...VIDEO_HEALTH_THRESHOLDS, ...overrides } : VIDEO_HEALTH_THRESHOLDS;

  // 不活跃 / 纯音频 / 画面不可见（封面图 / 关画面 / 失焦 / 后台）：一律复位且绝不介入。
  if (
    sample.paused ||
    sample.ended ||
    sample.hidden ||
    !sample.hasVideo ||
    sample.visible === false
  ) {
    return { action: 'none', state: reset() };
  }

  let s: VideoHealthState = { ...state, buffering: false };

  // seek 宽限：seek 期间画面本来就不动，判停滞会误伤。
  let seekTimedOut = false;
  if (sample.seeking) {
    if (!s.seekSince) s.seekSince = sample.now;
    if (sample.now - s.seekSince < th.seekingGraceMs) {
      return { action: 'none', state: sync({ ...s, stallSince: 0, stage: 'ok', reason: '' }, sample) };
    }
    seekTimedOut = true;
  } else {
    s.seekSince = 0;
  }

  // 缓冲宽限：`readyState < 2` 说明还在拉数据，6 秒内只提示不动作。
  let bufferTimedOut = false;
  if (sample.readyState < 2) {
    if (!s.bufferSince) s.bufferSince = sample.now;
    s.buffering = true;
    if (sample.now - s.bufferSince < th.bufferingGraceMs) {
      return { action: 'none', state: sync({ ...s, stallSince: 0, stage: 'ok', reason: '' }, sample) };
    }
    bufferTimedOut = true;
  } else {
    s.bufferSince = 0;
  }

  // 首个样本只建基线：没有上一帧的帧数，双轨判活必然误判成「画面不动」。
  if (s.lastAt < 0) return { action: 'none', state: sync(s, sample) };

  // 回跳自愈（Q3 P-R1A）：本地 SSD 上 seek 仅 5–30ms，500ms 轮询几乎抓不到 seeking=true。
  // 一旦 currentTime 明显早于旧基线，立刻重建基线并返回健康，杜绝旧高位永久毒化 lastTime。
  if (sample.currentTime < s.lastTime - th.backwardJumpEpsilon) {
    return {
      action: 'none',
      state: sync({ ...s, stallSince: 0, stage: 'ok', reloads: 0, resume: null, reason: '' }, sample),
    };
  }

  const advanced = sample.currentTime - s.lastTime >= th.progressEpsilon;
  const framesAdvanced =
    s.lastFrames !== undefined &&
    sample.videoFrames !== undefined &&
    sample.videoFrames > s.lastFrames;
  const dualTrack = sample.videoFrames !== undefined;
  const healthy = dualTrack ? advanced && framesAdvanced : advanced;

  if (healthy) {
    return {
      action: 'none',
      state: sync({ ...s, stallSince: 0, stage: 'ok', reloads: 0, resume: null, reason: '' }, sample),
    };
  }

  const reason: StallReason = seekTimedOut
    ? 'seek-timeout'
    : bufferTimedOut
      ? 'buffering-timeout'
      : advanced
        ? 'frames-frozen'
        : 'time-frozen';
  s.reason = reason;

  if (!s.stallSince) s.stallSince = sample.now;
  const stalledMs = sample.now - s.stallSince;

  if (s.stage === 'gaveup') return { action: 'none', state: s };

  if (s.stage === 'ok') {
    if (stalledMs < th.stallMs) return { action: 'none', state: s };
    return {
      action: 'nudge',
      state: { ...s, stage: 'nudged', stallSince: sample.now },
    };
  }

  if (s.stage === 'nudged') {
    if (stalledMs < th.reloadMs) return { action: 'none', state: s };
    if (s.reloads >= th.maxReloads) {
      return { action: 'give-up', state: { ...s, stage: 'gaveup', stallSince: sample.now } };
    }
    return {
      action: 'reload',
      state: {
        ...s,
        stage: 'reloaded',
        reloads: s.reloads + 1,
        stallSince: sample.now,
        resume: {
          t: sample.currentTime,
          playing: !sample.paused && !sample.ended,
          rate: sample.playbackRate ?? 1,
        },
      },
    };
  }

  // `reloaded`：reload 之后的时间在宽限内由 `resume` 的还原动作占着，
  // 这里不重复判停滞；下一个有效推进会把 stage 拉回 `ok`。
  if (stalledMs >= th.stallMs + th.reloadMs) {
    return { action: 'none', state: { ...s, stage: 'ok', stallSince: sample.now } };
  }
  return { action: 'none', state: s };
}
