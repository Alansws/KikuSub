/**
 * 视频停滞探针（2026-12-13 Q3 · Audio-First 接线层）：把纯状态机 `videoHealth.ts`
 * 挂到真实的 `<video>` 上，并按纪律管理采样定时器。
 *
 * 为什么单独一层：判定逻辑必须能用假时钟单测（`lib/videoHealth.ts`），而「什么时候
 * 采样、采样完怎么恢复」需要碰 DOM。混在一起就没法测，放在视图里又会撑爆
 * `ReviewView.svelte` 的行数预算。
 *
 * **暂停零空转**（内存生命周期 Phase 2 纪律）：采样定时器只在 `play` 时启动，
 * `pause` / `ended` / 卸载时立刻清掉。暂停态一个定时器都不许留。
 *
 * **Audio-First 恢复契约**：
 * - 纯音频 / 关画面 / 封面图 / 窗口隐藏或失焦：绝不执行任何干预；
 * - `seeking` / `seeked`：立刻重建健康基线，避免回跳毒化 `lastTime`；
 * - `nudge`：仅做无音频代价的合成层重排触发（toggle `will-change: transform` + 读回布局），
 *   **绝不写 `video.currentTime`**；
 * - `reload`：挂 `reloading` 守卫（供 `ReviewView.onloadedmetadata` 让位，避免双重 seek），
 *   `video.load()` 后一次性还原 `currentTime` / `playbackRate` / 播放态；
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
  /** 媒体本身是否有视频轨（纯音频恒为 false，直接短路看门狗）。 */
  hasVideo?: () => boolean;
  /** 画面实际可见性覆盖（测试/自定义用）；缺省按 `<video>` 的 `data-video-visible` 判定。 */
  isVisible?: () => boolean;
  /** reload / give-up 时通知宿主（toast + logEvent）。 */
  onStall?: (action: 'reload' | 'give-up', detail: string) => void;
  now?: () => number;
  /** 采样间隔；500ms 足够抓住 2.5s 的停滞窗口，又不至于自己变成负载。 */
  intervalMs?: number;
}

export interface VideoStallProbe {
  /** 开始采样（幂等）。只在播放时调。 */
  start(): void;
  /** 停止采样并清掉定时器（暂停 / 播完 / 卸载）。 */
  stop(): void;
  /** 丢掉旧基线重新计时（窗口回到前台时用）。 */
  restart(): void;
  /** 响应 seeking / seeked：重建基线，reload 恢复期不抹掉 reloads 计数。 */
  noteSeek(): void;
  /** 停止 + 摘掉全局钩子。 */
  dispose(): void;
  /** 诊断计数（`window.__kikusubVideoHealth` 与回归脚本共用同一个对象）。 */
  readonly counts: { nudge: number; reload: number; giveUp: number; sampled: number };
  readonly running: boolean;
  /** 是否正处于本探针发起的 `video.load()` 恢复窗口（宿主 `onloadedmetadata` 据此让位）。 */
  readonly reloading: boolean;
}

function isSurfaceVisible(video: HTMLVideoElement, override?: () => boolean): boolean {
  if (override && !override()) return false;
  if (video.dataset?.videoVisible === '0') return false;
  if (video.classList?.contains('hidden-by-poster')) return false;
  return true;
}

function isDocumentForeground(): boolean {
  if (typeof document === 'undefined') return true;
  if (document.hidden) return false;
  if (typeof document.hasFocus === 'function' && !document.hasFocus()) return false;
  return true;
}

