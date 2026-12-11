/**
 * 本机存储、偏好与主进程日志（S10，2026-12-11 从 `main.cjs` 原样搬出）。
 *
 * 这一坨之所以能整体搬走：它们只依赖 `app` / `fs` / `path` / `isolation` / `aikey`
 * 与两个常量（`IS_DEV`、`REPO_ROOT`），不碰窗口、菜单、sidecar 生命周期。
 * 搬出来之后 `main.cjs` 只留一行解构：
 *
 *     const { loadPreferences, savePreferences, dataDir, ... } = createPrefs({ ... });
 *
 * **纯搬移**：函数体一字未改，只是从模块作用域变成闭包参数。
 * 为什么用工厂而不是直接 require 一个带状态的模块：`app` 在 Electron 里必须在
 * `app.whenReady()` 之后才可用，而 `IS_DEV` / `APP_ISOLATION` 是在 `main.cjs` 顶部
 * 现算的——工厂让这些依赖显式传入，也让单测能注入假的 `app`。
 */

const fs = require('node:fs');
const path = require('node:path');

const aikey = require('./aikey.cjs');
const isolation = require('./isolation.cjs');
const skill = require('./skill.cjs');

const AI_KEY_FIELDS = { global: 'aiKey', arbitrate: 'aiArbitrateKey' };

/**
 * @param {object} deps
 * @param {import('electron').App} deps.app
 * @param {string} deps.repoRoot
 * @param {boolean} deps.isDev
 * @param {object} deps.appIsolation  `isolation.readIsolation()` 的结果
 */
