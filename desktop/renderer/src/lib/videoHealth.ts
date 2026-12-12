/**
 * 视频停滞看门狗 + 分级恢复（C2 §2.4.2 治 A/B）。
 *
 * 为什么不能只看 `video.currentTime`：用户报障的典型现象是「字幕跟着走、画面不动」——
 * 此时解码时钟还在推进，`currentTime` 一直在涨，单看它永远判「正常」。所以判活是
 * **双轨**的：`currentTime` 必须前进，且 `getVideoPlaybackQuality().totalVideoFrames`
 * 必须真的增加过。只有「时间在走、帧数不动」才抓得住合成层/解码器停住。
 *
 * 纯状态机：不碰 DOM、不读时钟（`now` 由采样方给），`node --test` 用假时钟驱动。
 * 恢复动作由调用方执行（nudge / reload），本模块只负责「什么时候该做什么」以及
 * 「reload 后要恢复到哪」（`state.resume`，含 `playbackRate`——`video.load()` 会把倍速
 * 重置成 1.0，不记就丢）。
 *
 * 分级恢复（阈值全部可注入，测试锁死）：
 *
 * ```
 * 正常 ──1.5s 无有效推进──▶ nudge ──1.5s 仍不动──▶ reload ──2 次无效──▶ give-up（停手）
 * ```
 *
 * 三条不可违反的红线：
 * - `paused / ended / hidden` 一律复位且**绝不 reload**（窗口在后台时 reload 会打断听声音）；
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
  /** 视频总解码帧数（`video.getVideoPlaybackQuality()?.totalVideoFrames`）；纯音频 / 封面图传 undefined。 */
  videoFrames?: number;
  hasVideo: boolean;
  hidden: boolean;
  /** 媒体时长（秒）：nudge 目标必须夹紧在 `[0, duration]`。缺省时不做上界夹紧。 */
  duration?: number;
  /** 当前倍速：reload 后要原样恢复（`video.load()` 会重置成 1.0）。 */
  playbackRate?: number;
}

export interface VideoHealthThresholds {
  /** `currentTime` 前进多少才算「动了」；要小于 30fps 一帧（0.033）。 */
  progressEpsilon: number;
  /** 多久没有有效推进就 nudge。 */
  stallMs: number;
  /** nudge 之后再等多久仍不动就 reload。 */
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
  stallMs: 1500,
  reloadMs: 1500,
  seekingGraceMs: 4000,
  bufferingGraceMs: 6000,
  maxReloads: 2,
};

export type HealthStage = 'ok' | 'nudged' | 'reloaded' | 'gaveup';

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
  /** 本次 nudge 该写到哪里（`action === 'nudge'` 时有值）。 */
  nudgeTarget: number | null;
  /** `readyState < 2` 且在宽限内：UI 可显示「缓冲中…」。 */
  buffering: boolean;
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
    nudgeTarget: null,
    buffering: false,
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

/** 暂停 / 播完 / 后台：整体复位（含 reload 计数）。 */
function reset(): VideoHealthState {
  return createVideoHealthState();
}

/**
 * nudge 目标：往前推 40ms 逼合成层重画。
 *
 * 必须夹紧在 `[0, duration]`：片尾处 `t + 0.04` 会被浏览器直接夹住，
 * 等于没写（画面照样不动），所以离结尾不到 0.1s 时改成往后退一帧。
 */
function nudgeTarget(sample: VideoHealthSample): number {
  const dur =
    typeof sample.duration === 'number' && Number.isFinite(sample.duration) && sample.duration > 0
      ? sample.duration
      : null;
  const t = sample.currentTime;
  const atTail = dur !== null && dur - t < 0.1;
  const raw = atTail ? Math.max(0, t - 0.04) : t + 0.04;
  const max = dur === null ? Number.POSITIVE_INFINITY : dur;
  return Math.max(0, Math.min(max, raw));
}

export function assessVideoHealth(
  state: VideoHealthState,
  sample: VideoHealthSample,
  overrides?: Partial<VideoHealthThresholds>,
): { action: HealthAction; state: VideoHealthState } {
  const th = overrides ? { ...VIDEO_HEALTH_THRESHOLDS, ...overrides } : VIDEO_HEALTH_THRESHOLDS;

  // 不活跃：暂停 / 播完 / 窗口在后台。绝不在后台 reload——用户可能正靠声音听。
  if (sample.paused || sample.ended || sample.hidden) {
    return { action: 'none', state: reset() };
  }

  let s: VideoHealthState = { ...state, buffering: false, nudgeTarget: null };

  // seek 宽限：seek 期间画面本来就不动，判停滞会误伤。
  if (sample.seeking) {
    if (!s.seekSince) s.seekSince = sample.now;
    if (sample.now - s.seekSince < th.seekingGraceMs) {
      return { action: 'none', state: sync({ ...s, stallSince: 0, stage: 'ok' }, sample) };
    }
    // 宽限过了还在 seek：seek 本身卡死了，按停滞走分级恢复。
  } else {
    s.seekSince = 0;
  }

  // 缓冲宽限：`readyState < 2` 说明还在拉数据，6 秒内只提示不动作。
  if (sample.readyState < 2) {
    if (!s.bufferSince) s.bufferSince = sample.now;
    s.buffering = true;
    if (sample.now - s.bufferSince < th.bufferingGraceMs) {
      return { action: 'none', state: sync({ ...s, stallSince: 0, stage: 'ok' }, sample) };
    }
  } else {
    s.bufferSince = 0;
  }

  // 首个样本只建基线：没有上一帧的帧数，双轨判活必然误判成「画面不动」。
  if (s.lastAt < 0) return { action: 'none', state: sync(s, sample) };

  const advanced = sample.currentTime - s.lastTime >= th.progressEpsilon;
  const framesAdvanced =
    s.lastFrames !== undefined &&
    sample.videoFrames !== undefined &&
    sample.videoFrames > s.lastFrames;
  const dualTrack = sample.hasVideo && sample.videoFrames !== undefined;
  // 双轨：时间前进 **且** 帧数增加才算真的在放。单轨（纯音频 / 封面图）只看时间。
  const healthy = dualTrack ? advanced && framesAdvanced : advanced;

  if (healthy) {
    return {
      action: 'none',
      state: sync({ ...s, stallSince: 0, stage: 'ok', reloads: 0, resume: null }, sample),
    };
  }

  if (!s.stallSince) s.stallSince = sample.now;
  const stalledMs = sample.now - s.stallSince;

  if (s.stage === 'gaveup') return { action: 'none', state: s };

  if (s.stage === 'ok') {
    if (stalledMs < th.stallMs) return { action: 'none', state: s };
    return {
      action: 'nudge',
      state: { ...s, stage: 'nudged', stallSince: sample.now, nudgeTarget: nudgeTarget(sample) },
    };
  }

  if (s.stage === 'nudged') {
    if (stalledMs < th.reloadMs) return { action: 'none', state: s };
    if (s.reloads >= th.maxReloads) {
      // 连 reload 都救不回来：停手，交给用户（toast + 日志由调用方发）。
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
    // reload 完全没生效（连时间都没动）：重新走一轮 nudge → reload 判定。
    return { action: 'none', state: { ...s, stage: 'ok', stallSince: sample.now } };
  }
  return { action: 'none', state: s };
}