export function createVideoStallProbe(deps: VideoStallProbeDeps): VideoStallProbe {
  const now = deps.now ?? (() => Date.now());
  const intervalMs = deps.intervalMs ?? 500;
  const counts = { nudge: 0, reload: 0, giveUp: 0, sampled: 0 };
  let state: VideoHealthState = createVideoHealthState();
  let timer: ReturnType<typeof setInterval> | undefined;
  let reloading = false;
  let reloadTimer: ReturnType<typeof setTimeout> | undefined;

  function clearReloadTimer(): void {
    if (reloadTimer !== undefined) {
      clearTimeout(reloadTimer);
      reloadTimer = undefined;
    }
  }

  /** `video.load()` 之后还原现场；`done` 保证 loadedmetadata 与兜底只生效一次。 */
  function restoreAfterReload(
    video: HTMLVideoElement,
    resume: NonNullable<VideoHealthState['resume']>,
  ) {
    reloading = true;
    clearReloadTimer();
    let done = false;
    const restore = () => {
      if (done) return;
      done = true;
      clearReloadTimer();
      video.removeEventListener('loadedmetadata', restore);
      try {
        video.currentTime = resume.t;
        // load() 会把倍速重置成 1.0：不还原就是「重载后突然变回 1×」。
        video.playbackRate = resume.rate;
      } catch {
        /* 媒体已被换掉 */
      }
      // 延迟一微任务再清守卫：确保同一次 loadedmetadata 派发里的宿主回调也能看到 reloading=true。
      queueMicrotask(() => {
        reloading = false;
      });
      if (resume.playing) void video.play().catch(() => {});
    };
    video.addEventListener('loadedmetadata', restore);
    // 兜底：个别容器 load() 后不再发 loadedmetadata，2 秒后也把现场还原回去。
    reloadTimer = setTimeout(restore, 2000);
  }

  function formatDetail(
    video: HTMLVideoElement,
    meta: { frames: number | undefined; hasVideo: boolean; visible: boolean; dt: number },
  ): string {
    return (
      `reason=${state.reason || 'unknown'} dt=${Math.round(meta.dt)}ms ` +
      `t=${video.currentTime.toFixed(2)} rate=${video.playbackRate} ready=${video.readyState} ` +
      `frames=${meta.frames ?? 'na'} hasVideo=${meta.hasVideo} visible=${meta.visible}`
    );
  }

  function act(
    action: HealthAction,
    video: HTMLVideoElement,
    meta: { frames: number | undefined; hasVideo: boolean; visible: boolean; dt: number },
  ): void {
    if (action === 'nudge') {
      counts.nudge += 1;
      // 第 1 级：无音频代价的合成层触发，绝不写入 video.currentTime。
      try {
        const prev = video.style.willChange;
        video.style.willChange = prev === 'transform' ? 'auto' : 'transform';
        void video.offsetHeight;
        video.style.willChange = prev;
      } catch {
        /* 媒体节点不可访问 */
      }
      return;
    }
    if (action === 'reload') {
      counts.reload += 1;
      const resume = state.resume;
      deps.onStall?.('reload', formatDetail(video, meta));
      if (!resume) return;
      restoreAfterReload(video, resume);
      try {
        video.load();
      } catch {
        reloading = false;
      }
      return;
    }
    if (action === 'give-up') {
      counts.giveUp += 1;
      deps.onStall?.(
        'give-up',
        `${formatDetail(video, meta)} reloads=${state.reloads}`,
      );
    }
  }

  function sample(): void {
    const video = deps.getVideo();
    if (!video) return;
    const hasVideo = video.videoWidth > 0 && (deps.hasVideo ? deps.hasVideo() : true);
    const visible = hasVideo && isSurfaceVisible(video, deps.isVisible);
    const hidden = !isDocumentForeground();
    // 纯音频或画面不可见：不进入状态机，直接复位（零副作用）。
    if (!hasVideo || !visible || hidden) {
      state = createVideoHealthState();
      return;
    }
    const quality =
      typeof video.getVideoPlaybackQuality === 'function' ? video.getVideoPlaybackQuality() : null;
    const frames = quality ? quality.totalVideoFrames : undefined;
    const ts = now();
    const prevStallSince = state.stallSince;
    counts.sampled += 1;
    const res = assessVideoHealth(state, {
      now: ts,
      paused: video.paused,
      ended: video.ended,
      seeking: video.seeking,
      readyState: video.readyState,
      currentTime: video.currentTime,
      videoFrames: frames,
      hasVideo,
      hidden,
      visible,
      duration: Number.isFinite(video.duration) ? video.duration : undefined,
      playbackRate: video.playbackRate,
    });
    state = res.state;
    act(res.action, video, {
      frames,
      hasVideo,
      visible,
      dt: prevStallSince ? ts - prevStallSince : 0,
    });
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
      clearReloadTimer();
      reloading = false;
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
    noteSeek() {
      // reload 自发的恢复 seek 不抹掉 reloads 计数；普通用户跳转/回跳则彻底重建基线。
      if (reloading || state.stage === 'reloaded') {
        state = { ...state, lastAt: -1, seekSince: 0 };
        return;
      }
      state = createVideoHealthState();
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
    get reloading() {
      return reloading;
    },
  };
}

/**
 * 把探针接到 `<video>` 的生命周期上，返回解绑函数。
 *
 * 四条纪律：采样只在 `play` 时跑（暂停态 0 定时器）；`pause` / `ended` 立刻停表；
 * `seeking` / `seeked` 立刻重置基线（防回跳毒化 `lastTime`）；卸载时全部摘掉。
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
  const onSeek = () => probe.noteSeek();
  const halt = () => {
    probe.stop();
    onHalt?.();
  };
  node.addEventListener('play', onPlay);
  node.addEventListener('pause', halt);
  node.addEventListener('ended', halt);
  node.addEventListener('seeking', onSeek);
  node.addEventListener('seeked', onSeek);
  if (!node.paused && !node.ended) probe.start();
  return () => {
    node.removeEventListener('play', onPlay);
    node.removeEventListener('pause', halt);
    node.removeEventListener('ended', halt);
    node.removeEventListener('seeking', onSeek);
    node.removeEventListener('seeked', onSeek);
    probe.dispose();
  };
}
