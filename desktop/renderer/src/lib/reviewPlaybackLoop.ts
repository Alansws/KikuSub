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
 * 把 `<video>` 的播放事件、页面可见性与窗口焦点接到帧泵上，返回解绑函数。
 *
 * `timeupdate` 只用来「唤醒」——它大约 4Hz，远低于 rAF，不会把循环变成空转源；
 * 真正的逐帧推进仍由帧泵自己调度。
 *
 * **前后台恢复（C2 §2.4.3 治 B）**：窗口被遮挡后 Chromium 的视频合成层不会自己重绘，
 * 回到前台时画面停在旧帧上，要等下一次 seek 才「自己好」。这里做三件事：
 *
 * 1. 记下「离开时是否在播」（`bgPlaying`），回来时若被系统暂停过就重新 `play()`；
 * 2. 离开超过 2 秒（或确实被暂停过）才做一次 1ms 的微 seek 逼合成层重画——
 *    快速 Cmd-Tab 不写 `currentTime`，否则会冲刷音频缓冲，出现可听的顿挫/爆音；
 * 3. **绝不**在后台 `pause()`：用户可能正靠声音继续听。
 *
 * 三条纪律：`blur` / `focus` / `visibilitychange` 必须全部解绑；`bgPlaying` 消费后必须
 * 清零（否则「暂停 → 切窗 → 回来」会自动起播）；`win` 可注入，`node --test` 才跑得起来。
 */
export function bindVideoFramePump(
  node: HTMLVideoElement,
  pump: FramePump,
  visibility: Document = document,
  win: Window | null = typeof window !== 'undefined' ? window : null,
): () => void {
  const events = ['play', 'playing', 'seeked', 'loadedmetadata', 'timeupdate'] as const;
  const wake = () => pump.kick();
  for (const name of events) node.addEventListener(name, wake);

  /** 离开前台时是否在播；0 时刻 = 当前不在后台。 */
  let bgPlaying = false;
  let bgAt = 0;

  const markBackground = () => {
    if (!bgAt) bgAt = Date.now();
    bgPlaying = !node.paused && !node.ended;
  };
  // 用户自己在后台按了暂停：不要记成「回来要恢复」。
  const onPause = () => {
    if (!visibility.hidden) bgPlaying = false;
  };
  const onForeground = () => {
    if (visibility.hidden) {
      markBackground();
      return;
    }
    const awayMs = bgAt ? Date.now() - bgAt : 0;
    const shouldResume = bgPlaying;
    bgPlaying = false; // 必须消费清零：否则暂停后下次切窗会自动起播
    bgAt = 0;
    if (node.readyState >= 2 && (shouldResume || (!node.paused && !node.ended))) {
      if (shouldResume && node.paused) void node.play().catch(() => {});
      // 只在离开够久、或被系统暂停过时才微 seek：短暂切窗不写 currentTime。
      if (awayMs >= 2000 || (shouldResume && node.paused)) {
        const dur = Number.isFinite(node.duration) ? node.duration : node.currentTime + 0.01;
        node.currentTime = Math.min(dur, node.currentTime + 0.001);
      }
    }
    pump.kick();
  };
  const onVisibility = () => {
    if (visibility.hidden) markBackground();
    else onForeground();
  };

  node.addEventListener('pause', onPause);
  visibility.addEventListener('visibilitychange', onVisibility);
  win?.addEventListener('blur', markBackground);
  win?.addEventListener('focus', onForeground);
  pump.kick();
  return () => {
    for (const name of events) node.removeEventListener(name, wake);
    node.removeEventListener('pause', onPause);
    visibility.removeEventListener('visibilitychange', onVisibility);
    win?.removeEventListener('blur', markBackground);
    win?.removeEventListener('focus', onForeground);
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
  play: { time: number; playing: boolean; stopAt: number; stalled?: boolean };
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
      if (ready && !deps.scrubActive() && !video.paused && !video.ended) play.time = t;
      // 状态不许说谎（C2 §2.4.4 治 D）：`readyState === 0`（连元数据都没有，如打不开的
      // MKV）或 `video.error` 时绝不能谎称 playing；但 `readyState === 1` 只是「正在缓冲」，
      // 此时 `<video>` 确实没暂停，按钮就不该翻成「播放」——旧代码在这里误判成暂停。
      const hasMeta = video.readyState >= 1 && !video.error;
      play.playing = hasMeta && !video.paused && !video.ended;
      if ('stalled' in play) play.stalled = !ready && hasMeta && !video.paused && !video.ended;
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
