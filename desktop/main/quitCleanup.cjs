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

const { summarizeCleanup } = require('./files.cjs');

const POLICIES = ['ask', 'auto-default', 'auto-keep', 'auto-delete'];

/** 任何非法值一律回落到 `ask`（宁多问一句，不默默删东西）。 */
function normalizePolicy(value) {
  return POLICIES.includes(value) ? value : 'ask';
}

/**
 * `quit:prompt` 与 `quit:get` 必须返回**完全一致**的结构。
 *
 * 页面可能比 `before-quit` 晚挂载：那时走 `quit:get` 补问，如果两份载荷结构不同，
 * 面板会一半有分组、一半只有裸文件列表。
 */
function quitPayload(files, policy) {
  return { files, summary: summarizeCleanup(files), policy: normalizePolicy(policy) };
}

/**
 * 策略读写（`preferences.json::quitCleanup`）。
 *
 * 偏好文件的读写由主进程注入：这里不 require `files.cjs` 之外的任何东西，
 * `node --test` 才能用假 prefs 驱动。
 */
function createCleanupPolicyStore({ loadPreferences, savePreferences }) {
  return {
    get() {
      const value = loadPreferences().quitCleanup;
      return typeof value === 'string' && value ? normalizePolicy(value) : 'ask';
    },
    set(policy) {
      savePreferences({ ...loadPreferences(), quitCleanup: normalizePolicy(policy) });
    },
  };
}

function registerQuitIpc(ipcMain, quit, deps = {}) {
  const { getPolicy = () => 'ask', setPolicy = () => {} } = deps;

  // 页面可能比 before-quit 晚挂载，启动时补问一次当前待确认的清单。
  ipcMain.handle('quit:get', () => {
    const files = quit.pendingFiles();
    return files ? quitPayload(files, getPolicy()) : null;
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
  ipcMain.handle('quit:get-policy', () => normalizePolicy(getPolicy()));
  ipcMain.handle('quit:set-policy', (_event, policy) => {
    const next = normalizePolicy(policy);
    setPolicy(next);
    return next;
  });
}

module.exports = {
  POLICIES,
  createCleanupPolicyStore,
  normalizePolicy,
  quitPayload,
  registerQuitIpc,
};
