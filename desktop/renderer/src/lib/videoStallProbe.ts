/**
 * 视频停滞探针（C2 §2.4.2 的接线层）：把纯状态机 `videoHealth.ts` 挂到真实的
 * `<video>` 上，并按纪律管理采样定时器。
 *
 * 为什么单独一层：判定逻辑必须能用假时钟单测（`lib/videoHealth.ts`），而「什么时候
 * 采样、采样完怎么恢复」需要碰 DOM。混在一起就没法测，放在视图里又会撑爆
 * `ReviewView.svelte` 的行数预算。
 *
 * **暂停零空转**（内存生命周期 Phase 2 纪律）：采样定时器只在 `play` / `playing` 时启动，
 * `pause` / `ended` / 卸载时立刻清掉。暂停态一个定时器都不许留。
 *
 * 分级恢复由本模块执行，宿主只负责提示与日志：
 * - `nudge`：写 `state.nudgeTarget`（已夹紧在 `[0, duration]`）；
 * - `reload`：`video.load()` 后**一次性** `loadedmetadata` 回调里还原
 *   `currentTime` / `playbackRate`（`load()` 会把倍速重置成 1.0）/ 播放态；
 * - `give-up`：停手并交给宿主 toast + 日志，不再自动重试。
 */

import {
  assessVideoHealth,
  createVideoHealthState,
  type HealthAction,
  type VideoHealthState,
} from './videoHealth';

export interface VideoStallProbeDeps {
  getVideo: () => HTMLVideoElement | null;
  /** reload / give-up 时通知宿主（toast + logEvent）。 */
  onStall?: (action: 'reload' | 'give-up', detail: string) => void;
  now?: () => number;
  /** 采样间隔；500ms 足够抓住 1.5s 的停滞窗口，又不至于自己变成负载。 */
  intervalMs?: number;
}

export interface VideoStallProbe {
  /** 开始采样（幂等）。只在播放时调。 */
  start(): void;
  /** 停止采样并清掉定时器（暂停 / 播完 / 卸载）。 */
  stop(): void;
  /**
   * 丢掉旧基线重新计时（窗口回到前台时用）。
   *
   * 后台期间不采样，回来时 `lastAt` 还是切走前的时刻——第一帧就会算出「停滞很久」，
   * 于是立刻 nudge（写 40ms）或 reload，白白制造一次音频跳变。重启基线之后，
   * 真冻住仍会在 `stallMs` 后分级恢复，没冻住则一次都不动。
   */
  restart(): void;
  /** 停止 + 摘掉全局钩子。 */
  dispose(): void;
  /** 诊断计数（`window.__kikusubVideoHealth` 与回归脚本共用同一个对象）。 */
  readonly counts: { nudge: number; reload: number; giveUp: number; sampled: number };
  readonly running: boolean;
}

