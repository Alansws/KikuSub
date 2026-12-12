'use strict';

/**
 * 主进程侧的日志熔断（内存生命周期专项 Phase 2）。
 *
 * **为什么需要**：现场一次 Svelte `effect_update_depth_exceeded` 死循环把
 * `~/Library/Application Support/KikuSub/outputs/logs/` 写满了 6 个轮转文件共
 * **25+ MB**——`console-message` 是**逐条**转写的，前端每帧抛一次异常，主进程就
 * 每 2ms 追加一行。日志风暴本身又拖慢磁盘与主线程，形成正反馈。
 *
 * **策略**：按「级别 + 消息文本」去重 + 滑动窗口限流。
 * - 同一指纹在 `windowMs` 内最多放行 `maxPerWindow` 条；
 * - 窗口翻转时若期间压过若干条，返回一行 `[suppressed N duplicates]` 汇总——
 *   既不让日志爆炸，也不掩盖「这里在刷屏」这个事实。
 *
 * 纯逻辑（无 electron 依赖），`node --test` 可直接覆盖。
 */

const DEFAULT_WINDOW_MS = 10_000;
const DEFAULT_MAX_PER_WINDOW = 3;

class LogThrottle {
  /**
   * @param {{windowMs?: number, maxPerWindow?: number, now?: () => number}} [options]
   */
  constructor(options = {}) {
    this.windowMs = Number(options.windowMs ?? DEFAULT_WINDOW_MS);
    this.maxPerWindow = Math.max(1, Number(options.maxPerWindow ?? DEFAULT_MAX_PER_WINDOW));
    this.now = options.now || (() => Date.now());
    /** @type {Map<string, {windowStart: number, count: number, suppressed: number}>} */
    this._state = new Map();
  }

  /**
   * 判定一条日志是否放行。
   *
   * @param {string} level
   * @param {string} message
   * @returns {{emit: boolean, summary: string}}
   *   `emit=false` → 压掉这条；`summary` 非空 → 先补一行「上窗口压了多少」。
   */
  admit(level, message) {
    const text = String(message ?? '');
    const key = `${level}\u0000${text}`;
    const now = this.now();
    const entry = this._state.get(key);
    if (!entry || now - entry.windowStart >= this.windowMs) {
      const summary = entry && entry.suppressed > 0
        ? `[suppressed ${entry.suppressed} duplicates]`
        : '';
      this._state.set(key, { windowStart: now, count: 1, suppressed: 0 });
      return { emit: true, summary };
    }
    if (entry.count < this.maxPerWindow) {
      entry.count += 1;
      return { emit: true, summary: '' };
    }
    entry.suppressed += 1;
    return { emit: false, summary: '' };
  }

  /** 当前被压掉的条数（诊断/测试用）。 */
  suppressedCount(level, message) {
    const entry = this._state.get(`${level}\u0000${String(message ?? '')}`);
    return entry ? entry.suppressed : 0;
  }

  reset() {
    this._state.clear();
  }
}

module.exports = {
  LogThrottle,
  attachRendererConsoleThrottle,
  DEFAULT_WINDOW_MS,
  DEFAULT_MAX_PER_WINDOW,
};

/**
 * 把「渲染进程 console → 主进程日志」这条链路接上熔断器。
 *
 * 抽成函数（而不是在 `main.cjs` 里内联）有两个原因：`main.cjs` 顶在红线 11 的
 * 行数预算上；这段逻辑本身可以脱离 Electron 用假 `webContents` 测。
 *
 * @param {{on: Function}} webContents
 * @param {{mainLog: (line: string) => void, isDev?: boolean, throttle?: LogThrottle}} deps
 */
function attachRendererConsoleThrottle(webContents, deps) {
  const throttle = deps.throttle || new LogThrottle();
  const isDev = Boolean(deps.isDev);
  const mainLog = deps.mainLog;
  webContents.on('console-message', (event) => {
    const level = String(event.level ?? '');
    const isProblem = level.includes('error') || level.includes('warning');
    // 生产环境只留 error/warning：info/debug 的 console 本来就不该进用户日志。
    if (!isProblem && !isDev) return;
    const verdict = throttle.admit(level, event.message);
    if (verdict.summary) mainLog(`[renderer:${level}] ${verdict.summary}`);
    if (!verdict.emit) return;
    if (isProblem) mainLog(`[renderer:${level}] ${event.message}`);
    if (isDev) console.log(`[renderer:${level}] ${event.message}`);
  });
  return throttle;
}
