/**
 * sidecar 进程树的生命周期（**无 Electron 依赖**，可用 `node --test` 直接驱动）。
 *
 * 为什么单独成模块（内存生命周期专项 Phase 0 / 红线 11）：
 * `main.cjs` 原本把「杀进程组 / 等进程树退出 / 退出前刷盘」全塞在自己的 1769 行里，
 * 结果三个缺陷都藏在这一坨里：
 *
 *  1. `stopSidecar()` 的 3 秒 SIGKILL 定时器挂了 `.unref()`——Electron 先退出，
 *     定时器跟着蒸发，detached 的 sidecar 就带着几 GB 模型成了孤儿进程；
 *  2. `finishQuit()` 只调异步 `stopSidecar()` 便立刻 `app.quit()`，从不等待；
 *  3. `quit:confirm` 先杀 sidecar 再刷盘，刷盘请求打向已死端口（违反 K-1 契约）。
 *
 * 所以这里把「怎么杀」和「怎么等」抽成可注入的纯逻辑：`getChild` / `getHandshake`
 * 由主进程提供，`kill` / `request` 可在测试里替换。**没有一处 `require('electron')`**。
 */

'use strict';

const http = require('node:http');

/**
 * @param {object} deps
 * @param {() => import('node:child_process').ChildProcess | null} deps.getChild
 * @param {() => {port:number, token:string} | null} deps.getHandshake
 * @param {(line: string) => void} [deps.log]
 * @param {string} [deps.platform]
 * @param {Function} [deps.kill]  `process.kill`（测试注入）
 * @param {Function} [deps.request] `http.request`（测试注入）
 * @param {number} [deps.sigkillDelayMs] SIGTERM → SIGKILL 的升级间隔
 */