export function createVideoStallProbe(deps: VideoStallProbeDeps): VideoStallProbe {  const now = deps.now ?? (() => Date.now());
  const intervalMs = deps.intervalMs ?? 500;
  const counts = { nudge: 0, reload: 0, giveUp: 0, sampled: 0 };
  let state: VideoHealthState = createVideoHealthState();
  let timer: ReturnType<typeof setInterval> | undefined;

  /** `video.load()` 之后还原现场；`done` 保证 loadedmetadata 与兜底只生效一次。 */
  function restoreAfterReload(video: HTMLVideoElement, resume: NonNullable<VideoHealthState['resume']>) {
    let done = false;
    const restore = () => {
      if (done) return;
      done = true;
      video.removeEventListener('loadedmetadata', restore);
      try {
        video.currentTime = resume.t;
        // load() 会把倍速重置成 1.0：不还原就是「压完代理突然变回 1×」。
        video.playbackRate = resume.rate;
      } catch {
        /* 媒体已被换掉 */
      }
      if (resume.playing) void video.play().catch(() => {});
    };
    video.addEventListener('loadedmetadata', restore);
    // 兜底：个别容器 load() 后不再发 loadedmetadata，2 秒后也把现场还原回去。
    setTimeout(restore, 2000);
  }

  function act(action: HealthAction, video: HTMLVideoElement): void {
    if (action === 'nudge') {
      counts.nudge += 1;
      const target = state.nudgeTarget;
      if (target !== null) {
        try {
          video.currentTime = target;
        } catch {
          /* 媒体还没就绪 */
        }
      }
      return;
    }
    if (action === 'reload') {
      counts.reload += 1;
      const resume = state.resume;
      deps.onStall?.(
        'reload',
        `t=${video.currentTime.toFixed(2)} rate=${video.playbackRate} ready=${video.readyState}`,
      );
      if (!resume) return;
      restoreAfterReload(video, resume);
      try {
        video.load();
      } catch {
        /* 已被卸载 */
      }
      return;
    }
    if (action === 'give-up') {
      counts.giveUp += 1;
      deps.onStall?.(
        'give-up',
        `t=${video.currentTime.toFixed(2)} ready=${video.readyState} reloads=${state.reloads}`,
      );
    }
  }

  function sample(): void {
    const video = deps.getVideo();
    if (!video) return;
    const quality =
      typeof video.getVideoPlaybackQuality === 'function' ? video.getVideoPlaybackQuality() : null;
    // `videoWidth > 0` 才算有画面：纯音频 / 封面图模式下 `totalVideoFrames` 恒为 0，
    // 拿它判活会立刻误判「画面停滞」。
    const hasVideo = video.videoWidth > 0;
    counts.sampled += 1;
    const res = assessVideoHealth(state, {
      now: now(),
      paused: video.paused,
      ended: video.ended,
      seeking: video.seeking,
      readyState: video.readyState,
      currentTime: video.currentTime,
      videoFrames: hasVideo && quality ? quality.totalVideoFrames : undefined,
      hasVideo,
      hidden: typeof document !== 'undefined' ? Boolean(document.hidden) : false,
      duration: Number.isFinite(video.duration) ? video.duration : undefined,
      playbackRate: video.playbackRate,
    });
    state = res.state;
    act(res.action, video);
  }

  return {
    start() {
      if (timer !== undefined) return;
      // 每次重新开播都从干净基线开始：暂停期间 currentTime 可能被外部改过。
      state = createVideoHealthState();
      timer = setInterval(sample, intervalMs);
    },
    stop() {
      if (timer !== undefined) {
        clearInterval(timer);
        timer = undefined;
      }
      state = createVideoHealthState();
    },
    restart() {
      // 没在采样时不要凭空起一个定时器（暂停态必须 0 定时器）。
      if (timer === undefined) {
        state = createVideoHealthState();
        return;
      }
      this.stop();
      this.start();
    },
    dispose() {
      this.stop();
    },
    get counts() {
      return counts;
    },
    get running() {
      return timer !== undefined;
    },
  };
}

/**
 * 把探针接到 `<video>` 的生命周期上，返回解绑函数。
 *
 * 三条纪律：采样只在 `play` / `playing` 时跑（暂停态 0 定时器）；`pause` / `ended`
 * 立刻停表；卸载时把三个监听器全部摘掉。
 *
 * `onHalt` 给宿主做「暂停即归零镜像」用：`pause` / `ended` 是**唯一**可信的
 * 「不在播」事实，比任何状态镜像都可靠。
 */
export function bindStallProbe(
  node: HTMLVideoElement,
  probe: VideoStallProbe,
  onHalt?: () => void,
): () => void {
  const onPlay = () => probe.start();
  const halt = () => {
    probe.stop();
    onHalt?.();
  };
  node.addEventListener('play', onPlay);
  node.addEventListener('pause', halt);
  node.addEventListener('ended', halt);
  if (!node.paused && !node.ended) probe.start();
  return () => {
    node.removeEventListener('play', onPlay);
    node.removeEventListener('pause', halt);
    node.removeEventListener('ended', halt);
    probe.dispose();
  };
}