function createPrefs({ app, repoRoot, isDev, appIsolation }) {
  /** 用户可写目录：~/Library/Application Support/KikuSub（KIKUSUB_DATA_DIR 可覆盖）。 */
  function dataDir() {
    if (process.env.KIKUSUB_DATA_DIR) return process.env.KIKUSUB_DATA_DIR;
    // 试用版 / 双开包用独立数据根（见 APP_ISOLATION），正式包仍是 KikuSub。
    return isolation.resolveRoot({
      appData: app.getPath('appData'),
      dataDirName: isolation.dataDirName(appIsolation),
      env: process.env,
      allowOverride: Boolean(appIsolation.dataDirName),
    });
  }

  /** 开发模式沿用仓库目录；打包后是 Application Support。 */
  function baseDir() {
    return isDev ? repoRoot : dataDir();
  }

  function logsDir() {
    return path.join(baseDir(), 'outputs', 'logs');
  }

  /**
   * 应用级启动偏好（模型目录、主题、是否完成首次设置）。
   *
   * 为什么放在主进程：模型目录必须在 sidecar 启动前就定下来，它通过
   * `KIKUSUB_MODELS_DIR` 传给 Python；渲染进程/服务层都来不及参与。
   */
  function preferencesPath() {
    const override = (process.env.KIKUSUB_PREFERENCES_PATH || '').trim();
    return override || path.join(dataDir(), 'preferences.json');
  }

  function expandPath(raw) {
    const text = String(raw || '').trim();
    if (!text) return '';
    if (text === '~') return app.getPath('home');
    if (text.startsWith('~/')) return path.join(app.getPath('home'), text.slice(2));
    return path.resolve(text);
  }

  function loadPreferences() {
    try {
      const payload = JSON.parse(fs.readFileSync(preferencesPath(), 'utf8'));
      return payload && typeof payload === 'object' ? payload : {};
    } catch {
      return {};
    }
  }

  // ---- Agent 技能（一键配置）-----------------------------------------------
  //
  // 把随包的 skill 目录装到用户的技能根目录，供外部 agent（如 DeepSeek Harness）读取。
  // 目标根默认 `~/.agents/skills/`——DSH 会扫的用户级根之一；KIKUSUB_SKILL_ROOT 可覆盖。
  // 注意 `~/.claude/skills/` 是 Claude Code 的根，DSH **不扫**，装那里在 `/` 菜单里看不到。
  // 目标目录由主进程决定，**不接受渲染层传入**。
  function skillSourceDir() {
    return path.join(app.getAppPath(), 'resources', 'skill', 'kikusub-subtitle');
  }

  function skillTargetDir() {
    const override = (process.env.KIKUSUB_SKILL_ROOT || '').trim();
    return override || skill.defaultTargetDir({ home: app.getPath('home') });
  }

  // ---- AI 密钥（本机加密）---------------------------------------------------
  //
  // 刻意**不依赖系统钥匙串**：keychain 条目的 ACL 认的是代码签名要求，本项目以 DMG
  // 分发、ad-hoc 签名，每次发版 cdhash 都变，用户升级后就读不回旧条目——每个版本
  // 都要重填一次 Key，且没有 Developer ID 就无从修复。改成 0600 主密钥文件后，
  // 重装/升级/换 Electron 版本都不影响。实现见 desktop/main/aikey.cjs。
  function aiKeyField(scope) {
    return AI_KEY_FIELDS[scope] || AI_KEY_FIELDS.global;
  }

  function aiKeyFile() {
    return path.join(dataDir(), '.ai-key');
  }

  function writePreferences(payload) {
    const target = preferencesPath();
    fs.mkdirSync(path.dirname(target), { recursive: true });
    const tmp = `${target}.tmp-${process.pid}`;
    fs.writeFileSync(tmp, `${JSON.stringify(payload, null, 2)}\n`, 'utf8');
    fs.renameSync(tmp, target);
  }

  /** 读密钥；返回 `backend` 与 `broken`，调用方据此区分「没配」与「配了但读不出来」。 */
  function getAiKeyState(scope) {
    const blob = loadPreferences()[aiKeyField(scope)];
    if (typeof blob !== 'string' || !blob) {
      return { key: '', backend: 'none', broken: false, legacy: false };
    }

    if (aikey.isLocalBlob(blob)) {
      const key = aikey.decrypt(blob, aikey.readKeyFile(aiKeyFile()));
      return { key: key || '', backend: key ? 'local' : 'none', broken: !key, legacy: false };
    }

    // 历史遗留：更早的版本用 safeStorage 存的（base64 里有 `v10` 头）。本方案读不了，
    // 标记 broken 让用户重填一次，而不是静默当作"没配过"。
    return { key: '', backend: 'none', broken: true, legacy: true };
  }

  function setAiKey(raw, scope) {
    const text = String(raw || '').trim();
    if (!text) return clearAiKey(scope);
    try {
      const blob = aikey.encrypt(text, aikey.ensureKeyFile(aiKeyFile()));
      savePreferences({ [aiKeyField(scope)]: blob });
      return { ok: true, backend: 'local', persistent: true };
    } catch (err) {
      mainLog(`[ai-key] 加密保存失败：${err && err.message ? err.message : err}`);
      return { ok: false, reason: 'write-failed' };
    }
  }

  function getAiKey(scope) {
    return getAiKeyState(scope).key;
  }

  function clearAiKey(scope) {
    const prefs = loadPreferences();
    const field = aiKeyField(scope);
    if (field in prefs) {
      delete prefs[field];
      try {
        writePreferences(prefs);
      } catch (err) {
        mainLog(`[ai-key] 清除失败：${err && err.message ? err.message : err}`);
        return { ok: false };
      }
    }
    return { ok: true };
  }

  function savePreferences(patch) {
    const target = preferencesPath();
    const merged = { ...loadPreferences(), ...patch };
    fs.mkdirSync(path.dirname(target), { recursive: true });
    const tmp = `${target}.tmp-${process.pid}`;
    fs.writeFileSync(tmp, `${JSON.stringify(merged, null, 2)}\n`, 'utf8');
    fs.renameSync(tmp, target);
    return merged;
  }

  /**
   * 主进程自己的日志（`outputs/logs/main.log`，5MB 轮转一次）。
   *
   * 为什么单独一份：渲染层与 sidecar 的日志都进 `kikusub.log`，而「窗口没起来」
   * 「为什么退出」这些只在主进程里，用户看不到终端。单独写一份 `main.log`，
   * 让设置页的「打开日志目录」能拿到完整链路。
   */
  function mainLog(message) {
    try {
      const dir = logsDir();
      fs.mkdirSync(dir, { recursive: true });
      const file = path.join(dir, 'main.log');
      try {
        if (fs.statSync(file).size > 5 * 1024 * 1024) {
          // Windows 上 rename 到已存在的 .1 会失败；先删旧备份
          try {
            fs.unlinkSync(`${file}.1`);
          } catch {
            /* 还没有旧备份 */
          }
          fs.renameSync(file, `${file}.1`);
        }
      } catch {
        /* 文件还不存在 */
      }
      fs.appendFileSync(file, `${new Date().toISOString()} ${message}\n`, 'utf8');
    } catch {
      /* 日志失败不能影响主流程 */
    }
  }

  /**
   * 清空主进程自己的 `main.log` 与它的轮转备份。
   *
   * sidecar 的「清空全部日志」只能处理它自己持有的 handler；主进程的日志由这里
   * 负责。主进程每次写日志都是 appendFileSync（没有长期持有的 fd），所以直接截断
   * 活动文件是安全的；备份文件直接删除。
   */
  function clearMainLogs() {
    let removed = 0;
    let freed = 0;
    try {
      const dir = logsDir();
      let entries = [];
      try {
        entries = fs.readdirSync(dir);
      } catch {
        return { removed, freed };
      }
      for (const name of entries) {
        if (name !== 'main.log' && !name.startsWith('main.log.')) continue;
        const full = path.join(dir, name);
        try {
          const stat = fs.statSync(full);
          if (name === 'main.log') {
            fs.writeFileSync(full, '');
          } else {
            fs.unlinkSync(full);
            removed += 1;
          }
          freed += stat.size;
        } catch {
          /* 单个文件失败不影响其他文件 */
        }
      }
    } catch {
      /* 日志清理失败不能拖垮应用 */
    }
    return { removed, freed };
  }

  return {
    dataDir,
    baseDir,
    logsDir,
    preferencesPath,
    expandPath,
    loadPreferences,
    writePreferences,
    savePreferences,
    skillSourceDir,
    skillTargetDir,
    aiKeyField,
    aiKeyFile,
    getAiKeyState,
    setAiKey,
    getAiKey,
    clearAiKey,
    mainLog,
    clearMainLogs,
  };
}

module.exports = { createPrefs, AI_KEY_FIELDS };
