/**
 * 渲染层日志熔断（内存生命周期专项 Phase 2）。
 *
 * **为什么需要**：现场一次 Svelte `effect_update_depth_exceeded` 死循环里，
 * `logEvent` 每帧被调一次，`POST /api/log` 每分钟按全局预算 30 条持续冲击，
 * 同时 `main.log` 无节流每 2ms 写一行——日志目录被写满 25+ MB，磁盘与主线程
 * 一起被拖慢，反过来让界面更卡。
 *
 * **两层闸门**：
 * 1. **指纹退避**：同一 `event + message` 在 `windowMs` 内只放行第一条，
 *    其余累计；窗口翻转时把累计数附在下一條的 `detail.suppressedDuplicates` 里，
 *    既压住噪声，也不掩盖「这里在刷屏」。
 * 2. **全局预算**：每分钟最多 `budgetPerMinute` 条（防止不同指纹一起刷）。
 *
 * 纯逻辑（无 DOM / 无 fetch），`node --test` 可直接覆盖。
 */

export type ClientLogLevel = 'debug' | 'info' | 'warn' | 'error';

export interface LogAdmission {
  /** 是否真的写这条日志。 */
  emit: boolean;
  /** 上一次窗口里被压掉的同指纹条数（>0 时调用方应随日志带上）。 */
  suppressed: number;
}

export interface LogThrottleOptions {
  /** 同指纹退避窗口（毫秒）。 */
  windowMs?: number;
  /** 全局预算窗口（毫秒）。 */
  budgetWindowMs?: number;
  /** 每个全局窗口最多放行多少条。 */
  budgetPerMinute?: number;
  now?: () => number;
}

interface FingerprintState {
  windowStart: number;
  suppressed: number;
}

const DEFAULT_WINDOW_MS = 60_000;
const DEFAULT_BUDGET_WINDOW_MS = 60_000;
const DEFAULT_BUDGET = 30;

export class LogFingerprintThrottle {
  readonly windowMs: number;
  readonly budgetWindowMs: number;
  readonly budgetPerMinute: number;
  private readonly now: () => number;
  private readonly fingerprints = new Map<string, FingerprintState>();
  private budgetStart = 0;
  private budgetLeft: number;

  constructor(options: LogThrottleOptions = {}) {
    this.windowMs = Number(options.windowMs ?? DEFAULT_WINDOW_MS);
    this.budgetWindowMs = Number(options.budgetWindowMs ?? DEFAULT_BUDGET_WINDOW_MS);
    this.budgetPerMinute = Math.max(1, Number(options.budgetPerMinute ?? DEFAULT_BUDGET));
    this.now = options.now ?? (() => Date.now());
    this.budgetLeft = this.budgetPerMinute;
  }

  /** 判定一条日志是否放行；被压掉的条数会累计到下一次放行时回报。 */
  admit(_level: ClientLogLevel | string, event: string, message: string): LogAdmission {
    const now = this.now();
    if (now - this.budgetStart >= this.budgetWindowMs) {
      this.budgetStart = now;
      this.budgetLeft = this.budgetPerMinute;
    }
    if (this.budgetLeft <= 0) return { emit: false, suppressed: 0 };
    this.budgetLeft -= 1;

    const key = `${event}\u0000${String(message ?? '').slice(0, 200)}`;
    const state = this.fingerprints.get(key);
    if (!state || now - state.windowStart >= this.windowMs) {
      const suppressed = state ? state.suppressed : 0;
      this.fingerprints.set(key, { windowStart: now, suppressed: 0 });
      return { emit: true, suppressed };
    }
    state.suppressed += 1;
    return { emit: false, suppressed: 0 };
  }

  /** 某指纹当前被压掉的条数（诊断/测试用）。 */
  suppressedCount(event: string, message: string): number {
    const key = `${event}\u0000${String(message ?? '').slice(0, 200)}`;
    return this.fingerprints.get(key)?.suppressed ?? 0;
  }

  reset(): void {
    this.fingerprints.clear();
    this.budgetStart = 0;
    this.budgetLeft = this.budgetPerMinute;
  }
}

/** 渲染进程共用的一份（`api.ts::logEvent` 用它）。 */
export const clientLogThrottle = new LogFingerprintThrottle();
