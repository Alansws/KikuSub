/**
 * 退出状态机（**无 Electron 依赖**，可用 `node --test` 直接驱动）。
 *
 * 为什么单独成模块：`⌘Q` 退出链路原先散在 `before-quit` / `win.on('close')` /
 * `quit:confirm` / `captureAndQuit` 四处，每处各写一遍「刷盘 → 杀内核 → 删文件」，
 * 顺序和超时都不一致。真机上因此出现三类故障（2026-12-12 取证）：
 *
 *  - **假退出**：有临时文件时 `before-quit` 把控制权交给渲染层 `quit:prompt`，
 *    渲染层一旦卡在 Svelte 异常循环里，主进程会一直等 5 分钟，**超时后执行的还是
 *    「取消退出」**——用户连按 ⌘Q 全被 `quitFlow` 吞掉。
 *  - **孤儿进程**：`finishQuit()` 发完异步 `stopSidecar()` 立刻 `app.quit()`，
 *    3 秒 SIGKILL 定时器带着 `.unref()` 来不及触发，detached 的 sidecar 活下来。
 *  - **丢数据**：`quit:confirm` 先杀 sidecar 再刷盘，刷盘请求打向已死端口（违反 K-1）。
 *
 * 现在只有一条收尾路径 `executeFinalQuit()`，顺序写死：
 *
 *   flush(1500ms) → unloadLocalModel(2000ms) → stopSidecar(4000ms) → 删未勾选文件 → exit(0)
 *
 * 两条逃生舱：
 *  - **渲染层 1.5s 未 ACK** → 跳过模态框，保留全部临时文件，直接退出；
 *  - **2 秒内二次 ⌘Q** → 取消模态框，保留全部临时文件，直接退出。
 *
 * 依赖全部可注入，所以 `desktop/test/quit-coordinator.test.cjs` 能把五条路径
 * （正常退 / 确认退 / 无 ACK 兜底 / 双击强制 / 进程组超时补 SIGKILL）逐条跑一遍。
 */

'use strict';

const { resolveKeepByConfig: defaultResolveKeepByConfig } = require('./files.cjs');
const {
  deriveConfigFromSelection,
  legacyPolicyFromConfig,
  normalizeConfig,
  quitPayload: buildQuitPayload,
} = require('./quitCleanup.cjs');

const STATE = {
  IDLE: 'idle',
  PROMPTING: 'prompting',
  FINISHING: 'finishing',
};

