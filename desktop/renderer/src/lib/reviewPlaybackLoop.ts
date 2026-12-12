/**
 * 播放头帧泵（内存生命周期专项 Phase 2）。
 *
 * **为什么需要**：核对台原先在 `bindVideo` 里 `requestAnimationFrame(tick)` 自循环，
 * 每帧无条件重排一次（`tick` 里写 `play.time` / `viewStart` / `play.playing`）。
 * 视频暂停、切到别的 Tab（`App.svelte` 是 Keep-Alive，组件永不卸载）、窗口最小化
 * 之后它**照样 60fps 空转**——空闲态持续吃 CPU 与 GPU 合成预算，和
 * `backgroundThrottling: false` 叠加就是现场那个 170% CPU。
 *
 * **做法**：把「什么时候需要下一帧」抽成注入的 `shouldRun()`，只在真的需要时
 * （正在播 / 正在擦洗 / 文档可见）调度，条件一消失就彻底停转（0fps）。
 *
 * 纯逻辑：`request` / `cancel` 都可注入，`node --test` 用假时钟直接驱动。
 */

export interface FramePumpOptions {
  /** 还需要下一帧吗？（正在播放 / 正在擦洗 / 页面可见） */
  shouldRun: () => boolean;
  /** 每帧要做的事。 */
  frame: () => void;
  /** 默认 `requestAnimationFrame`（测试可注入假实现）。 */
  request?: (cb: FrameRequestCallback) => number;
  /** 默认 `cancelAnimationFrame`。 */
  cancel?: (handle: number) => void;
}

export interface FramePump {
  /** 需要帧时调一次；已在跑则是空操作（不会叠加循环）。 */
  kick(): void;
  /** 立刻停转并取消已排队的帧。 */
  stop(): void;
  /** 是否已排了下一帧。 */
  readonly running: boolean;
  /** 累计跑了多少帧（诊断/测试用）。 */
  readonly frames: number;
}

export function createFramePump(options: FramePumpOptions): FramePump {
  const request = options.request ?? ((cb: FrameRequestCallback) => requestAnimationFrame(cb));
  const cancel = options.cancel ?? ((handle: number) => cancelAnimationFrame(handle));
  let handle: number | null = null;
  let frames = 0;

  const pump: FramePump = {
    kick(): void {
      if (handle !== null) return;
      if (!options.shouldRun()) return;
      handle = request(step);
    },
    stop(): void {
      if (handle !== null) {
        cancel(handle);
        handle = null;
      }
    },
    get running(): boolean {
      return handle !== null;
    },
    get frames(): number {
      return frames;
    },
  };

  function step(): void {
    handle = null;
    frames += 1;
    options.frame();
    // 跑完再判一次：播放被暂停、擦洗结束、窗口隐藏都会让这里直接停转。
    pump.kick();
  }

  return pump;
}

/** 需要下一帧的三个条件（任一成立）。抽出来是为了在 `ReviewView` 里只写一行。 */
export function needsPlaybackFrames(args: {
  scrubbing: boolean;
  video: HTMLVideoElement | null;
  stopAt: number;
  hidden: boolean;
}): boolean {
  if (args.scrubbing) return true;
  if (args.hidden) return false;
  if (args.video && !args.video.paused && !args.video.ended) return true;
  // 「播到某点自动暂停」的收尾也需要帧（否则会停在 0.05s 之外不动）。
  return args.stopAt > 0 && Boolean(args.video && !args.video.paused);
}

/**
 * 把 `<video>` 的播放事件与页面可见性接到帧泵上，返回解绑函数。
 *
 * `timeupdate` 只用来「唤醒」——它大约 4Hz，远低于 rAF，不会把循环变成空转源；
 * 真正的逐帧推进仍由帧泵自己调度。
 */
export function bindVideoFramePump(
  node: HTMLVideoElement,
  pump: FramePump,
  visibility: Document = document,
): () => void {
  const events = ['play', 'playing', 'seeked', 'loadedmetadata', 'timeupdate'] as const;
  const wake = () => pump.kick();
  for (const name of events) node.addEventListener(name, wake);
  const onVisibility = () => {
    if (!visibility.hidden) pump.kick();
  };
  visibility.addEventListener('visibilitychange', onVisibility);
  pump.kick();
  return () => {
    for (const name of events) node.removeEventListener(name, wake);
    visibility.removeEventListener('visibilitychange', onVisibility);
    pump.stop();
  };
}

/** 播放头跟踪器需要的宿主状态（全部以 getter/setter 注入，避免模块依赖 store）。 */
export interface PlayheadTrackerDeps {
  /** 拖动到边缘时的自动推进（`scrubPan.step()`）。 */
  stepPan: () => void;
  getVideo: () => HTMLVideoElement | null;
  scrubActive: () => boolean;
  /** 与 `store.svelte.ts` 的 `play` 是同一个 `$state` 对象，写入仍然响应式。 */
  play: { time: number; playing: boolean; stopAt: number };
  follow: () => boolean;
  getView: () => { start: number; span: number };
  setViewStart: (start: number) => void;
  duration: () => number;
  /** `clampTimelineView(start, span, duration, MIN_SPAN)` 的薄封装。 */
  clampView: (start: number, span: number) => { start: number };
}

/**
 * 每帧的「播放头推导」：从 `<video>` 读出真实时间、写回 `play`、处理「播到某点停」
 * 与放大后跟随平移。
 *
 * 抽出来的理由不是美观：这段逻辑是核对台唯一的高频写入点，和帧泵一起放在 lib 里
 * 才能用 `node --test` 覆盖「暂停时不再写 play.time」这类回归。
 */
export function createPlayheadTracker(deps: PlayheadTrackerDeps) {
  return {
    step(): void {
      deps.stepPan();
      const video = deps.getVideo();
      if (!video) return;
      const play = deps.play;
      // 只在「真的能解码并且在播」时用 video.currentTime 驱动播放头：代理还没压好的
      // MKV 上 readyState 恒为 0，无条件同步会把播放头拽回 0，看起来就是「坏了」。
      const ready = video.readyState >= 2 && !video.error;
      const t = ready ? video.currentTime : play.time;
      if (ready) {
        // 擦洗期间由手指说了算：seek 未落盘时 currentTime 是滞后的，会把播放头拽回去。
        if (!deps.scrubActive() && !video.paused && !video.ended) play.time = t;
        play.playing = !video.paused && !video.ended;
      } else if (!deps.scrubActive()) {
        play.playing = false;
      }
      if (play.stopAt > 0 && play.playing && t >= play.stopAt - 0.01) {
        video.pause();
        video.currentTime = play.stopAt;
        play.time = play.stopAt;
        play.stopAt = 0;
        return;
      }
      // 放大后播放：按「整页平移」跟随播放头，落点约在窗口左侧 15%
      const view = deps.getView();
      const total = deps.duration();
      if (
        deps.follow() &&
        play.playing &&
        !deps.scrubActive() &&
        view.span < total * 0.96 &&
        (t > view.start + view.span * 0.92 || t < view.start + view.span * 0.02)
      ) {
        deps.setViewStart(deps.clampView(t - view.span * 0.15, view.span).start);
      }
    },
  };
}