function createSidecarLifecycle({
  getChild,
  getHandshake = () => null,
  log = () => {},
  platform = process.platform,
  kill = process.kill.bind(process),
  request = http.request,
  sigkillDelayMs = 2000,
} = {}) {
  /** sidecar 以 detached 启动，是进程组组长；负 pid 一次覆盖它和 ffmpeg 等子进程。 */
  function killProcessGroup(child, signal) {
    if (!child || !child.pid || platform === 'win32') return false;
    try {
      kill(-child.pid, signal);
      return true;
    } catch {
      return false;
    }
  }

  function processGroupAlive(child) {
    if (!child || !child.pid || platform === 'win32') return false;
    try {
      kill(-child.pid, 0);
      return true;
    } catch {
      return false;
    }
  }

  /** 杀整棵 sidecar 进程树；组不存在时才退回只杀直接子进程。 */
  function killSidecarTree(child, signal) {
    if (!child || !child.pid) return;
    if (platform === 'win32') {
      try {
        // 延迟 require：非 Windows 上不该为了一个分支去加载 child_process 的重活
        require('node:child_process').spawnSync('taskkill', ['/pid', String(child.pid), '/T', '/F']);
      } catch {
        /* ignore */
      }
      return;
    }
    if (killProcessGroup(child, signal)) {
      log(`[sidecar] group ${signal} -> pid=${child.pid}`);
      return;
    }
    log(`[sidecar] group ${signal} failed，退回单进程 -> pid=${child.pid}`);
    try {
      child.kill(signal);
    } catch {
      /* 已退出 */
    }
  }

  /**
   * 发 SIGTERM 并挂一个**带引用**的 SIGKILL 升级定时器。
   *
   * `child.killed` 只表示「信号发出去了」，不代表进程已退出——用它判断会让升级
   * 永远不执行。所以这里判 `exitCode/signalCode`，并且定时器**不能 unref**：
   * unref 之后只要主进程先退出，定时器就没了，孤儿进程就是这么留下的。
   */
  function stopSidecar({ delayMs = sigkillDelayMs } = {}) {
    const child = getChild();
    if (!child) {
      log('[sidecar] stop skipped: no child');
      return null;
    }
    log(`[sidecar] stop pid=${child.pid} exit=${child.exitCode} signal=${child.signalCode}`);
    killSidecarTree(child, 'SIGTERM');
    const timer = setTimeout(() => {
      if (child.exitCode === null && child.signalCode === null) {
        killSidecarTree(child, 'SIGKILL');
      } else if (processGroupAlive(child)) {
        // sidecar 自己退了，但它启动的 ffmpeg 还在组里
        killSidecarTree(child, 'SIGKILL');
      }
    }, delayMs);
    return timer;
  }

  /**
   * 等 sidecar 与它的子进程都退出（最多 `timeoutMs`），**超时必补一发 SIGKILL**。
   *
   * 与旧实现的差别：`setTimeout(finish, timeoutMs).unref()` 换成了带引用、且
   * 触发时先同步 `killSidecarTree(child, 'SIGKILL')` 再 resolve。用户按下 ⌘Q 之后
   * 4 秒内进程树必须 0 残留，靠的就是这一发。
   */
  function stopSidecarAndWait(timeoutMs = 4000) {
    return new Promise((resolve) => {
      const child = getChild();
      if (!child) {
        resolve({ ok: true, reason: 'no-child' });
        return;
      }
      let done = false;
      let pollTimer = null;
      let hardTimer = null;
      let killTimer = null;
      const finish = (info) => {
        if (done) return;
        done = true;
        if (pollTimer) clearInterval(pollTimer);
        if (hardTimer) clearTimeout(hardTimer);
        if (killTimer) clearTimeout(killTimer);
        resolve(info);
      };
      // 被信号杀掉时 exitCode 是 null、只有 signalCode 有值；只判 exitCode 会让这里
      // 永远等满 timeoutMs（sidecar 明明 0.3 秒就退了）。
      const exited = () => child.exitCode !== null || child.signalCode !== null;
      const check = () => {
        if (exited() && !processGroupAlive(child)) finish({ ok: true, reason: 'exited' });
      };
      child.once('exit', check);
      pollTimer = setInterval(check, 120);
      killTimer = stopSidecar();
      hardTimer = setTimeout(() => {
        log(`[sidecar] wait timeout ${timeoutMs}ms，补发 SIGKILL`);
        killSidecarTree(child, 'SIGKILL');
        finish({ ok: false, reason: 'timeout' });
      }, timeoutMs);
    });
  }

  /** 向 sidecar 发一次 JSON POST，硬超时；任何失败都 resolve，绝不 reject。 */
  function postJson(path, body, timeoutMs) {
    return new Promise((resolve) => {
      const handshake = getHandshake();
      if (!handshake || !handshake.port || !handshake.token) {
        resolve(false);
        return;
      }
      let settled = false;
      let timer = null;
      let req = null;
      const done = (ok) => {
        if (settled) return;
        settled = true;
        if (timer) clearTimeout(timer);
        resolve(ok);
      };
      const payload = Buffer.from(JSON.stringify(body));
      try {
        req = request(
          {
            host: '127.0.0.1',
            port: handshake.port,
            path,
            method: 'POST',
            headers: {
              'Content-Type': 'application/json',
              'Content-Length': payload.length,
              Authorization: `Bearer ${handshake.token}`,
            },
          },
          (res) => {
            const chunks = [];
            res.on('data', (chunk) => chunks.push(chunk));
            res.on('end', () => {
              const ok = res.statusCode >= 200 && res.statusCode < 300;
              if (ok && path === '/api/session/flush' && chunks.length) {
                try {
                  const parsed = JSON.parse(Buffer.concat(chunks).toString('utf8'));
                  log(
                    `[quit] flush ok projects=${parsed.flushed_projects ?? parsed.flushed_sessions ?? 0} total_cues=${parsed.total_cues ?? parsed.cues ?? 0}`,
                  );
                } catch {
                  /* 忽略解析失败 */
                }
              }
              done(ok);
            });
          },
        );
      } catch (err) {
        log(`[quit] ${path} request failed ${err && err.message ? err.message : err}`);
        done(false);
        return;
      }
      req.on('error', (err) => {
        log(`[quit] ${path} error ${err && err.message ? err.message : err}`);
        done(false);
      });
      req.setTimeout(timeoutMs, () => {
        try {
          req.destroy();
        } catch {
          /* 已结束 */
        }
        done(false);
      });
      req.write(payload);
      req.end();
      timer = setTimeout(() => done(false), timeoutMs);
    });
  }

  /**
   * 退出第一阶段：让内核把工作区**同步**刷盘，再允许进程消失（K-1 契约）。
   *
   * 三个约束缺一个就会变成「⌘Q 卡住」：只在握手成功时发；硬超时 1500ms
   * （内核 lifespan shutdown 里还有一次 `flush_all()` 兜底）；任何异常都 resolve。
   */
  function flushWorkspaceBeforeQuit(timeoutMs = 1500) {
    return postJson('/api/session/flush', { reason: 'quit', stop: true }, timeoutMs);
  }

  /**
   * 退出阶段卸载 KikuSub 托管加载的本机 LM Studio 模型（16.16 GB 联动内存）。
   *
   * `managed_only: true` 只卸托管模型：用户在 LM Studio 里自己跑的别的模型不会被
   * 误杀。硬超时 2000ms，失败静默——退出路径上不允许任何东西把用户卡住。
   */
  function unloadLocalModelBeforeQuit(timeoutMs = 2000) {
    return postJson('/api/ai/local-model/unload', { reason: 'quit', managed_only: true }, timeoutMs);
  }

  /**
   * 退出前查询当前是否有后台长任务在跑（转写 / 导出 / 代理 / 本机 AI 批处理）。
   * 任何异常或超时均安全降级为无运行任务，绝不卡死退出。
   */
  function getActiveJobsBeforeQuit(timeoutMs = 500) {
    const fallback = { active: false, kinds: [], labels: [] };
    const handshake = getHandshake();
    if (!handshake || !handshake.port || !handshake.token) {
      return Promise.resolve(fallback);
    }
    return new Promise((resolve) => {
      let settled = false;
      let timer = null;
      let req = null;
      const done = (val) => {
        if (settled) return;
        settled = true;
        if (timer) clearTimeout(timer);
        resolve(val);
      };
      try {
        req = request(
          {
            host: '127.0.0.1',
            port: handshake.port,
            path: '/api/jobs/active-summary',
            method: 'GET',
            headers: { Authorization: `Bearer ${handshake.token}` },
          },
          (res) => {
            const chunks = [];
            res.on('data', (c) => chunks.push(c));
            res.on('end', () => {
              if (res.statusCode < 200 || res.statusCode >= 300) return done(fallback);
              try {
                const parsed = JSON.parse(Buffer.concat(chunks).toString('utf8'));
                done({
                  active: Boolean(parsed && parsed.active),
                  kinds: Array.isArray(parsed?.kinds) ? parsed.kinds : [],
                  labels: Array.isArray(parsed?.labels) ? parsed.labels : [],
                });
              } catch {
                done(fallback);
              }
            });
          },
        );
      } catch {
        done(fallback);
        return;
      }
      req.on('error', () => done(fallback));
      req.setTimeout(timeoutMs, () => {
        try {
          req.destroy();
        } catch {
          /* 已结束 */
        }
        done(fallback);
      });
      req.end();
      timer = setTimeout(() => done(fallback), timeoutMs);
    });
  }

  return {
    killProcessGroup,
    processGroupAlive,
    killSidecarTree,
    stopSidecar,
    stopSidecarAndWait,
    flushWorkspaceBeforeQuit,
    unloadLocalModelBeforeQuit,
    getActiveJobsBeforeQuit,
  };
}

module.exports = { createSidecarLifecycle };