function createQuitCoordinator({
  log = () => {},
  /** 列出本次要问用户的临时文件 */
  listCandidates = () => [],
  /** 删掉未勾选的文件，返回 {removed, failed, freed, errors} */
  deleteCandidates = () => ({ removed: 0, failed: 0, freed: 0, errors: [] }),
  /** 退出刷盘前冲刷渲染层未失焦字幕编辑与最新播放头（硬超时 ≤ 300ms） */
  flushRenderer = async () => false,
  /** 退出前可选查询运行中后台任务（缺省时保持纯同步路径） */
  listActiveJobs = null,
  /** 内核同步刷盘（K-1） */
  flush = async () => false,
  /** 卸载本机 LM Studio 托管模型 */
  unloadLocalModel = async () => false,
  /** 等整棵 sidecar 进程树退出 */
  stopSidecar = async () => ({ ok: true }),
  /** 真正结束进程 */
  exitApp = () => {},
  sendToRenderer = () => {},
  hideWindow = () => {},
  hasWindow = () => true,
  /** 允许退出时的收尾（清启动失败计数） */
  onAllowedQuit = () => {},
  /**
   * 退出前清理策略（2026-12-12 · C5）：`ask` / `auto-default` / `auto-keep` / `auto-delete`。
   * 默认 `ask`——破坏性动作不该是默认值。
   */
  getPolicy = () => 'ask',
  /** 用户勾了「以后按这次的选择自动处理」时落盘（`preferences.json`）。 */
  setPolicy = () => {},
  /** 结构化配置读写（可选注入；缺省时自动从 getPolicy / setPolicy 兼容适配）。 */
  getConfig,
  setConfig,
  /** 按策略算出要保留的路径（实现是 `files.cjs::resolveKeepByPolicy`，注入以免耦合）。 */
  resolveKeep = () => [],
  resolveKeepByConfig = defaultResolveKeepByConfig,
  /** `quit:prompt` / `quit:get` 的载荷（必须同一份口径）。 */
  promptPayload = (files) => ({ files }),
  /** 收尾第一步：主进程自己的「正在退出」标志（阻止 sidecar 自动重启） */
  onTeardown = () => {},
  ackTimeoutMs = 1500,
  doublePressMs = 2000,
  promptTimeoutMs = 5 * 60 * 1000,
  now = Date.now,
  setTimer = (fn, ms) => setTimeout(fn, ms),
  clearTimer = (timer) => clearTimeout(timer),
} = {}) {
  let allowQuit = false;
  let quitting = false;
  let confirming = false;
  let checking = false;
  let checkAt = 0;
  /** @type {{kind:string, files:any[], activeJobs:any, promptAt:number, acked:boolean, ackTimer:any, longTimer:any}|null} */
  let flow = null;
  let finalPromise = null;

  function readConfig() {
    if (typeof getConfig === 'function') return normalizeConfig(getConfig());
    if (typeof getPolicy?.getConfig === 'function') return normalizeConfig(getPolicy.getConfig());
    return normalizeConfig(getPolicy());
  }

  function writeConfig(next) {
    const normalized = normalizeConfig(next);
    if (typeof setConfig === 'function') {
      setConfig(normalized);
    } else if (typeof setPolicy?.setConfig === 'function') {
      setPolicy.setConfig(normalized);
    } else {
      setPolicy(legacyPolicyFromConfig(normalized));
    }
  }

  function hasRichConfigSupport() {
    return typeof setConfig === 'function' || typeof setPolicy?.setConfig === 'function';
  }

  function clearFlowTimers(target) {
    if (!target) return;
    if (target.ackTimer) clearTimer(target.ackTimer);
    if (target.longTimer) clearTimer(target.longTimer);
    target.ackTimer = null;
    target.longTimer = null;
  }

  /**
   * 唯一的收尾路径。所有退出分支（无临时文件 / 确认清理 / 无窗口兜底 /
   * 无 ACK 兜底 / 双击强制 / 截图取证）都必须走到这里。
   */
  function executeFinalQuit({ files = [], keep = [], remove = false, kind = '' } = {}) {
    if (finalPromise) return finalPromise;
    confirming = true;
    quitting = true;
    onTeardown();
    // 先收起界面并告诉渲染层「这是在退出」：否则 stopSidecar 触发的 sidecar:down
    // 会被渲染层当成内核崩溃，弹出「正在启动转写内核…」遮罩，用户对着它等收尾。
    sendToRenderer('app:quitting');
    hideWindow();
    finalPromise = (async () => {
      let result = { removed: 0, failed: 0, freed: 0, errors: [] };
      // 0) 给渲染层 ≤300ms 冲刷未失焦编辑与最新 play.time，确保后端 flush 拿到最新状态
      try {
        await Promise.race([
          Promise.resolve(flushRenderer()),
          new Promise((resolve) => setTimer(() => resolve(false), 300)),
        ]);
      } catch (err) {
        log(`[quit] flushRenderer failed ${err && err.message ? err.message : err}`);
      }
      // 1) 刷盘：必须在内核还活着的时候发（K-1 两阶段 Flush 的主进程一侧）
      try {
        await flush();
      } catch (err) {
        log(`[quit] flush failed ${err && err.message ? err.message : err}`);
      }
      // 2) 卸载 KikuSub 托管加载的本机 LM Studio 模型（16 GB 联动内存）
      try {
        await unloadLocalModel();
      } catch (err) {
        log(`[quit] unload local model failed ${err && err.message ? err.message : err}`);
      }
      // 3) 等整棵进程树退出（SIGTERM → 2s → SIGKILL，超时再补一发）
      try {
        const info = await stopSidecar();
        if (info && info.ok === false) log(`[quit] sidecar stop ${info.reason || 'timeout'}`);
      } catch (err) {
        log(`[quit] stop sidecar failed ${err && err.message ? err.message : err}`);
      }
      // 4) 内核停手之后才删文件：反过来的话它可能正在写同一个代理/字幕
      if (remove && files.length) {
        try {
          result = deleteCandidates(files, keep) || result;
          log(
            `[quit] kind=${kind || 'quit'} removed=${result.removed} failed=${result.failed} ` +
              `freed=${result.freed} keep=${(keep || []).length}`,
          );
          if (result.errors && result.errors.length) log(`[quit] delete errors ${result.errors.join(' | ')}`);
        } catch (err) {
          log(`[quit] cleanup failed ${err && err.stack ? err.stack : err}`);
        }
      }
      allowQuit = true;
      exitApp(0);
      return { ok: true, ...result };
    })();
    return finalPromise;
  }

  function startPrompt(kind, files, activeJobs = null) {
    if (!hasWindow()) {
      // 没有窗口可问：宁可保留文件，也不在无人确认时删除
      log(`[quit] no window, keep ${files.length} temp files`);
      confirming = true;
      void executeFinalQuit({ files, keep: [], remove: false, kind });
      return;
    }
    const normalizedJobs = activeJobs && activeJobs.active ? activeJobs : null;
    flow = {
      kind,
      files,
      activeJobs: normalizedJobs,
      promptAt: now(),
      acked: false,
      ackTimer: null,
      longTimer: null,
    };
    log(`[quit] prompt kind=${kind} files=${files.length} activeJobs=${Boolean(normalizedJobs)}`);
    let payload = promptPayload(files);
    if (
      (typeof getConfig === 'function' || typeof getPolicy?.getConfig === 'function') &&
      files.some((f) => f && typeof f === 'object' && 'path' in f)
    ) {
      payload = { ...(payload && typeof payload === 'object' ? payload : {}), ...buildQuitPayload(files, readConfig()) };
    }
    if (normalizedJobs) {
      payload = { ...(payload && typeof payload === 'object' ? payload : {}), activeJobs: normalizedJobs };
    }
    sendToRenderer('quit:prompt', payload);
    // 渲染层卡死/陷入异常循环时，1.5s 内不会有任何回音。此时**不能**再等 5 分钟，
    // 也不能替用户删文件：保留全部临时文件，直接退出。
    flow.ackTimer = setTimer(() => {
      if (!flow || flow.acked) return;
      log('[quit] 渲染层未在超时内 ACK（可能卡死），保留临时文件并退出');
      clearFlowTimers(flow);
      flow = null;
      confirming = true;
      void executeFinalQuit({ files, keep: [], remove: false, kind });
    }, ackTimeoutMs);
    // 用户一直不选：取消退出（不删任何文件），而不是替他做决定
    flow.longTimer = setTimer(() => {
      if (!flow) return;
      log('[quit] prompt timeout, cancel quit');
      clearFlowTimers(flow);
      flow = null;
      confirming = false;
      sendToRenderer('quit:cancelled');
    }, promptTimeoutMs);
  }

  /** 渲染层已收到 `quit:prompt` 并挂出模态框（preload 自动回执）。 */
  function ack() {
    if (!flow || flow.acked) return false;
    flow.acked = true;
    if (flow.ackTimer) clearTimer(flow.ackTimer);
    flow.ackTimer = null;
    return true;
  }

  /** `app.on('before-quit')`：返回 true 表示调用方必须 `event.preventDefault()`（严守同步返回布尔值）。 */
  function beforeQuit() {
    if (allowQuit) {
      quitting = true;
      onAllowedQuit();
      return false;
    }
    if (checking) {
      if (now() - checkAt <= doublePressMs) {
        checking = false;
        log('[quit] 二次 ⌘Q（检测后台任务期间）：强制退出');
        forceQuit('double-press');
      }
      return true;
    }
    if (confirming || flow) {
      // 逃生舱：退出面板弹出期间再按一次 ⌘Q（2 秒内）直接强制退出，
      // 绝不把用户锁在「退不出去」的状态里。
      if (flow && now() - flow.promptAt <= doublePressMs) {
        log('[quit] 二次 ⌘Q：强制退出（保留全部临时文件）');
        forceQuit('double-press');
      }
      return true;
    }
    if (typeof listActiveJobs === 'function') {
      checking = true;
      checkAt = now();
      (async () => {
        let activeJobs = { active: false, kinds: [], labels: [] };
        try {
          const res = await listActiveJobs();
          if (res && res.active) {
            activeJobs = {
              active: true,
              kinds: Array.isArray(res.kinds) ? res.kinds : [],
              labels: Array.isArray(res.labels) ? res.labels : [],
            };
          }
        } catch {
          /* 查询失败安全降级为无运行任务 */
        }
        if (!checking || confirming || quitting || allowQuit) return;
        checking = false;
        const files = listCandidates();
        if (activeJobs.active) {
          startPrompt('quit', files, activeJobs);
          return;
        }
        if (!files.length) {
          confirming = true;
          void executeFinalQuit({ files: [], keep: [], remove: false, kind: 'quit' });
          return;
        }
        if (runByPolicy('quit', files)) return;
        startPrompt('quit', files, null);
      })();
      return true;
    }
    const files = listCandidates();
    if (!files.length) {
      confirming = true;
      void executeFinalQuit({ files: [], keep: [], remove: false, kind: 'quit' });
      return true;
    }
    if (runByPolicy('quit', files)) return true;
    startPrompt('quit', files);
    return true;
  }

  /**
   * 策略不是 `ask` 时跳过模态框，直接按策略收尾。
   *
   * **逃生舱不变**：这里仍然走 `executeFinalQuit()`，1.5s ACK 超时与双击 ⌘Q
   * 那两条路径在 `ask` 分支里原样保留。
   */
  function runByPolicy(kind, files) {
    const cfg = readConfig();
    if (cfg.mode === 'ask') {
      const nothingToClean =
        cfg.skipPromptWhenNothingToClean === true &&
        files.length > 0 &&
        files.every(
          (item) =>
            item &&
            typeof item === 'object' &&
            typeof item.defaultKeep === 'boolean' &&
            item.defaultKeep === true,
        );
      if (!nothingToClean) return false;
      const keep = files.map((item) => item.path);
      log(`[quit] skip prompt (nothing to clean) keep=${keep.length}/${files.length}`);
      confirming = true;
      void executeFinalQuit({
        files,
        keep,
        remove: false,
        kind: `${kind}:nothing-to-clean`,
      });
      return true;
    }
    if (cfg.mode === 'never') {
      const keep = files.map((item) => (item && typeof item === 'object' ? item.path : item));
      log(`[quit] mode=never keep=${keep.length}/${files.length}`);
      confirming = true;
      void executeFinalQuit({
        files,
        keep,
        remove: false,
        kind: `${kind}:auto-keep`,
      });
      return true;
    }
    const policy = legacyPolicyFromConfig(cfg);
    const isObjectList = files.every((item) => item && typeof item === 'object' && 'path' in item);
    const rawKeep = isObjectList ? resolveKeepByConfig(cfg, files) : resolveKeep(policy, files);
    const keep = Array.isArray(rawKeep) ? rawKeep : [];
    log(`[quit] policy=${policy} keep=${keep.length}/${files.length}`);
    confirming = true;
    void executeFinalQuit({
      files,
      keep,
      remove: keep.length < files.length,
      kind: `${kind}:${policy}`,
    });
    return true;
  }

  /** `win.on('close')`：返回 true 表示调用方必须 `event.preventDefault()`。 */
  function windowClose() {
    if (allowQuit || quitting) return false;
    if (confirming || flow) return true;
    const files = listCandidates();
    if (!files.length) return false;
    if (runByPolicy('close', files)) return true;
    startPrompt('close', files);
    return true;
  }

  /** `quit:confirm`：用户勾完要保留的文件。返回删除结果（IPC 直接回给渲染层）。 */
  function confirm(keepPaths, remember = false) {
    const current = flow;
    if (!current) return Promise.resolve({ ok: false, removed: 0, failed: 0 });
    clearFlowTimers(current);
    flow = null;
    const keep = Array.isArray(keepPaths) ? keepPaths : [];
    if (remember && current.files.length > 0) {
      const isObjectList =
        current.files.length > 0 &&
        current.files.every((item) => item && typeof item === 'object' && 'path' in item);
      if (hasRichConfigSupport() && isObjectList) {
        try {
          const nextConfig = deriveConfigFromSelection(current.files, keep, readConfig());
          writeConfig(nextConfig);
          log(`[quit] remember config=${JSON.stringify(nextConfig)}`);
        } catch (err) {
          log(`[quit] remember config failed ${err && err.message ? err.message : err}`);
        }
      } else {
        // 兼容旧单测（仅注入 setPolicy 且 files 为纯路径数组）
        const policy =
          keep.length === 0
            ? 'auto-delete'
            : keep.length >= current.files.length
              ? 'auto-keep'
              : 'auto-default';
        try {
          setPolicy(policy);
          log(`[quit] remember policy=${policy}`);
        } catch (err) {
          log(`[quit] remember policy failed ${err && err.message ? err.message : err}`);
        }
      }
    }
    return executeFinalQuit({
      files: current.files,
      keep,
      remove: current.files.length > 0,
      kind: current.kind,
    });
  }

  /** `quit:cancel`：用户点了取消，应用继续运行。 */
  function cancel() {
    if (!flow) return false;
    clearFlowTimers(flow);
    flow = null;
    confirming = false;
    log('[quit] cancelled by user');
    sendToRenderer('quit:cancelled');
    return true;
  }

  /** 强制退出：取消模态框、保留全部临时文件、走同一条收尾路径。 */
  function forceQuit(reason = 'forced') {
    if (flow) {
      clearFlowTimers(flow);
      flow = null;
    }
    sendToRenderer('quit:cancelled');
    log(`[quit] force quit | ${reason}（保留全部临时文件）`);
    return executeFinalQuit({ files: [], keep: [], remove: false, kind: reason });
  }

  function pendingFiles() {
    return flow ? flow.files : null;
  }

  function pendingActiveJobs() {
    return flow ? flow.activeJobs : null;
  }

  function snapshot() {
    return {
      state: finalPromise ? STATE.FINISHING : flow ? STATE.PROMPTING : STATE.IDLE,
      allowQuit,
      quitting,
      confirming,
      files: flow ? flow.files.length : 0,
      acked: flow ? flow.acked : false,
    };
  }

  return {
    beforeQuit,
    windowClose,
    confirm,
    cancel,
    ack,
    forceQuit,
    executeFinalQuit,
    pendingFiles,
    pendingActiveJobs,
    snapshot,
  };
}

module.exports = { createQuitCoordinator, STATE };
