'use strict';

const path = require('node:path');

/**
 * 注册 Agent 生态相关 IPC（cli:* 与 skill:*）。
 *
 * 从 main.cjs 拆出以控制主进程入口文件体积预算，同时集中透传
 * `skill:install` 的 `needsConfirm` 保护信号与 `cli:configure-path`。
 */
function registerAgentIpc({
  ipcMain,
  app,
  cli,
  skill,
  repoRoot,
  skillSourceDir,
  skillTargetDir,
  dataDir,
  mainLog,
}) {
  function cliTarget() {
    return cli.targetPath({
      isPackaged: app.isPackaged,
      execPath: process.execPath,
      resourcesPath: process.resourcesPath,
      repoRoot,
    });
  }

  function cliPayload() {
    const home = app.getPath('home');
    return {
      ...cli.status({ home, target: cliTarget(), pathEnv: process.env.PATH }),
      hint: cli.pathHint({ home }),
    };
  }

  ipcMain.handle('cli:status', () => {
    try {
      return { ok: true, ...cliPayload() };
    } catch (err) {
      return { ok: false, error: err && err.message ? err.message : String(err) };
    }
  });

  ipcMain.handle('cli:install', () => {
    try {
      const result = cli.install({ home: app.getPath('home'), target: cliTarget() });
      return { ...result, ...cliPayload() };
    } catch (err) {
      mainLog(`[cli] 安装失败：${err && err.message ? err.message : err}`);
      return { ok: false, error: err && err.message ? err.message : String(err) };
    }
  });

  ipcMain.handle('cli:uninstall', () => {
    try {
      return cli.uninstall({ home: app.getPath('home'), target: cliTarget() });
    } catch (err) {
      return { ok: false, error: err && err.message ? err.message : String(err) };
    }
  });

  ipcMain.handle('cli:configure-path', () => {
    try {
      const res = cli.configurePath({ home: app.getPath('home') });
      return { ...res, ...cliPayload() };
    } catch (err) {
      mainLog(`[cli] 配置 PATH 失败：${err && err.message ? err.message : err}`);
      return { ok: false, error: err && err.message ? err.message : String(err) };
    }
  });

  ipcMain.handle('skill:status', () => {
    try {
      return {
        ok: true,
        ...skill.status({
          sourceDir: skillSourceDir(),
          targetDir: skillTargetDir(),
          appVersion: app.getVersion(),
        }),
      };
    } catch (err) {
      return { ok: false, error: err && err.message ? err.message : String(err) };
    }
  });

  ipcMain.handle('skill:install', (_event, paths, opts) => {
    try {
      return skill.install({
        sourceDir: skillSourceDir(),
        targetDir: skillTargetDir(),
        paths: paths && typeof paths === 'object' ? paths : {},
        appVersion: app.getVersion(),
        force: Boolean(opts && opts.force),
        backupDir: path.join(dataDir(), 'skill-backups'),
      });
    } catch (err) {
      mainLog(`[skill] 安装失败：${err && err.message ? err.message : err}`);
      return { ok: false, error: err && err.message ? err.message : String(err) };
    }
  });
}

module.exports = { registerAgentIpc };
