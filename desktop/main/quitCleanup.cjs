/**
 * 退出清理的 IPC 与策略（2026-12-12 · 问题四 C5）。
 *
 * 为什么单独成文件：`main.cjs` 有大文件预算（红线 11，1537 行），而退出清理这块
 * 从「两类文件逐条勾选」长成了「分组 + 默认策略 + 记住选择」，塞进主进程会直接超。
 * 这里只做两件事：**注册 `quit:*` 五条 IPC**、**把策略读写包成一对函数**；
 * 真正的判定（默认保留、分组汇总）在 `files.cjs` 的纯函数里。
 *
 * 策略枚举（存 `preferences.json` 的 `quitCleanup`）：
 *
 * - `ask` —— 每次询问（默认值：破坏性动作不该是默认）；
 * - `auto-default` —— 按推荐：当前影片的代理保留、其它清理（既不是全留也不是全删）；
 * - `auto-keep` —— 全部保留；
 * - `auto-delete` —— 全部删除。
 */

'use strict';

const path = require('node:path');
const { computeDefaultKeep, summarizeCleanup } = require('./files.cjs');

const POLICIES = ['ask', 'auto-default', 'auto-keep', 'auto-delete'];
const MODES = ['ask', 'auto', 'never'];
const FRAGMENT_RULES = ['superseded', 'all', 'keep'];
const PROXY_RULES = ['non-current', 'all', 'keep'];

const DEFAULT_CONFIG = Object.freeze({
  mode: 'ask',
  fragments: 'superseded',
  proxies: 'non-current',
  skipPromptWhenNothingToClean: true,
});

/** 任何非法值一律回落到 `ask`（宁多问一句，不默默删东西）。 */
function normalizePolicy(value) {
  return POLICIES.includes(value) ? value : 'ask';
}

/** 将旧版字符串策略或部分对象规范化为完整的 `QuitCleanupConfig`。 */
function normalizeConfig(raw) {
  if (typeof raw === 'string') {
    if (raw === 'auto-default') {
      return { ...DEFAULT_CONFIG, mode: 'auto', fragments: 'superseded', proxies: 'non-current' };
    }
    if (raw === 'auto-keep') {
      return { ...DEFAULT_CONFIG, mode: 'never', fragments: 'keep', proxies: 'keep' };
    }
    if (raw === 'auto-delete') {
      return { ...DEFAULT_CONFIG, mode: 'auto', fragments: 'all', proxies: 'all' };
    }
    return { ...DEFAULT_CONFIG };
  }
  if (!raw || typeof raw !== 'object') {
    return { ...DEFAULT_CONFIG };
  }
  return {
    mode: MODES.includes(raw.mode) ? raw.mode : DEFAULT_CONFIG.mode,
    fragments: FRAGMENT_RULES.includes(raw.fragments) ? raw.fragments : DEFAULT_CONFIG.fragments,
    proxies: PROXY_RULES.includes(raw.proxies) ? raw.proxies : DEFAULT_CONFIG.proxies,
    skipPromptWhenNothingToClean:
      typeof raw.skipPromptWhenNothingToClean === 'boolean'
        ? raw.skipPromptWhenNothingToClean
        : DEFAULT_CONFIG.skipPromptWhenNothingToClean,
  };
}

/** 把结构化 `QuitCleanupConfig` 映射回旧版 4 档字符串，供 `quit:get-policy` 兼容。 */
function legacyPolicyFromConfig(config) {
  const cfg = normalizeConfig(config);
  if (cfg.mode === 'ask') return 'ask';
  if (cfg.mode === 'never') return 'auto-keep';
  if (cfg.fragments === 'all' && cfg.proxies === 'all') return 'auto-delete';
  if (cfg.fragments === 'keep' && cfg.proxies === 'keep') return 'auto-keep';
  return 'auto-default';
}

/**
 * 按各组勾选结果精确推导 `QuitCleanupConfig`（修复「推荐全删被误存为 auto-delete」Bug）。
 * 只要本组选择与推荐规则（片段=superseded、代理=non-current）一致，优先存为推荐规则。
 */
function deriveConfigFromSelection(files, keepPaths, baseConfig) {
  const base = normalizeConfig(baseConfig);
  const list = Array.isArray(files) ? files : [];
  const keepSet = new Set((Array.isArray(keepPaths) ? keepPaths : []).map((p) => path.resolve(String(p))));
  const isKept = (item) => keepSet.has(path.resolve(String(item.path)));

  const deriveGroupRule = (kind, recommendedRule, fallbackRule) => {
    const groupFiles = list.filter((item) => (item.kind === 'proxy' ? 'proxy' : 'fragment') === kind);
    if (groupFiles.length === 0) return fallbackRule;
    const recConfig = { fragments: 'superseded', proxies: 'non-current' };
    const matchesRecommended = groupFiles.every((item) => isKept(item) === computeDefaultKeep(item, recConfig));
    if (matchesRecommended) return recommendedRule;
    if (groupFiles.every((item) => isKept(item))) return 'keep';
    if (groupFiles.every((item) => !isKept(item))) return 'all';
    return recommendedRule;
  };

  const fragments = deriveGroupRule('fragment', 'superseded', base.fragments);
  const proxies = deriveGroupRule('proxy', 'non-current', base.proxies);
  const allKept = list.length > 0 && list.every((item) => isKept(item));
  const mode = allKept && fragments === 'keep' && proxies === 'keep' ? 'never' : 'auto';

  return {
    mode,
    fragments,
    proxies,
    skipPromptWhenNothingToClean: base.skipPromptWhenNothingToClean,
  };
}

