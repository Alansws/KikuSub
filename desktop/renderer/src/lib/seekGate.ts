/**
 * 单飞 seek 闸门（C2 §2.4.1）：把「谁都能随时写 `video.currentTime`」收敛成一条队列。
 *
 * 为什么需要它：核对台有四条路径会写 `currentTime`——连点章节、拖播放头、逐帧步进、
 * 现场恢复。旧代码各自直写，连点 40 次章节就是 40 个 seek 同时砸向解码器；
 * Chromium 会不断中止上一个 seek 再开新的，画面停在旧帧上「卡死」，过一阵某个
 * seek 恰好完成才自己好。这就是问题二的 A 类根因。
 *
 * 三条纪律（2026-12-12 复核）：
 *
 * 1. **单飞**：一次只有一个在途 seek。在途期间新请求只覆盖 `pending`，等 `seeked`
 *    或 `timeoutMs` 超时后立刻落**最新**那个——既不让解码器踩踏，最终落点又精确。
 * 2. **绝不用 `< 0.04` 丢弃显式跳转**：30fps 一帧是 0.033s、60fps 是 0.017s，
 *    按 0.04 去重会把逐帧步进（`,` / `.`）整段吞掉。去重阈值用 `SEEK_EPSILON`
 *    （0.004，沿用 `scrub.ts` 的既有口径）。
 * 3. **节流只作用于擦洗中段**：`minIntervalMs` 只约束 `exact: false` 的请求；
 *    显式跳转与松手落点（`exact: true`）永远立即落点，否则「点了章节但画面没动」。
 * 4. **去重要与 DOM 对账**（2026-12-12 第二批）：`lastTarget` 只是闸门自己的记账，
 *    别处（播放头跟踪器贴出点、`video.load()`、浏览器自己）都可能把位置挪走。
 *    只比 `lastTarget` 会把「已经在别处、但目标恰好等于上次落点」的显式跳转整条丢掉——
 *    现场症状就是「试听同一句，第二次起跳到出点再也不播」。所以两个都接近才算重复。
 * 5. **落地回调**：调用方常常要「落点之后再做一件事」（试听 = 落点之后 `play()`）。
 *    在 `seeked` / 超时 / 去重命中 / 写失败时各回调一次，调用方不必自己猜时机。
 *
 * 零运行时相对导入：`desktop/test/seekGate.test.mjs` 用 `node --test` 直接加载本文件。
 * 因此 `<video>` 通过 `getVideo()` 注入，`now()` 与两个时间常数也可注入（测试锁死）。
 */

/** 去重阈值：与 `scrub.ts` 的 `Math.abs(video.currentTime - target) < 0.004` 同口径。 */
export const SEEK_EPSILON = 0.004;
/** 擦洗中段的节流间隔：1080p 上 60 次/秒根本追不上，100–120ms 是肉眼跟手的上限。 */
export const DEFAULT_MIN_INTERVAL_MS = 110;
/** 擦洗中段等 `seeked` 的上限：超时就认为这次 seek 不会再有回音，直接落 pending，避免永久卡在 inflight。 */
export const DEFAULT_TIMEOUT_MS = 150;
/** 显式跳转 / 松手落点（`exact: true`）等 `seeked` 的上限：适配外接盘大体积高码率视频。 */
export const DEFAULT_EXACT_TIMEOUT_MS = 380;

export interface SeekGateDeps {
  /** 当前 `<video>`；媒体还没绑定时返回 null。 */
  getVideo: () => HTMLVideoElement | null;
  now?: () => number;
  /** 擦洗中段的最小间隔（ms）。 */
  minIntervalMs?: number;
  /** 擦洗中段等 `seeked` 的超时（ms）。 */
  timeoutMs?: number;
  /** 显式跳转（`exact: true`）等 `seeked` 的超时（ms）。 */
  exactTimeoutMs?: number;
}

export interface SeekRequestOptions {
  /** 显式跳转 / 擦洗松手落点：绕过节流，但仍走单飞队列。 */
  exact?: boolean;
  /** 可选覆盖擦洗中段的最小节流间隔（ms）；缺省沿用创建时默认值（110ms）。 */
  minIntervalMs?: number;
  /**
   * 落点兑现后调一次（`seeked` / 超时兜底 / 去重命中 / 写失败都算「兑现」）。
   *
   * 语义是「画面已经在该处，或无法更近」——调用方据此再做下一步（例如 `play()`）。
   * 被更新的请求取代、或闸门被 `cancel()` / `dispose()` 时**不回调**：那时已经没有
   * 「落点」这件事了，回调只会让调用方在错误的时刻起播。
   */
  onLanded?: () => void;
}

export interface SeekGate {
  /** 请求把画面落到 `t`（秒）。 */
  request(t: number, opts?: SeekRequestOptions): void;
  /** 清 pending、清两个定时器、解绑 `seeked`。 */
  cancel(): void;
  /** `detachVideo` 时必须调：解绑监听器与定时器，之后再 request 一律无效。 */
  dispose(): void;
  readonly inflight: boolean;
  readonly pending: number | null;
  /** 有在途或待落的 seek：播放头判停要让路（见 `PlayheadTrackerDeps.seeking`）。 */
  readonly busy: boolean;
}