/**
 * `quit:prompt` 与 `quit:get` 必须返回**完全一致**的结构。
 *
 * 页面可能比 `before-quit` 晚挂载：那时走 `quit:get` 补问，如果两份载荷结构不同，
 * 面板会一半有分组、一半只有裸文件列表。
 */
function quitPayload(files, policyOrConfig) {
  const config = normalizeConfig(policyOrConfig);
  return {
    files,
    summary: summarizeCleanup(files, config),
    policy: legacyPolicyFromConfig(config),
    config,
  };
}

/**
 * 策略读写（`preferences.json::quitCleanup`）。
 *
 * 偏好文件的读写由主进程注入：这里不 require `files.cjs` 之外的任何东西，
 * `node --test` 才能用假 prefs 驱动。
 */
function createCleanupPolicyStore({ loadPreferences, savePreferences }) {
  const getConfig = () => normalizeConfig(loadPreferences().quitCleanup);
  const setConfig = (next) => {
    const normalized = normalizeConfig(next);
    savePreferences({ ...loadPreferences(), quitCleanup: normalized });
    return normalized;
  };
  const get = () => legacyPolicyFromConfig(getConfig());
  const set = (policy) => {
    setConfig(normalizeConfig(policy));
  };
  // 挂在函数属性上，让未改动的 `main.cjs` 接线行也能无损传递结构化读写能力
  get.getConfig = getConfig;
  get.setConfig = setConfig;
  set.setConfig = setConfig;
  return { get, set, getConfig, setConfig };
}

function registerQuitIpc(ipcMain, quit, deps = {}) {
  const { getPolicy = () => 'ask', setPolicy = () => {} } = deps;
  const readConfig = () =>
    typeof deps.getConfig === 'function'
      ? normalizeConfig(deps.getConfig())
      : typeof getPolicy.getConfig === 'function'
        ? normalizeConfig(getPolicy.getConfig())
        : normalizeConfig(getPolicy());
  const writeConfig = (next) => {
    const normalized = normalizeConfig(next);
    if (typeof deps.setConfig === 'function') {
      deps.setConfig(normalized);
    } else if (typeof setPolicy.setConfig === 'function') {
      setPolicy.setConfig(normalized);
    } else {
      setPolicy(legacyPolicyFromConfig(normalized));
    }
    return normalized;
  };

  // 页面可能比 before-quit 晚挂载，启动时补问一次当前待确认的清单。
  ipcMain.handle('quit:get', () => {
    const files = quit.pendingFiles();
    const activeJobs = quit.pendingActiveJobs ? quit.pendingActiveJobs() : null;
    if (!files && !activeJobs?.active) return null;
    const payload = quitPayload(files || [], readConfig());
    if (activeJobs?.active) payload.activeJobs = activeJobs;
    return payload;
  });

  // 渲染层收到 `quit:prompt` 后立刻回执：主进程据此确认「模态框真的挂出来了」，
  // 1.5s 内没有回执就按「渲染层卡死」处理（跳过模态框、保留文件、直接退出）。
  ipcMain.on('quit:ack', () => quit.ack());

  // 第二个参数是「以后按这次的选择自动处理」：勾了就把策略落盘。
  ipcMain.handle('quit:confirm', (_event, keepPaths, remember) =>
    quit.confirm(keepPaths, Boolean(remember)),
  );

  ipcMain.handle('quit:cancel', () => quit.cancel());

  // 设置页「退出前清理策略」选择器：让用户在退出面板记住选择后还能改回「每次询问」。
  ipcMain.handle('quit:get-policy', () => legacyPolicyFromConfig(readConfig()));
  ipcMain.handle('quit:set-policy', (_event, policy) => {
    const next = normalizePolicy(policy);
    writeConfig(normalizeConfig(next));
    return next;
  });

  ipcMain.handle('quit:get-config', () => readConfig());
  ipcMain.handle('quit:set-config', (_event, config) => writeConfig(config));

  ipcMain.handle('quit:reveal', (_event, filePath) => {
    const pending = quit.pendingFiles();
    if (!Array.isArray(pending) || !filePath) return false;
    const target = path.resolve(String(filePath));
    const allowed = pending.some(
      (item) => item && item.path && path.resolve(String(item.path)) === target,
    );
    if (!allowed) return false;
    const reveal =
      deps.showItemInFolder || ((p) => require('electron').shell.showItemInFolder(p));
    reveal(target);
    return true;
  });
}

/**
 * 退出刷盘前给渲染层 ≤300ms 冲刷未失焦字幕编辑与最新播放头。
 */
function createRendererFlusher(ipcMain, sendToRenderer, timeoutMs = 300) {
  return () =>
    new Promise((resolve) => {
      let settled = false;
      const finish = (ok) => {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        ipcMain.removeListener('quit:flush-renderer-done', onDone);
        resolve(ok);
      };
      const onDone = () => finish(true);
      const timer = setTimeout(() => finish(false), timeoutMs);
      ipcMain.once('quit:flush-renderer-done', onDone);
      try {
        sendToRenderer('quit:flush-renderer');
      } catch {
        finish(false);
      }
    });
}

module.exports = {
  DEFAULT_CONFIG,
  POLICIES,
  createCleanupPolicyStore,
  createRendererFlusher,
  deriveConfigFromSelection,
  legacyPolicyFromConfig,
  normalizeConfig,
  normalizePolicy,
  quitPayload,
  registerQuitIpc,
};