export function createSeekGate(deps: SeekGateDeps): SeekGate {
  const now =
    deps.now ?? (() => (typeof performance !== 'undefined' ? performance.now() : Date.now()));
  const minIntervalMs = deps.minIntervalMs ?? DEFAULT_MIN_INTERVAL_MS;
  const timeoutMs = deps.timeoutMs ?? DEFAULT_TIMEOUT_MS;
  const exactTimeoutMs = deps.exactTimeoutMs ?? deps.timeoutMs ?? DEFAULT_EXACT_TIMEOUT_MS;

  let inflight = false;
  let pending: { t: number; exact: boolean; minIntervalMs?: number; onLanded?: () => void } | null = null;
  let waitTimer: ReturnType<typeof setTimeout> | undefined;
  let throttleTimer: ReturnType<typeof setTimeout> | undefined;
  let lastWriteAt = 0;
  let lastTarget: number | null = null;
  let bound: { el: HTMLVideoElement; handler: () => void } | null = null;
  let disposed = false;
  /** 本次在途 seek 的落地回调（`settle()` 兑现一次）。 */
  let landed: (() => void) | undefined;

  function clearWait(): void {
    if (waitTimer !== undefined) {
      clearTimeout(waitTimer);
      waitTimer = undefined;
    }
  }

  function clearThrottle(): void {
    if (throttleTimer !== undefined) {
      clearTimeout(throttleTimer);
      throttleTimer = undefined;
    }
  }

  function unbind(): void {
    if (!bound) return;
    bound.el.removeEventListener('seeked', bound.handler);
    bound = null;
  }

  function clampTo(el: HTMLVideoElement, t: number): number {
    const dur = Number.isFinite(el.duration) && el.duration > 0 ? el.duration : null;
    const max = dur === null ? t : Math.min(dur, t);
    return Math.max(0, max);
  }

  /** 落一次 seek：写 currentTime，挂一次性 `seeked` + 超时兜底。 */
  function write(el: HTMLVideoElement, t: number, exact: boolean, onLanded?: () => void): void {
    lastWriteAt = now();
    lastTarget = t;
    inflight = true;
    landed = onLanded;
    try {
      el.currentTime = t;
    } catch {
      // 媒体还没就绪（元数据未到）：播放头数字照样跟手，画面等下次请求。
      inflight = false;
      landed = undefined;
      // 「无法更近」也算兑现：调用方要的是「落点这件事结束了」，不是「一定落到了」。
      onLanded?.();
      return;
    }
    const handler = () => settle();
    bound = { el, handler };
    el.addEventListener('seeked', handler);
    waitTimer = setTimeout(() => {
      waitTimer = undefined;
      settle();
    }, exact ? exactTimeoutMs : timeoutMs);
  }

  /** 在途 seek 结束（`seeked` 或超时）：解闸、兑现回调，然后立刻落最新的 pending。 */
  function settle(): void {
    clearWait();
    unbind();
    inflight = false;
    const cb = landed;
    landed = undefined;
    cb?.();
    flush();
  }

  function flush(): void {
    if (disposed || inflight || !pending) return;
    const el = deps.getVideo();
    if (!el) {
      const cb = pending.onLanded;
      pending = null;
      cb?.();
      return;
    }
    const { t, exact, minIntervalMs: reqMinInterval, onLanded } = pending;
    // 节流只在「已经落过一次」之后才有意义：首次请求必须立刻写，否则开片第一下
    // 拖动会被凭空推迟一个节流窗口（`lastWriteAt` 初值 0 时更会算出巨大的等待）。
    if (!exact && lastTarget !== null) {
      const wait = (reqMinInterval ?? minIntervalMs) - (now() - lastWriteAt);
      if (wait > 0) {
        // 擦洗中段：攒到节流窗口末尾再写。pending 期间新请求会覆盖它，
        // 所以这里只需要一个「到点再看一眼」的定时器。
        clearThrottle();
        throttleTimer = setTimeout(() => {
          throttleTimer = undefined;
          flush();
        }, wait);
        return;
      }
    }
    pending = null;
    write(el, t, exact, onLanded);
  }

  function request(t: number, opts?: SeekRequestOptions): void {
    if (disposed || !Number.isFinite(t)) return;
    const el = deps.getVideo();
    if (!el) return;
    const exact = Boolean(opts?.exact);
    const onLanded = opts?.onLanded;
    const target = clampTo(el, t);
    // 与上一次落点几乎相同：不重复写。阈值必须是 SEEK_EPSILON 而不是 0.04，
    // 否则逐帧步进（一帧 0.017–0.033s）会被整段吞掉。
    // **但闸门的记账不等于 DOM 的真相**：出点判定、`load()`、浏览器自己都可能把位置
    // 挪走。只有「记账接近 **且** 元素真的就在那儿」才算重复，否则显式跳转会被整条丢掉。
    if (
      !pending &&
      lastTarget !== null &&
      Math.abs(target - lastTarget) < SEEK_EPSILON &&
      Math.abs(el.currentTime - target) < SEEK_EPSILON
    ) {
      onLanded?.();
      return;
    }
    pending = { t: target, exact, minIntervalMs: opts?.minIntervalMs, onLanded };
    flush();
  }

  function cancel(): void {
    pending = null;
    landed = undefined;
    clearThrottle();
    clearWait();
    unbind();
    inflight = false;
  }

  return {
    request,
    cancel,
    dispose() {
      cancel();
      disposed = true;
    },
    get inflight() {
      return inflight;
    },
    get pending() {
      return pending ? pending.t : null;
    },
    get busy() {
      return inflight || pending !== null;
    },
  };
}
