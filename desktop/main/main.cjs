/**
 * KikuSub 主进程。
 *
 * 职责（对应改造规划 §2）：
 *  - 窗口：hiddenInset 标题栏 / vibrancy / 单实例 / 全屏
 *  - 菜单：⌘Z 必须真的接到渲染进程的撤回栈（不能用 role:'undo'，那是 DOM 撤销）
 *  - 文件关联：.mkv/.mp4/.srt/.vtt 双击打开、Dock 拖放、最近打开
 *  - sidecar 生命周期：启动即拉起、before-quit 必杀、崩溃自动重启（上限 3 次）
 *
 * 进程间约定：sidecar 以 `--port 0` 启动，stdout 首行是
 * `{"event":"ready","port":…,"token":…}`；主进程读到后注入渲染进程。
 */

// Electron 的 CJS 包在 ESM 下没有具名导出，只能默认导入再解构
const {
  app,
  BrowserWindow,
  clipboard,
  dialog,
  ipcMain,
  Menu,
  nativeTheme,
  shell,
} = require('electron');
const { spawn, spawnSync } = require('node:child_process');
const fs = require('node:fs');
const http = require('node:http');
const os = require('node:os');
const path = require('node:path');
const { pathToFileURL } = require('node:url');
const aikey = require('./aikey.cjs');
const launchguard = require('./launchguard.cjs');
const skill = require('./skill.cjs');
const cli = require('./cli.cjs');
const windowmode = require('./windowmode.cjs');
const isolation = require('./isolation.cjs');
const {
  deleteCleanupCandidates,
  listCleanupCandidates,
  pruneLogs,
} = require('./files.cjs');

const DESKTOP_ROOT = path.resolve(__dirname, '..');
const REPO_ROOT = path.resolve(DESKTOP_ROOT, '..');

const IS_DEV = !app.isPackaged;

/**
 * 双开 / 试用版隔离标识（2026-11-26）。
 *
 * 正式包没有 `Contents/Resources/app-isolation.json`，行为与以前完全一致：
 * 产品名 KikuSub、Chromium userData 走 Electron 默认、用户可写数据根仍是
 * `~/Library/Application Support/KikuSub`。
 * `tools/pack/build_trial.sh` 装配试用版时会写这份身份文件，这里把产品名、
 * Electron userData / sessionData 与用户数据根一起换到独立命名，让试用版能与
 * 现役 KikuSub.app 同时运行，且绝不读写它的 settings.json / presets.json /
 * `.ai-key`。单实例锁跟着 userData 走，所以这一项必须最先设定。
 */
const APP_ISOLATION = isolation.readIsolation({
  isPackaged: app.isPackaged,
  resourcesPath: process.resourcesPath,
});

if (!IS_DEV && APP_ISOLATION.dataDirName) {
  try {
    if (APP_ISOLATION.appName) app.setName(APP_ISOLATION.appName);
    const isolatedRoot = isolation.resolveRoot({
      appData: app.getPath('appData'),
      dataDirName: APP_ISOLATION.dataDirName,
      env: process.env,
      allowOverride: true,
    });
    // Chromium 在 ready 之前就会去写 SingletonLock，目录必须先存在。
    fs.mkdirSync(isolatedRoot, { recursive: true });
    app.setPath('userData', isolatedRoot);
    // 缓存 / Cookies / Local Storage 跟着 sessionData；显式写一份，避免旧 Electron
    // 在 setPath('userData') 前就把 sessionData 定死到默认目录。
    app.setPath('sessionData', isolatedRoot);
  } catch (err) {
    // 隔离包绝不能「退回共享目录」：那会直接读写现役版的 userData。建立不起来就拒绝启动。
    console.error('[isolation] 试用版无法建立独立数据根，拒绝以共享目录启动：', err);
    app.exit(1);
  }
} else if (
  !IS_DEV &&
  process.resourcesPath &&
  fs.existsSync(path.join(process.resourcesPath, isolation.FILE_NAME))
) {
  // 身份文件存在却读不出安全的数据根：同样拒绝启动，避免「以为是试用版、实际读写旧版」。
  console.error('[isolation] 包内 app-isolation.json 无效，拒绝回落到现役数据目录');
  app.exit(1);
}

// 截图路径优先取环境变量：打包后的 .app 直接带 `--screenshot=` 会被 Chromium
// 的命令行解析器拒掉（bad option），环境变量没有这个问题。
const SHOT_ARG = process.argv.find((a) => a.startsWith('--screenshot'));
const SHOT_PATH =
  process.env.KIKUSUB_SHOT || (SHOT_ARG ? SHOT_ARG.split('=')[1] || '/tmp/kikusub-app.png' : null);
// 截图前等多久：要盖住「sidecar 启动 + 首帧数据」的时间，默认 5.5s
const SHOT_DELAY_MS = Number(process.env.KIKUSUB_SHOT_DELAY || 5500);
// 开发截图用：KIKUSUB_WIN_SIZE=1440x900 覆盖默认窗口尺寸，方便按设计稿视口核对。
const WIN_SIZE = /^(\d{3,4})x(\d{3,4})$/.exec(process.env.KIKUSUB_WIN_SIZE || '');
/**
 * 截图取证的窗口尺寸可以**低于生产最小窗宽**（2026-11-26 Batch 2）。
 *
 * 生产窗口最小 1080×680（DESIGN.md / lifecycle §3.7）；紧凑模式媒体查询是
 * `max-width: 900px`，若截图也受 1080 下限约束，`verify_phase2_shell.mjs`
 * 的 880px 用例永远只会量到 1080，断言「侧栏 52px」必红。生产下限不改，
 * 只在 `--screenshot`（透明窗口、show:false、用户看不见）路径里放宽到
 * 请求尺寸；人类窗口与打包版仍然 1080×680 起。
 */
const SHOT_SIZE = IS_DEV && SHOT_PATH && WIN_SIZE
  ? { width: Number(WIN_SIZE[1]), height: Number(WIN_SIZE[2]) }
  : null;

// 无窗口铁律（AGENTS.md §0.5）：开发模式默认不弹窗，截图模式永不弹窗。
// 判定本身是纯函数（desktop/main/windowmode.cjs），这里只负责按结果执行。
const WINDOW_MODE = windowmode.resolveWindowMode({
  isPackaged: app.isPackaged,
  shotPath: SHOT_PATH,
  env: process.env,
});

// 开发模式下固定 userData：Electron 的单实例锁跟着 userData 走，如果每次
// 启动都带不同的 --user-data-dir，就会真的跑出第二个 Electron，Dock 里
// 出现两个图标。截图模式（SHOT_PATH）仍允许独立 profile 并行取证。
// 确实需要并行调试时显式设 KIKUSUB_ALLOW_MULTIPLE=1。
if (IS_DEV && !SHOT_PATH && process.env.KIKUSUB_ALLOW_MULTIPLE !== '1') {
  try {
    const devUserData = path.join(REPO_ROOT, '.dev-userdata');
    fs.mkdirSync(devUserData, { recursive: true });
    app.setPath('userData', devUserData);
  } catch {
    /* 路径不可写时退回默认 userData，不影响启动 */
  }
}
if (IS_DEV) {
  try {
    app.setName('KikuSub');
  } catch {
    /* 某些环境不允许改 name，忽略 */
  }
}

/** @type {BrowserWindow | null} */
let win = null;
/** @type {{port:number, token:string, pid:number} | null} */
let sidecar = null;
let sidecarRestarts = 0;
let quitting = false;
/** 改模型目录等主动重启：旧进程退出后要立刻拉起新进程。 */
let restartPending = false;
/** 首次启动向导完成后才拉起 sidecar（模型目录要作为环境变量传进去）。 */
let firstRunPending = false;
/** 本次是否已走到建窗（安全模式直接退出时为 false，不能把失败计数清零）。 */
let startedNormally = false;
/** 双击文件启动时，open-file 可能早于窗口/内核就绪；先存着，页面加载后再送。 */
let pendingFile = null;
/** 退出清理：用户确认前不能真正退出。 */
let allowQuit = false;
let quitFlow = null;
let quitConfirming = false;

// ---------------------------------------------------------------------------
// sidecar
// ---------------------------------------------------------------------------

/** 用户可写目录：~/Library/Application Support/KikuSub（KIKUSUB_DATA_DIR 可覆盖）。 */
function dataDir() {
  if (process.env.KIKUSUB_DATA_DIR) return process.env.KIKUSUB_DATA_DIR;
  // 试用版 / 双开包用独立数据根（见 APP_ISOLATION），正式包仍是 KikuSub。
  return isolation.resolveRoot({
    appData: app.getPath('appData'),
    dataDirName: isolation.dataDirName(APP_ISOLATION),
    env: process.env,
    allowOverride: Boolean(APP_ISOLATION.dataDirName),
  });
}

/** 开发模式沿用仓库目录；打包后是 Application Support。 */
function baseDir() {
  return IS_DEV ? REPO_ROOT : dataDir();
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
const AI_KEY_FIELDS = { global: 'aiKey', arbitrate: 'aiArbitrateKey' };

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

// ---- 启动失败计数与安全模式 ----------------------------------------------
//
// 桌面端没有 autoUpdater：发出去的版本如果一开就崩，用户既收不到"修复版已发布"，
// 也没法判断该重装——只能删 App。这里兜一层：连续打不开就跳过界面与内核，
// 只给原生对话框（下载页 / 日志目录 / 仍然尝试一次）。判定逻辑是纯函数，
// 见 desktop/main/launchguard.cjs 与 desktop/test/launchguard.test.cjs。

/** 本次启动先记一笔，返回**之前**连续失败了几次。任何异常都不该挡启动。 */
function noteLaunchAttempt() {
  try {
    const prefs = loadPreferences();
    const failures = launchguard.readFailureCount(prefs);
    savePreferences(launchguard.attemptPatch(prefs));
    if (failures) mainLog(`[launch] previous consecutive failures=${failures}`);
    return failures;
  } catch (err) {
    mainLog(`[launch] 计数失败（忽略）：${err && err.message ? err.message : err}`);
    return 0;
  }
}

function clearLaunchFailures() {
  try {
    if (!launchguard.readFailureCount(loadPreferences())) return;
    savePreferences(launchguard.stablePatch());
    mainLog('[launch] 启动稳定，失败计数已清零');
  } catch (err) {
    mainLog(`[launch] 清零失败（忽略）：${err && err.message ? err.message : err}`);
  }
}

/** 安全模式：不建窗口、不启 sidecar。返回 true 表示用户选择"仍然正常启动一次"。 */
function resolveSafeMode(failures) {
  mainLog(`[safe-mode] 连续 ${failures} 次启动失败，进入安全模式`);
  // 自检开关：无头验证时不让原生对话框把进程挂住（等价于用户点了「退出」）
  if (process.env.KIKUSUB_SAFE_MODE_AUTO === 'quit') {
    mainLog('[safe-mode] auto:quit');
    return false;
  }
  let choice = 3;
  try {
    choice = dialog.showMessageBoxSync({
      type: 'warning',
      title: 'KikuSub 启动异常',
      message: `KikuSub 最近连续 ${failures} 次没能正常打开。`,
      detail:
        '为免再次崩溃，本次已跳过界面与转写内核。\n' +
        '建议先安装修复版；如果只是偶发问题，也可以尝试正常启动一次。\n\n' +
        `下载页：${launchguard.DOWNLOAD_URL}\n日志目录：${logsDir()}`,
      buttons: ['尝试正常启动', '打开下载页', '打开日志目录', '退出'],
      defaultId: 0,
      cancelId: 3,
      noLink: true,
    });
  } catch (err) {
    mainLog(`[safe-mode] 对话框失败：${err && err.message ? err.message : err}`);
    return false;
  }
  if (choice === 0) {
    clearLaunchFailures();
    return true;
  }
  if (choice === 1) {
    try {
      shell.openExternal(launchguard.DOWNLOAD_URL);
    } catch (err) {
      mainLog(`[safe-mode] 打开下载页失败：${err && err.message ? err.message : err}`);
    }
    return false;
  }
  if (choice === 2) {
    try {
      shell.openPath(logsDir());
    } catch (err) {
      mainLog(`[safe-mode] 打开日志目录失败：${err && err.message ? err.message : err}`);
    }
    return false;
  }
  return false;
}

/**
 * 主进程日志。
 *
 * sidecar 自己的日志在 `kikusub.log`；但「窗口起没起来、ffmpeg 找没找到、sidecar
 * 为什么退出」这些只在主进程里，用户看不到终端。单独写一份 `main.log`，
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

/**
 * 原生外观跟随外观偏好。
 *
 * 侧栏用 `vibrancy: 'sidebar'`，它的颜色由 macOS 的明暗外观决定，不受
 * `<html data-theme>` 影响。如果只切 CSS，深色下侧栏会透出浅色毛玻璃，
 * 看起来像没切过去。设置 nativeTheme 后原生材质一起变。
 *
 * 2026-11-25 起传进来的是**偏好**：`auto` 要落成 `themeSource = 'system'`，
 * 让原生材质真正跟随系统，而不是被渲染层的解析值钉死。
 */
function applyAppearance(appearance) {
  const id = appearance === 'light' || appearance === 'dark' ? appearance : 'auto';
  nativeTheme.themeSource = id === 'auto' ? 'system' : id;
}

/**
 * 旧版把外观存成 `preferences.theme`（'light' / 'dark' / 'mincho'）。
 * 读一次做迁移：深色保住深色，其余回落到 auto；写回新字段后旧字段就不再被读。
 */
function loadAppearance() {
  const prefs = loadPreferences();
  if (prefs.appearance === 'auto' || prefs.appearance === 'light' || prefs.appearance === 'dark') {
    return prefs.appearance;
  }
  return prefs.theme === 'dark' ? 'dark' : 'auto';
}

function ensureDataDirs() {
  const base = dataDir();
  for (const sub of ['outputs', 'outputs/logs', 'outputs/web_proxies']) {
    fs.mkdirSync(path.join(base, sub), { recursive: true });
  }
  // 首次运行把仓库里的预设抄一份过去（之后就以 App Support 为准）
  const target = path.join(base, 'presets.json');
  if (!fs.existsSync(target)) {
    const source = IS_DEV
      ? path.join(REPO_ROOT, 'presets.json')
      : path.join(process.resourcesPath, 'python', 'presets.json');
    try {
      if (fs.existsSync(source)) fs.copyFileSync(source, target);
    } catch {
      /* 没有预设也能跑 */
    }
  }
  return base;
}

/** 默认模型目录：打包后必须落在可写的 Application Support，不能进只读的 .app。 */
function defaultModelsDir() {
  return path.join(dataDir(), 'models');
}

/**
 * 模型目录。优先级：
 *   1. KIKUSUB_MODELS_DIR 环境变量（高级用户/调试）
 *   2. 首次启动时用户选的目录（preferences.json）
 *   3. ~/Library/Application Support/KikuSub/models
 *   4. 开发期的仓库 models/（本机已下载的权重直接复用）
 *
 * 打包后 `.app` 内部是只读的，模型绝不能放进去——规划 §7 的结论。
 */
function modelsDir() {
  const fromEnv = (process.env.KIKUSUB_MODELS_DIR || '').trim();
  if (fromEnv) return expandPath(fromEnv);

  const saved = loadPreferences().modelsDir;
  if (saved) return expandPath(saved);

  const inAppSupport = defaultModelsDir();
  if (fs.existsSync(inAppSupport)) return inAppSupport;
  const inRepo = path.join(REPO_ROOT, 'models');
  if (IS_DEV && fs.existsSync(inRepo)) return inRepo;
  return IS_DEV ? inRepo : inAppSupport;
}

/** 目录里至少有任一引擎的**必需文件**，才算“老用户已经装过”，不再弹首次向导。 */
function modelsPresent(dir) {
  const whisper = path.join(dir, 'anime-whisper', 'model.safetensors');
  try {
    if (fs.existsSync(whisper)) return true;
  } catch {
    /* 权限问题按未安装处理 */
  }
  const qwenDir = path.join(dir, 'qwen3-asr-ja-anime');
  try {
    if (!fs.existsSync(path.join(qwenDir, 'config.json'))) return false;
    return fs.readdirSync(qwenDir).some((name) => name.endsWith('.safetensors'));
  } catch {
    return false;
  }
}

function shouldFirstRun() {
  if (process.env.KIKUSUB_FORCE_FIRST_RUN === '1') return true;
  if ((process.env.KIKUSUB_MODELS_DIR || '').trim()) return false;
  const prefs = loadPreferences();
  if (prefs.setupCompleted || prefs.modelsDir) return false;
  // 从旧版本升级：模型已经在默认目录里，不需要再问一遍
  return !modelsPresent(modelsDir());
}

/** 校验并创建模型目录；失败抛中文错误，首次向导/设置页直接展示。 */
function ensureWritableDir(raw) {
  const target = expandPath(raw);
  if (!target) throw new Error('请先选择模型目录');
  const resources = path.resolve(process.resourcesPath || '');
  const resolved = path.resolve(target);
  if (resources && (resolved === resources || resolved.startsWith(resources + path.sep))) {
    throw new Error('不能把模型目录放在应用包内部（只读），请选择其他位置');
  }
  try {
    fs.mkdirSync(resolved, { recursive: true });
    fs.accessSync(resolved, fs.constants.W_OK);
  } catch (err) {
    throw new Error(`目录不可写：${resolved}（${err && err.message ? err.message : err}）`);
  }
  return resolved;
}

/**
 * 补齐 PATH。
 *
 * **这是打包后最容易踩的坑**：从访达启动的 app 只拿到
 * `/usr/bin:/bin:/usr/sbin:/sbin`，而 Homebrew 装的 ffmpeg 在 /opt/homebrew/bin。
 * 结果就是「导入任何视频都失败」，报的还是 Internal Server Error。
 *
 * KIKUSUB_FFMPEG_DIR 可以显式指定（用户把 ffmpeg 装在别处时）。
 */
const PATH_CANDIDATES = [
  '/opt/homebrew/bin',
  '/opt/homebrew/sbin',
  '/usr/local/bin',
  '/usr/local/sbin',
];

/**
 * 随包自带的静态 ffmpeg/ffprobe（Step 7 起）。
 *
 * 打包后在 `KikuSub.app/Contents/Resources/bin/`——没有装过 Homebrew 的普通用户
 * 靠这一份就能导入视频。开发模式不读它：本机 Homebrew 的 ffmpeg 版本更新，
 * 而且 `build/pack/vendor/` 里那份可能压根没下载。
 */
function bundledBinDir() {
  return IS_DEV ? '' : path.join(process.resourcesPath, 'bin');
}

function augmentedPath() {
  const parts = (process.env.PATH || '').split(':').filter(Boolean);
  // 前置顺序 = 优先级：显式指定目录 → 包内自带 → 系统 PATH → Homebrew 常见位置。
  // sidecar 自己也会按同样顺序解析（core/paths.py），这里是给它一份一致的 PATH，
  // 也给 `findTool()` 用来在启动日志里说清楚最终用的是哪一份。
  const prepend = [];
  if (process.env.KIKUSUB_FFMPEG_DIR) prepend.push(process.env.KIKUSUB_FFMPEG_DIR);
  const bundled = bundledBinDir();
  if (bundled) prepend.push(bundled);
  const ordered = [...prepend.reverse(), ...parts];
  for (const dir of PATH_CANDIDATES) {
    if (!ordered.includes(dir)) ordered.push(dir);
  }
  return ordered.join(':');
}

/** 在 PATH 里找可执行文件，找不到返回 null（用于启动时把话说清楚）。 */
function findTool(name) {
  for (const dir of augmentedPath().split(':')) {
    const candidate = path.join(dir, name);
    try {
      if (fs.existsSync(candidate)) return candidate;
    } catch {
      /* 忽略无权限的目录 */
    }
  }
  return null;
}

function pythonPath() {
  if (!IS_DEV) {
    // 打包后：KikuSub.app/Contents/Resources/python/sidecar
    return path.join(process.resourcesPath, 'python', 'sidecar');
  }
  const venv = path.join(REPO_ROOT, '..', '.venv', 'bin', 'python');
  return fs.existsSync(venv) ? venv : 'python3';
}

function startSidecar() {
  if (quitting || firstRunPending) return;

  const exe = pythonPath();
  const args = IS_DEV ? ['-m', 'server', '--port', '0'] : ['--port', '0'];

  // 开发模式沿用仓库目录（与 sidecar、CLI 共用同一份 outputs/presets，
  // 三个入口看到的是同一套数据）；打包后才切到 Application Support。
  const base = IS_DEV ? REPO_ROOT : ensureDataDirs();

  // cwd 绝不能指进 .app 里面。打包脚本是 `rm -rf KikuSub.app` 后重新装配，
  // 而 sidecar 是 detached 的（父进程退出它不会跟着死）：装配那一刻它的 cwd
  // 就变成一个已删除的 inode，之后每次 os.getcwd() 都是 ENOENT。
  // torch 在 import 期就会调（torch/_dynamo/config.py: default_debug_dir_root），
  // 于是任意一次 Whisper/Qwen 转写都会在 0.5 秒内失败，界面只剩一句
  // "[Errno 2] No such file or directory"。数据目录不会被重装替换，用它才安全。
  const cwd = IS_DEV ? REPO_ROOT : base;
  let models = modelsDir();
  try {
    models = ensureWritableDir(models);
  } catch (err) {
    console.error('[sidecar] 模型目录不可用', err);
    mainLog(`[sidecar] models dir unusable ${models} | ${err && err.message ? err.message : err}`);
    dialog.showErrorBox(
      '模型目录不可用',
      `${models}\n\n请到「设置 → 引擎与模型」里改一个可写目录。\n${err && err.message ? err.message : err}`,
    );
  }
  const modelReady = modelsPresent(models);

  const env = { ...process.env, PYTHONUNBUFFERED: '1', PATH: augmentedPath() };
  const bundledDir = bundledBinDir();
  if (bundledDir && fs.existsSync(bundledDir)) {
    // 显式告诉 sidecar 包内 bin 在哪，不让 Python 去猜目录层数：PyInstaller onedir 下
    // `core/paths.py` 的 `__file__` 是 `Resources/python/sidecar/core/paths.py`，
    // 比源码布局深一层（第一版就猜错过，日志里写着 `Resources/python/bin`）。
    env.KIKUSUB_BUNDLE_BIN = bundledDir;
  }
  const ffmpeg = findTool('ffmpeg');
  const ffprobe = findTool('ffprobe');
  if (!ffmpeg || !ffprobe) {
    console.warn('[sidecar] ⚠️ 找不到 ffmpeg/ffprobe，导入会失败。');
    console.warn('          装一个：brew install ffmpeg；或用 KIKUSUB_FFMPEG_DIR 指定目录。');
  } else {
    console.log('[sidecar] ffmpeg', ffmpeg);
  }
  // 模型目录在两种模式下都显式传：开发期默认还是仓库 models/，但设置页改成
  // 自定义目录后必须让 sidecar 立刻看到同一个路径。
  env.KIKUSUB_MODELS_DIR = models;
  if (!IS_DEV) {
    Object.assign(env, {
      KIKUSUB_OUTPUT_DIR: path.join(base, 'outputs'),
      KIKUSUB_PRESETS_PATH: path.join(base, 'presets.json'),
    });
  }

  console.log('[sidecar] 启动', exe, args.join(' '));
  console.log('[sidecar] 数据目录', base);
  console.log('[sidecar] 模型目录', models, modelReady ? '(已就绪)' : '(⚠️ 未找到模型，首次转写会下载)');
  mainLog(
    `[sidecar] start exe=${exe} args=${args.join(' ')} cwd=${cwd} data=${base} models=${models} ` +
      `modelReady=${modelReady} ffmpeg=${ffmpeg || '(none)'} bundledBin=${bundledDir || '(dev)'}`,
  );
  const child = spawn(exe, args, {
    cwd,
    env,
    stdio: ['ignore', 'pipe', 'pipe'],
    // 关键：让 sidecar 成为新进程组的组长。退出时用负 pid 一次带走它和它启动的
    // ffmpeg；否则只杀 Python 会把正在编码的 ffmpeg 留给 launchd 继续跑。
    // Windows 不支持负 pid，保持默认行为（stopSidecar 里用 taskkill /T）。
    detached: process.platform !== 'win32',
  });

  let handshakeBuf = '';
  let resolved = false;

  child.stdout.setEncoding('utf8');
  child.stdout.on('data', (chunk) => {
    if (resolved) {
      process.stdout.write(`[sidecar] ${chunk}`);
      return;
    }
    handshakeBuf += chunk;
    const nl = handshakeBuf.indexOf('\n');
    if (nl === -1) return;
    const line = handshakeBuf.slice(0, nl).trim();
    handshakeBuf = handshakeBuf.slice(nl + 1);
    try {
      const payload = JSON.parse(line);
      if (payload.event === 'ready') {
        resolved = true;
        sidecar = payload;
        sidecarRestarts = 0;
        console.log(`[sidecar] ready port=${payload.port} pid=${payload.pid}`);
        mainLog(`[sidecar] ready port=${payload.port} pid=${payload.pid}`);
        sendToRenderer('sidecar:ready', payload);
        resolvePending?.();
      }
    } catch {
      // 首行不是握手（比如某条日志），忽略并等下一行
      process.stdout.write(`[sidecar] ${line}\n`);
    }
  });

  child.stderr.setEncoding('utf8');
  child.stderr.on('data', (chunk) => process.stderr.write(`[sidecar:err] ${chunk}`));

  child.on('exit', (code, signal) => {
    console.warn(`[sidecar] 退出 code=${code} signal=${signal}`);
    mainLog(`[sidecar] exit code=${code} signal=${signal}`);
    sidecar = null;
    if (childRef === child) childRef = null;
    sendToRenderer('sidecar:down', { code, signal });
    if (quitting) return;
    if (restartPending) {
      // 主动重启（例如改了模型目录）：不走崩溃计数，也不弹错误框
      restartPending = false;
      sidecarRestarts = 0;
      setTimeout(startSidecar, 150);
      return;
    }
    if (sidecarRestarts >= 3) {
      dialog.showErrorBox('内核启动失败', '转写内核连续 3 次异常退出，请查看日志后重启应用。');
      return;
    }
    sidecarRestarts += 1;
    setTimeout(startSidecar, 600 * sidecarRestarts);
  });

  child.on('error', (err) => {
    console.error('[sidecar] 无法启动', err);
    mainLog(`[sidecar] spawn error ${err && err.stack ? err.stack : err}`);
    sidecar = null;
    sendToRenderer('sidecar:down', { code: null, signal: null });
    dialog.showErrorBox(
      '找不到 Python 内核',
      `无法执行：${exe}\n\n开发模式下请确认仓库根目录存在 .venv/。\n${err.message}`,
    );
  });

  childRef = child;
}

/** @type {import('node:child_process').ChildProcess | null} */
let childRef = null;
let resolvePending = null;

/** sidecar 以 detached 启动，是进程组组长；负 pid 能一次覆盖它和 ffmpeg 等子进程。 */
function killProcessGroup(child, signal) {
  if (!child || !child.pid || process.platform === 'win32') return false;
  try {
    process.kill(-child.pid, signal);
    return true;
  } catch {
    return false;
  }
}

function processGroupAlive(child) {
  if (!child || !child.pid || process.platform === 'win32') return false;
  try {
    process.kill(-child.pid, 0);
    return true;
  } catch {
    return false;
  }
}

/** 杀整棵 sidecar 进程树；组不存在时才退回只杀直接子进程。 */
function killSidecarTree(child, signal) {
  if (!child || !child.pid) return;
  if (process.platform === 'win32') {
    try {
      spawnSync('taskkill', ['/pid', String(child.pid), '/T', '/F']);
    } catch {
      /* ignore */
    }
    return;
  }
  if (killProcessGroup(child, signal)) {
    mainLog(`[sidecar] group ${signal} -> pid=${child.pid}`);
    return;
  }
  mainLog(`[sidecar] group ${signal} failed，退回单进程 -> pid=${child.pid}`);
  try {
    child.kill(signal);
  } catch {
    /* 已退出 */
  }
}

function stopSidecar() {
  const child = childRef;
  // 注意：`child.killed` 只表示「SIGTERM 发出去了」，不代表进程已退出。
  // 用它判断会让 3 秒后的 SIGKILL 永远不执行，留下占着模型的孤儿进程。
  if (!child) {
    mainLog('[sidecar] stop skipped: no child');
    return;
  }
  mainLog(`[sidecar] stop pid=${child.pid} exit=${child.exitCode} signal=${child.signalCode}`);
  killSidecarTree(child, 'SIGTERM');
  // 3 秒还没退就强杀，绝不留下孤儿进程占着模型/继续编码
  setTimeout(() => {
    if (child.exitCode === null && child.signalCode === null) {
      killSidecarTree(child, 'SIGKILL');
    } else if (processGroupAlive(child)) {
      // sidecar 自己退了，但它启动的 ffmpeg 还在组里
      killSidecarTree(child, 'SIGKILL');
    }
  }, 3000).unref?.();
}

/** 等 sidecar 与它的子进程都退出（最多 timeoutMs），退出清理删代理前必须等它停手。 */
function stopSidecarAndWait(timeoutMs = 5000) {
  return new Promise((resolve) => {
    const child = childRef;
    if (!child) {
      resolve();
      return;
    }
    let done = false;
    let timer = null;
    const finish = () => {
      if (done) return;
      done = true;
      if (timer) clearInterval(timer);
      resolve();
    };
    // 被信号杀掉时 exitCode 保持 null，只有 signalCode 有值。只判 exitCode 会让
    // 这里永远等满 timeoutMs——sidecar 明明 0.3 秒就退了，用户却要盯着「正在启动
    // 转写内核」的遮罩 5 秒才退出（⌘Q 卡顿的根因）。
    const exited = () => child.exitCode !== null || child.signalCode !== null;
    const check = () => {
      if (exited() && !processGroupAlive(child)) finish();
    };
    child.once('exit', check);
    timer = setInterval(check, 120);
    timer.unref?.();
    stopSidecar();
    setTimeout(finish, timeoutMs).unref?.();
  });
}

/**
 * 退出第一阶段：让内核把工作区**同步**刷盘，再允许进程消失。
 *
 * 这是 K-1「退出两阶段 Flush」的主进程一侧。没有它，⌘Q 会在 900ms 防抖窗口
 * 里直接杀掉 sidecar，刚应用完的译文跟着进程蒸发。
 *
 * 三个约束，缺一个就会变成「⌘Q 卡住」：
 *  - 只在**已经握手成功**时发：`--port 0` 下没拿到 port 就没法发请求；
 *  - 硬超时 1500ms：内核侧在 lifespan shutdown 里还有一次 `flush_all()` 兜底，
 *    所以这里超时也不算丢数据，只是这一次请求没赶上；
 *  - 任何异常都 resolve，退出流程绝不能被它卡死。
 */
function flushWorkspaceBeforeQuit(timeoutMs = 1500) {
  return new Promise((resolve) => {
    if (!sidecar || !sidecar.port || !sidecar.token) {
      resolve(false);
      return;
    }
    let settled = false;
    const done = (ok) => {
      if (settled) return;
      settled = true;
      if (timer) clearTimeout(timer);
      resolve(ok);
    };
    const payload = Buffer.from(JSON.stringify({ reason: 'quit', stop: true }));
    let req = null;
    try {
      req = http.request(
        {
          host: '127.0.0.1',
          port: sidecar.port,
          path: '/api/session/flush',
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            'Content-Length': payload.length,
            Authorization: `Bearer ${sidecar.token}`,
          },
        },
        (res) => {
          res.resume();
          done(res.statusCode >= 200 && res.statusCode < 300);
        },
      );
    } catch (err) {
      mainLog(`[flush] request failed ${err && err.message ? err.message : err}`);
      done(false);
      return;
    }
    req.on('error', (err) => {
      mainLog(`[flush] error ${err && err.message ? err.message : err}`);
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
    const timer = setTimeout(() => done(false), timeoutMs);
  });
}

/** 改了模型目录后重启内核；渲染进程会收到 sidecar:down → sidecar:ready 并重新握手。 */
function restartSidecar() {
  if (quitting || firstRunPending) {
    startSidecar();
    return;
  }
  // 被信号杀掉时 exitCode 是 null、signalCode 才有值；只判 exitCode 会把
  // 已经死掉的 childRef 当成活进程，于是只写 restartPending 却不再拉起新内核。
  if (!childRef || childRef.exitCode !== null || childRef.signalCode !== null) {
    startSidecar();
    return;
  }
  restartPending = true;
  sidecarRestarts = 0;
  stopSidecar();
}


/** 开发用种子：仅用于截图/联调，打包后不生效。 */
let devSeed = null;
if (process.env.KIKUSUB_DEV_SEED) {
  try {
    devSeed = JSON.parse(fs.readFileSync(process.env.KIKUSUB_DEV_SEED, 'utf8'));
    console.log('[seed] 已加载', devSeed.mediaPath, devSeed.cues?.length ?? 0, '条字幕');
  } catch (err) {
    console.error('[seed] 读取失败', err);
  }
}

// ---------------------------------------------------------------------------
// 窗口
// ---------------------------------------------------------------------------

function createWindow() {
  win = new BrowserWindow({
    width: IS_DEV && WIN_SIZE ? Number(WIN_SIZE[1]) : 1360,
    height: IS_DEV && WIN_SIZE ? Number(WIN_SIZE[2]) : 838,
    minWidth: SHOT_SIZE ? Math.min(1080, SHOT_SIZE.width) : 1080,
    minHeight: SHOT_SIZE ? Math.min(680, SHOT_SIZE.height) : 680,
    show: false,
    // 半透明 + vibrancy：侧栏的 backdrop-filter 才有东西可透
    backgroundColor: '#00000000',
    vibrancy: 'sidebar',
    visualEffectState: 'followWindow',
    titleBarStyle: 'hiddenInset',
    // 红绿灯位置。**渲染层有两个数值与它绑死**（见 app.css 的 `--tl-safe-x`
    // 与 `--topbar-h`）：三颗 12px 灯 + 2×8 间距 = 52 宽，右缘落在 x=71；
    // 标题栏横跨整窗（48px），所以恒定让到 87（71 + 16 呼吸），不再有
    // 「收起态从侧栏右缘起」的分支。y=18 让灯的中线落在 48/2=24，
    // 与标题栏内控件同一条中线。改这里的 x/y 必须同步改 `--tl-safe-x`
    // 与 `--topbar-h`，回归脚本 tools/shots/verify_phase2_shell.mjs 会拦。
    trafficLightPosition: { x: 19, y: 18 },
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: false,
      spellcheck: false,
      // 窗口被遮挡时 Chromium 会节流渲染，capturePage 就会拿到旧帧。
      // 关掉节流后，后台窗口也能正确重绘（对截图验证很关键）。
      backgroundThrottling: false,
    },
  });

  win.once('ready-to-show', () => {
    // 无窗口铁律（AGENTS.md §0.5）：只有明确允许时才把窗口交给用户看。
    // 截图模式走透明窗口取帧（见 captureAndQuit），其余隐藏模式连 Dock 图标都不留。
    if (SHOT_PATH) captureAndQuit();
    else if (WINDOW_MODE.visible) win.show();
    else mainLog(`[window] 无窗口模式（${WINDOW_MODE.reason}）：不显示界面`);
  });

  // 渲染进程就绪后把已有握手补发一次（避免 sidecar 比页面先好的竞态）
  win.webContents.on('did-finish-load', () => {
    // 开发用：KIKUSUB_ZOOM=2 把页面放大到 200%，仅手动取证时用。这是取证开关，
    // 不是产品功能（应用没有缩放菜单）。**不要拿它做验收用例**：200% 下视口只有
    // 680×419，布局必然塌（AGENTS.md 红线 14 / desktop-lifecycle §3.7.1）。
    if (IS_DEV && process.env.KIKUSUB_ZOOM) {
      const factor = Number(process.env.KIKUSUB_ZOOM);
      if (Number.isFinite(factor) && factor > 0) {
        try {
          win.webContents.setZoomFactor(Math.min(3, Math.max(0.5, factor)));
          console.log('[zoom] factor=', win.webContents.getZoomFactor());
        } catch {
          /* 缩放失败不影响启动 */
        }
      }
    }
    if (sidecar) sendToRenderer('sidecar:ready', sidecar);
    if (pendingFile) {
      sendToRenderer('file:opened', pendingFile);
      pendingFile = null;
    }
  });

  const devUrl = process.env.VITE_DEV_SERVER_URL;
  if (devUrl) {
    win.loadURL(devUrl);
  } else {
    win.loadFile(path.join(DESKTOP_ROOT, 'renderer', 'dist', 'index.html'));
  }

  // 开发期把渲染进程的 console 接到终端，省得为了看一行错误去开 DevTools
  win.webContents.on('console-message', (event) => {
    const level = String(event.level ?? '');
    if (level.includes('error') || level.includes('warning')) {
      mainLog(`[renderer:${level}] ${event.message}`);
    }
    if (!app.isPackaged) console.log(`[renderer:${level}] ${event.message}`);
  });

  // 关窗口也走同一套清理：否则点红绿灯关闭会绕过 ⌘Q 的提示。
  win.on('close', (event) => {
    if (allowQuit || quitting) return;
    if (quitConfirming) {
      event.preventDefault();
      return;
    }
    if (quitFlow) {
      event.preventDefault();
      return;
    }
    const files = sessionCleanupCandidates();
    if (!files.length) return;
    event.preventDefault();
    requestQuitCleanup('close', files);
  });

  win.on('closed', () => {
    win = null;
  });
}

/** 向渲染进程发事件；窗口/页面已销毁时静默丢弃，别让退出路径反过来崩主进程。 */
function sendToRenderer(channel, payload) {
  if (!win || win.isDestroyed() || win.webContents.isDestroyed()) return;
  win.webContents.send(channel, payload);
}

/** 自截图模式：不碰用户桌面，直接把窗口画面存成 PNG 后退出。 */
async function captureAndQuit() {
  try {
    // 不能用 showInactive() 直接见人：那会在桌面上亮 4.5–5.5 秒，正是「改个功能就反复
    // 弹窗」的来源。把窗口设成全透明 + 无阴影（仍然参与合成），capturePage() 拿到的帧
    // 与可见时一致，桌面上却连一帧都不会出现。
    try {
      win.setHasShadow(false);
      win.setOpacity(0);
      win.setIgnoreMouseEvents(true);
    } catch {
      /* 平台不支持时忽略：截图仍可完成 */
    }
    win.showInactive();
    await new Promise((r) => setTimeout(r, SHOT_DELAY_MS));
    // 开发用：KIKUSUB_DEV_EVAL 里的 JS 会在渲染进程里执行并打印结果
    if (process.env.KIKUSUB_DEV_EVAL) {
      try {
        const out = await win.webContents.executeJavaScript(process.env.KIKUSUB_DEV_EVAL);
        console.log('[eval]', typeof out === 'string' ? out : JSON.stringify(out));
      } catch (err) {
        console.log('[eval:error]', err.message);
      }
      // dev-eval 常常就是「切页 + 切主题」，切页会播 220ms 的 viewIn。
      // 立刻 capturePage 会截到动画中间态（整页淡出到 30%），看起来像界面坏了。
      await new Promise((r) => setTimeout(r, 420));
    }
    if (!app.isPackaged || process.env.KIKUSUB_PROBE) {
      const info = await win.webContents.executeJavaScript(
        `JSON.stringify({
          hasBridge: typeof window.kikusub,
          hasSeed: typeof window.kikusub?.getDevSeed,
          active: document.querySelector('.sb-item.active')?.textContent?.trim(),
          title: document.querySelector('.tb-title')?.textContent,
          rows: document.querySelectorAll('.row').length,
          video: (() => {
            const v = document.querySelector('video');
            return v ? { w: v.videoWidth, h: v.videoHeight, err: v.error && v.error.code, src: v.currentSrc.slice(-28) } : null;
          })(),
          gate: document.querySelector('.gate')?.textContent?.trim() ?? null,
        })`,
      );
      console.log('[probe]', info);
    }
    // 截图前把指针挪到窗口左上角：真实鼠标可能正停在某个控件上，
    // 截图里就会带出一块随机 hover 底色，评审时容易被误读成选中态。
    try {
      win.webContents.sendInputEvent({ type: 'mouseMove', x: 2, y: 2 });
      await new Promise((r) => setTimeout(r, 120));
    } catch {
      /* 合成器不接受时忽略，截图照常 */
    }
    const image = await win.webContents.capturePage();
    fs.writeFileSync(SHOT_PATH, image.toPNG());
    console.log('[shot] 已保存', SHOT_PATH);
  } catch (err) {
    console.error('[shot] 失败', err);
  } finally {
    quitting = true;
    // 不能只发信号就 app.exit：退出期间 sidecar 可能还在 spawn ffmpeg。
    // 等整棵进程树真的退出（最多 4 秒，超时后 SIGKILL）再走。
    await stopSidecarAndWait(4000);
    app.exit(0);
  }
}

// ---------------------------------------------------------------------------
// 退出前清理（选区碎 SRT / 视频代理）
// ---------------------------------------------------------------------------

function sessionCleanupCandidates() {
  // 不按进程启动时间过滤：用户要求「每次 ⌘Q 都问」，包括上次崩溃/强退留下的
  // 碎片字幕与代理。sinceMs=0 表示列出当前输出目录里的全部候选。
  return listCleanupCandidates(path.join(baseDir(), 'outputs'), 0);
}

/**
 * 退出流程真正开始：先把「这是在退出」告诉渲染进程，再收起窗口。
 *
 * 没有这一步，`stopSidecar()` 触发的 `sidecar:down` 会让渲染层以为是内核崩溃，
 * 弹出「正在启动转写内核…」遮罩并清空会话，用户要对着它等 sidecar 收尾
 * （⌘Q 假死的表象）。退出时既要停掉这套重连 UI，也要立刻让窗口消失。
 */
function beginQuitTeardown() {
  quitting = true;
  sendToRenderer('app:quitting');
  if (win && !win.isDestroyed() && win.isVisible()) win.hide();
}

function finishQuit() {
  allowQuit = true;
  quitConfirming = false;
  beginQuitTeardown();
  quitFlow = null;
  // 用户在退出面板点完「确认」后走这里：同样先刷盘再杀 sidecar。
  // 不 await 到底也行（`app.quit()` 之后 `before-quit` 里 allowQuit 为真会直接
  // stopSidecar），但显式串起来读代码的人不会误以为这里没管落盘。
  flushWorkspaceBeforeQuit()
    .catch(() => false)
    .then(() => {
      stopSidecar();
      app.quit();
    });
}

/**
 * 拦截退出，把清单交给渲染进程。
 *
 * 用原生 dialog 也能做，但 macOS 的 message box 只有一个 checkbox，无法满足
 * “逐个勾选要保留的文件”。这里用窗口内的模态面板，用户确认后再由主进程删。
 */
function requestQuitCleanup(kind, files) {
  if (quitFlow) return;
  if (!win || win.isDestroyed() || win.webContents.isDestroyed()) {
    // 没有窗口可问：宁可保留文件，也不在无人确认时删除
    mainLog(`[quit] no window, keep ${files.length} temp files`);
    finishQuit();
    return;
  }
  quitFlow = { kind, files };
  mainLog(`[quit] prompt kind=${kind} files=${files.length}`);
  sendToRenderer('quit:prompt', { files });
  // 用户一直不选：取消退出（不删任何文件），而不是替他做决定
  quitFlow.timer = setTimeout(() => {
    if (!quitFlow) return;
    mainLog('[quit] prompt timeout, cancel quit');
    quitFlow = null;
    sendToRenderer('quit:cancelled');
  }, 5 * 60 * 1000);
  quitFlow.timer.unref?.();
}

// ---------------------------------------------------------------------------
// 菜单
// ---------------------------------------------------------------------------

function buildMenu() {
  const send = (channel, payload) => () => sendToRenderer(channel, payload);

  const template = [
    {
      label: 'KikuSub',
      submenu: [
        { role: 'about', label: '关于 KikuSub' },
        { type: 'separator' },
        { label: '设置…', accelerator: 'CmdOrCtrl,', click: send('menu:settings') },
        { label: '键盘快捷键…', click: send('menu:shortcuts') },
        { type: 'separator' },
        { role: 'hide', label: '隐藏 KikuSub' },
        { role: 'hideOthers', label: '隐藏其他' },
        { role: 'unhide', label: '显示全部' },
        { type: 'separator' },
        { role: 'quit', label: '退出 KikuSub' },
      ],
    },
    {
      label: '文件',
      submenu: [
        { label: '打开…', accelerator: 'CmdOrCtrl+O', click: () => pickMedia(true) },
        { type: 'separator' },
        // 底栏改成只读状态后，暂存/恢复必须在这里有命令（HIG：每个工具栏/底栏
        // 能力都要能在菜单栏找到）。只写工作草稿，不覆盖交付文件。
        { label: '暂存工作草稿', accelerator: 'CmdOrCtrl+S', click: send('menu:save-draft') },
        { label: '恢复工作草稿…', click: send('menu:restore-draft') },
        { type: 'separator' },
        { label: '导出…', accelerator: 'CmdOrCtrl+E', click: send('menu:export') },
        { type: 'separator' },
        // 标题栏「⋯」里的动作也要能在菜单栏找到（HIG：每个工具栏项都要有菜单命令）。
        // 危险项自己会弹确认框，这里不重复问。
        {
          label: '字幕与代理',
          submenu: [
            { label: '导入原文字幕…', click: send('menu:import-subtitle') },
            { label: '导入译文字幕…', click: send('menu:import-translation') },
            { type: 'separator' },
            { label: '压制监看代理', click: send('menu:proxy') },
            { label: '切换监看视频…', click: send('menu:import-proxy') },
            { type: 'separator' },
            { label: '删除原文字幕…', click: send('menu:clear-original') },
            { label: '删除译文字幕…', click: send('menu:clear-translation') },
          ],
        },
        { type: 'separator' },
        { role: 'close', label: '关闭窗口' },
      ],
    },
    {
      label: '编辑',
      submenu: [
        // 刻意不用 role:'undo'/'redo'：那是 DOM 级撤销，接不到字幕撤回栈
        { label: '撤回', accelerator: 'CmdOrCtrl+Z', click: send('menu:undo') },
        { label: '重做', accelerator: 'Shift+CmdOrCtrl+Z', click: send('menu:redo') },
        { type: 'separator' },
        { role: 'cut', label: '剪切' },
        { role: 'copy', label: '拷贝' },
        { role: 'paste', label: '粘贴' },
        { role: 'selectAll', label: '全选' },
        { type: 'separator' },
        // 快捷键由渲染层的可自定义表处理（默认 ⌘F），这里只保留菜单动作，
        // 否则用户把「查找」改成别的键后，旧 accelerator 仍然会抢先触发。
        { label: '查找与替换…', click: send('menu:find') },
        // 与快捷键同一入口：渲染层管键，菜单只发动作
        { label: '清理标点…', click: send('menu:punct') },
      ],
    },
    {
      label: '显示',
      submenu: [
        // ⌘1–⌘8 由渲染层处理（导入 / 转写 / 核对台 / 双引擎复核 / 锁轴润色 / 重排润色 / 双语翻译 / 导出）。
        // 菜单不绑 accelerator：用户改键后旧键不能仍然生效。
        // 命名与侧栏、页面标题必须同源（台账 §2.4）：改一处就要改三处。
        { label: '导入', click: send('menu:view', 'import') },
        { label: '转写', click: send('menu:view', 'transcribe') },
        { label: '核对台', click: send('menu:view', 'review') },
        { label: '双引擎复核', click: send('menu:view', 'dual') },
        { label: 'AI 润色 · 仅改文字', click: send('menu:view', 'polish') },
        { label: 'AI 润色 · 重排断句', click: send('menu:view', 'reshape') },
        { label: '双语翻译', click: send('menu:view', 'translate') },
        { label: '导出', click: send('menu:view', 'export') },
        { label: '任务详报', click: send('menu:view', 'report') },
        { label: '撤销历史…', click: send('menu:history') },
        { type: 'separator' },
        { label: '切换检查器', accelerator: 'CmdOrCtrl+Alt+I', click: send('menu:inspector') },
        { label: '切换侧边栏', accelerator: 'Ctrl+CmdOrCtrl+S', click: send('menu:sidebar') },
        // 外观默认跟随系统（HIG）；⇧⌘A 只在日间 ⇄ 夜间之间翻转，
        // 「跟随系统 / 日间 / 夜间」三选一在设置 → 外观（2026-11-26 用户拍板）。
        { label: '切换外观（日间校样 ⇄ 夜间配音）', accelerator: 'CmdOrCtrl+Shift+A', click: send('menu:appearance') },
        { type: 'separator' },
        { role: 'togglefullscreen', label: '进入全屏幕' },
        { role: 'toggleDevTools', label: '开发者工具' },
      ],
    },
    {
      label: '播放',
      submenu: [
        // 播放 / 上下句的按键可通过 ⌘K 面板重绑，菜单不再固定 accelerator。
        { label: '播放 / 暂停', click: send('menu:play') },
        { label: '上一句', click: send('menu:prev-cue') },
        { label: '下一句', click: send('menu:next-cue') },
      ],
    },
    { role: 'windowMenu', label: '窗口' },
    {
      role: 'help',
      label: '帮助',
      submenu: [
        { label: '打开日志目录', click: () => shell.openPath(logsDir()) },
        { label: '打开数据目录', click: () => shell.openPath(baseDir()) },
        { label: '项目主页', click: () => shell.openExternal('https://github.com/') },
      ],
    },
  ];

  Menu.setApplicationMenu(Menu.buildFromTemplate(template));
}

async function pickMedia(notify = false) {
  if (!win) return null;
  const result = await dialog.showOpenDialog(win, {
    title: '选择音视频或字幕',
    properties: ['openFile'],
    filters: [
      { name: '音视频', extensions: ['mkv', 'mp4', 'mov', 'm4v', 'webm', 'avi', 'ts', 'flv', 'wmv', 'mpg', 'mpeg', 'ogv'] },
      { name: '字幕', extensions: ['srt', 'vtt'] },
      { name: '全部文件', extensions: ['*'] },
    ],
  });
  if (result.canceled || !result.filePaths.length) return null;
  const file = result.filePaths[0];
  // 只有菜单「打开…」需要走事件广播；渲染进程自己调 IPC 时已经有返回值，
  // 再发一次事件会让同一个文件被导入两遍（会话被绑定两次）。
  if (notify) sendToRenderer('file:opened', file);
  return file;
}

/** 打开导出目录里的字幕文件：默认定位到用户设置的导出文件夹，省去逐层翻目录。 */
async function pickProposal(defaultDir) {
  if (!win) return null;
  let defaultPath = typeof defaultDir === 'string' && defaultDir.trim() ? defaultDir.trim() : '';
  try {
    if (defaultPath && !fs.existsSync(defaultPath)) defaultPath = path.dirname(defaultPath);
  } catch {
    defaultPath = '';
  }
  if (!defaultPath) defaultPath = baseDir();
  const result = await dialog.showOpenDialog(win, {
    title: '选择 AI 提案文件',
    message: '选择一份 proposal.json（AI 优化台会先校验再导入）',
    defaultPath,
    properties: ['openFile'],
    filters: [
      { name: 'AI 提案', extensions: ['json'] },
      { name: '全部文件', extensions: ['*'] },
    ],
  });
  if (result.canceled || !result.filePaths.length) return null;
  return result.filePaths[0];
}

async function pickSubtitle(defaultDir, title) {
  if (!win) return null;
  let defaultPath = typeof defaultDir === 'string' && defaultDir.trim() ? defaultDir.trim() : '';
  try {
    if (defaultPath && !fs.existsSync(defaultPath)) defaultPath = path.dirname(defaultPath);
  } catch {
    defaultPath = '';
  }
  if (!defaultPath) defaultPath = baseDir();
  const result = await dialog.showOpenDialog(win, {
    title:
      typeof title === 'string' && title.trim()
        ? title.trim()
        : '选择要导入核对台的字幕',
    message: '从导出文件夹里选择 .srt / .vtt / .ass 字幕文件',
    defaultPath,
    properties: ['openFile'],
    filters: [
      { name: '字幕', extensions: ['srt', 'vtt', 'ass', 'ssa'] },
      { name: '全部文件', extensions: ['*'] },
    ],
  });
  if (result.canceled || !result.filePaths.length) return null;
  return result.filePaths[0];
}

/**
 * 选择参考音频：上传克隆音色时用，只认音频扩展名。
 *
 * 渲染层会传来「上次上传的目录」或当前视频所在目录；这比每次落在音乐文件夹
 * 有用得多——用户的参考音频通常就和素材放在一起。支持一次选多段，每段会
 * 各自建立一个克隆音色（OmniVoice 一次只接受一段参考音频）。
 */
async function pickAudio(defaultDir) {
  if (!win) return [];
  let initial = typeof defaultDir === 'string' && defaultDir.trim() ? defaultDir.trim() : '';
  try {
    if (initial && fs.existsSync(initial) && !fs.statSync(initial).isDirectory()) {
      initial = path.dirname(initial);
    }
  } catch {
    initial = '';
  }
  if (!initial) {
    try {
      initial = app.getPath('music');
    } catch {
      initial = app.getPath('home');
    }
  }
  const result = await dialog.showOpenDialog(win, {
    title: '选择参考音频（3–10 秒干净人声效果最好）',
    message: '支持 wav / mp3 / m4a / flac 等常见格式；可一次选多段，每段建立一个音色',
    defaultPath: initial,
    properties: ['openFile', 'multiSelections'],
    filters: [
      { name: '音频', extensions: ['wav', 'mp3', 'm4a', 'aac', 'flac', 'ogg', 'opus', 'aiff', 'aif', 'wma'] },
      { name: '全部文件', extensions: ['*'] },
    ],
  });
  if (result.canceled || !result.filePaths.length) return [];
  return result.filePaths;
}

/**
 * 保存对话框：核对台「导出音频片段」用。
 *
 * 返回用户确认的**完整路径**（含文件名），取消返回 null。默认文件名由渲染层
 * 按「片名 + 句号 + 起止时间码」算好传进来；默认目录是上次用过的目录，其次
 * 音频文件夹——绝不默认落到用户找不到的缓存目录（方案 §4 的明确要求）。
 */
async function pickSavePath(defaultPath, filters, title) {
  if (!win) return null;
  let initial = typeof defaultPath === 'string' && defaultPath.trim() ? defaultPath.trim() : '';
  try {
    if (initial && !fs.existsSync(initial)) initial = path.dirname(initial);
  } catch {
    initial = '';
  }
  if (!initial) {
    try {
      initial = app.getPath('music');
    } catch {
      initial = app.getPath('home');
    }
  }
  const list = Array.isArray(filters) && filters.length
    ? filters.map((item) => ({
        name: String(item?.name || '文件'),
        extensions: Array.isArray(item?.extensions) ? item.extensions.map(String) : ['*'],
      }))
    : [{ name: 'WAV 音频', extensions: ['wav'] }];
  const result = await dialog.showSaveDialog(win, {
    title: typeof title === 'string' && title.trim() ? title.trim() : '保存音频片段',
    defaultPath: initial,
    filters: list,
    properties: ['createDirectory', 'showOverwriteConfirmation'],
  });
  if (result.canceled || !result.filePath) return null;
  return result.filePath;
}

/** 通用目录选择：设置页切换导出文件夹。 */
async function pickDirectory(title, defaultPath) {
  if (!win) return null;
  let initial = typeof defaultPath === 'string' && defaultPath.trim() ? defaultPath.trim() : '';
  try {
    if (initial && !fs.existsSync(initial)) initial = path.dirname(initial);
  } catch {
    initial = '';
  }
  const result = await dialog.showOpenDialog(win, {
    title: title || '选择文件夹',
    defaultPath: initial || app.getPath('home'),
    buttonLabel: '使用此文件夹',
    properties: ['openDirectory', 'createDirectory'],
  });
  if (result.canceled || !result.filePaths.length) return null;
  return result.filePaths[0];
}

async function pickModelsDir() {
  if (!win) return null;
  let defaultPath = modelsDir();
  try {
    if (!fs.existsSync(defaultPath)) defaultPath = path.dirname(defaultPath);
  } catch {
    defaultPath = app.getPath('home');
  }
  const result = await dialog.showOpenDialog(win, {
    title: '选择模型保存目录',
    defaultPath,
    buttonLabel: '使用此目录',
    properties: ['openDirectory', 'createDirectory'],
  });
  if (result.canceled || !result.filePaths.length) return null;
  return result.filePaths[0];
}

// ---------------------------------------------------------------------------
// IPC
// ---------------------------------------------------------------------------

ipcMain.handle('app:info', () => ({
  version: app.getVersion(),
  platform: process.platform,
  arch: process.arch,
  dev: IS_DEV,
  repoRoot: REPO_ROOT,
  dataDir: dataDir(),
  modelsDir: modelsDir(),
  preferencesPath: preferencesPath(),
  // 硬件信息：设置页「本机总览」用。sidecar 侧只有 device/machine
  // （torch 的 mps/cpu 与架构），拿不到芯片型号与物理内存，只能由主进程补。
  chip: (os.cpus()[0]?.model || '').trim(),
  cores: os.cpus().length,
  totalMemBytes: os.totalmem(),
}));

ipcMain.handle('dialog:pick-media', () => pickMedia());
ipcMain.handle('dialog:pick-subtitle', (_e, defaultDir, title) =>
    pickSubtitle(defaultDir, title),
  );
ipcMain.handle('dialog:pick-audio', (_e, defaultDir) => pickAudio(defaultDir));
// 核对台「导出音频片段」的原生保存对话框（返回完整路径，取消为 null）
ipcMain.handle('dialog:save-path', (_e, defaultPath, filters, title) =>
  pickSavePath(defaultPath, filters, title),
);
ipcMain.handle('dialog:pick-proposal', (_e, defaultDir) => pickProposal(defaultDir));

// ---- AI 密钥 ----
ipcMain.handle('ai-key:set', (_e, text, scope) => setAiKey(text, scope));
ipcMain.handle('ai-key:get', (_e, scope) => getAiKey(scope));
ipcMain.handle('ai-key:clear', (_e, scope) => clearAiKey(scope));
// ---- 外部 CLI（kikusub）----
function cliTarget() {
  return cli.targetPath({
    isPackaged: app.isPackaged,
    execPath: process.execPath,
    resourcesPath: process.resourcesPath,
    repoRoot: REPO_ROOT,
  });
}

ipcMain.handle('cli:status', () => {
  try {
    return {
      ok: true,
      ...cli.status({ home: app.getPath('home'), target: cliTarget(), pathEnv: process.env.PATH }),
      hint: cli.pathHint({ home: app.getPath('home') }),
    };
  } catch (err) {
    return { ok: false, error: err && err.message ? err.message : String(err) };
  }
});

ipcMain.handle('cli:install', () => {
  try {
    const result = cli.install({ home: app.getPath('home'), target: cliTarget() });
    return { ...result, ...cli.status({ home: app.getPath('home'), target: cliTarget() }) };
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

ipcMain.handle('skill:status', () => {
  try {
    return { ok: true, ...skill.status({ sourceDir: skillSourceDir(), targetDir: skillTargetDir() }) };
  } catch (err) {
    return { ok: false, error: err && err.message ? err.message : String(err) };
  }
});

ipcMain.handle('skill:install', (_event, paths) => {
  try {
    return {
      ok: true,
      ...skill.install({
        sourceDir: skillSourceDir(),
        targetDir: skillTargetDir(),
        paths: paths && typeof paths === 'object' ? paths : {},
      }),
    };
  } catch (err) {
    mainLog(`[skill] 安装失败：${err && err.message ? err.message : err}`);
    return { ok: false, error: err && err.message ? err.message : String(err) };
  }
});

ipcMain.handle('ai-key:status', (_e, scope) => {
  const state = getAiKeyState(scope);
  return {
    ok: true,
    // 本机加密与签名身份无关，永远可用
    available: true,
    has: Boolean(state.key),
    backend: state.backend,
    persistent: state.backend === 'local',
    legacy: state.legacy,
    broken: state.broken,
  };
});
ipcMain.handle('dialog:pick-directory', (_e, payload) =>
  pickDirectory(payload && payload.title, payload && payload.defaultPath),
);

ipcMain.handle('sidecar:get', () => sidecar);

/**
 * 用户手动重试内核（「内核未连接」遮罩上的按钮）。
 *
 * 崩溃自动重连只给 3 次（见 sidecar:down），用完之后只剩一句「请重启应用」。
 * 这里把计数清零再拉一次：不重启整个 App 就能救回一个卡死的内核。
 */
ipcMain.handle('sidecar:restart', () => {
  if (quitting) return false;
  sidecarRestarts = 0;
  restartPending = false;
  restartSidecar();
  return true;
});

// ---- 首次启动 / 模型目录 ----
ipcMain.handle('setup:get', () => ({
  firstRun: firstRunPending,
  modelsDir: modelsDir(),
  defaultModelsDir: defaultModelsDir(),
  dataDir: dataDir(),
  preferencesPath: preferencesPath(),
  ffmpeg: findTool('ffmpeg') || '',
  appVersion: app.getVersion(),
}));

ipcMain.handle('setup:pick-models-dir', () => pickModelsDir());

ipcMain.handle('setup:complete', (_event, chosen) => {
  const target = ensureWritableDir(chosen || defaultModelsDir());
  savePreferences({
    version: 1,
    setupCompleted: true,
    modelsDir: target,
    setupCompletedAt: new Date().toISOString(),
  });
  firstRunPending = false;
  mainLog(`[setup] first run complete models=${target}`);
  if (!childRef) startSidecar();
  return { ok: true, modelsDir: target };
});

ipcMain.handle('setup:set-models-dir', (_event, chosen) => {
  if ((process.env.KIKUSUB_MODELS_DIR || '').trim()) {
    throw new Error(
      '当前模型目录由 KIKUSUB_MODELS_DIR 环境变量指定；请先取消该环境变量再在应用内更改。',
    );
  }
  const target = ensureWritableDir(chosen);
  const previous = modelsDir();
  savePreferences({ version: 1, setupCompleted: true, modelsDir: target });
  mainLog(`[setup] models dir ${previous} -> ${target}`);
  if (path.resolve(previous) !== path.resolve(target)) restartSidecar();
  return { ok: true, modelsDir: target };
});

// ---- 退出清理 ----
ipcMain.handle('quit:get', () => (quitFlow ? { files: quitFlow.files } : null));

ipcMain.handle('quit:confirm', async (_event, keepPaths) => {
  const flow = quitFlow;
  if (!flow) return { ok: false, removed: 0, failed: 0 };
  clearTimeout(flow.timer);
  quitFlow = null;
  quitConfirming = true;
  // 先让 sidecar 停手（可能正在写代理/字幕），再删文件。
  // 窗口在这里就收起：删除 + 等进程树退出期间不该再让用户看见任何界面状态。
  beginQuitTeardown();
  let result = { removed: 0, failed: 0, freed: 0, errors: [] };
  try {
    await stopSidecarAndWait(5000);
    result = deleteCleanupCandidates(flow.files, Array.isArray(keepPaths) ? keepPaths : []);
    mainLog(
      `[quit] kind=${flow.kind} removed=${result.removed} failed=${result.failed} ` +
        `freed=${result.freed} keep=${(keepPaths || []).length}`,
    );
    if (result.errors.length) mainLog(`[quit] delete errors ${result.errors.join(' | ')}`);
  } catch (err) {
    mainLog(`[quit] cleanup failed ${err && err.stack ? err.stack : err}`);
  } finally {
    // 无论删除是否成功都要退出；文件留在盘上比卡死在“清理中”好
    finishQuit();
  }
  return { ok: true, removed: result.removed, failed: result.failed };
});

ipcMain.handle('quit:cancel', () => {
  if (!quitFlow) return;
  clearTimeout(quitFlow.timer);
  quitFlow = null;
  mainLog('[quit] cancelled by user');
  sendToRenderer('quit:cancelled');
});

ipcMain.handle('dev:seed', () => {
  console.log('[seed] 渲染进程来取种子:', devSeed ? 'ok' : 'null');
  return devSeed;
});

ipcMain.handle('clipboard:write', (_e, text) => {
  try {
    clipboard.writeText(String(text ?? ''));
    return true;
  } catch {
    return false;
  }
});

ipcMain.handle('logs:clear-main', () => clearMainLogs());

ipcMain.handle('shell:reveal', (_e, target) => {
  if (typeof target === 'string' && target) shell.showItemInFolder(target);
});

ipcMain.handle('shell:open', async (_e, target) => {
  if (typeof target !== 'string' || !target) return null;
  // 本地模型回放页是 html：默认应用可能是编辑器或干脆没关联，用户看到的
  // 就是「点了没反应」。显式走浏览器，并把失败原因回给渲染层去 toast。
  if (/\.html?$/i.test(target)) {
    if (!fs.existsSync(target)) return '回放页不存在（可能已被清理）';
    try {
      await shell.openExternal(pathToFileURL(target).toString());
      return '';
    } catch (err) {
      return String((err && err.message) || err);
    }
  }
  return shell.openPath(target);
});

ipcMain.on('window:set-title', (_e, title) => {
  if (win && typeof title === 'string') win.setTitle(title || 'KikuSub');
});

ipcMain.on('window:set-dirty', (_e, dirty) => {
  if (win) win.setDocumentEdited(Boolean(dirty));
});

ipcMain.on('window:set-appearance', (_e, appearance) => {
  // 存的是**偏好**（auto / light / dark）：冷启动首帧要按同一个值设 vibrancy。
  // 'mincho' / 'cool' 不再出现在这里 —— 明朝已降为字幕字体，与明暗正交。
  const id = appearance === 'light' || appearance === 'dark' ? appearance : 'auto';
  applyAppearance(id);
  try {
    const prefs = loadPreferences();
    if (prefs.appearance !== id) savePreferences({ appearance: id });
  } catch {
    /* 外观写盘失败不影响本次切换 */
  }
});

// ---------------------------------------------------------------------------
// 生命周期
// ---------------------------------------------------------------------------

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', () => {
    if (win) {
      if (win.isMinimized()) win.restore();
      win.focus();
    }
  });

  app.whenReady().then(() => {
    // 无窗口闸门排在最前面：没有显式许可时，绝不在用户桌面上建窗口，
    // 也不留下「跑着但看不见」的进程让下一个人去猜。`npx electron .` 会走到这里。
    // 必须排在启动失败计数之前，否则反复被拒会被误判成「应用连续崩溃」。
    if (WINDOW_MODE.reason === windowmode.REASON.DEV_GUARD) {
      console.error(windowmode.NO_WINDOW_REFUSAL);
      app.exit(2);
      return;
    }
    // 安全模式闸门必须排在建窗、起 sidecar、读日志之前：崩在这几步正是要兜底的情况。
    // 截图/取证模式（--screenshot）不参与：它 5.5s 就 app.exit()，绕过 before-quit，
    // 连跑几次取证会被误判成"连续打不开"。
    if (!SHOT_PATH) {
      const previousFailures = noteLaunchAttempt();
      if (previousFailures >= launchguard.CRASH_LIMIT && !resolveSafeMode(previousFailures)) {
        app.quit();
        return;
      }
    }
    // 日志保留策略：过期备份 / 超出总量上限的旧轮转在这里清掉
    try {
      const pruned = pruneLogs(logsDir());
      if (pruned.removed) {
        mainLog(`[logs] pruned ${pruned.removed} old file(s), freed=${pruned.freed}`);
      }
    } catch {
      /* 日志清理失败不能挡启动 */
    }
    firstRunPending = shouldFirstRun();
    applyAppearance(loadAppearance());
    mainLog(
      `[main] KikuSub start version=${app.getVersion()} electron=${process.versions.electron} ` +
        `platform=${process.platform}/${process.arch} packaged=${app.isPackaged} ` +
        `data=${baseDir()} logs=${logsDir()} models=${modelsDir()} prefs=${preferencesPath()} ` +
        `firstRun=${firstRunPending} ffmpeg=${findTool('ffmpeg') || '(none)'}`,
    );
    process.on('uncaughtException', (err) => {
      mainLog(`[main] uncaughtException ${err && err.stack ? err.stack : err}`);
    });
    process.on('unhandledRejection', (reason) => {
      mainLog(`[main] unhandledRejection ${reason && reason.stack ? reason.stack : reason}`);
    });
    buildMenu();
    // 开发模式 Dock 默认是 Electron 图标；带上应用图标，避免和真正的
    // Electron 进程混淆。打包后 Info.plist 会直接使用 icon.icns。
    if (IS_DEV && process.platform === 'darwin' && app.dock) {
      const iconPath = path.join(DESKTOP_ROOT, 'build', 'icon.png');
      try {
        if (fs.existsSync(iconPath)) app.dock.setIcon(iconPath);
      } catch {
        /* 图标问题不能挡启动 */
      }
    }
    // 不显示窗口时也别在 Dock 留图标：Dock 图标本身就是用户会看见的「弹出来」。
    if (!WINDOW_MODE.visible && process.platform === 'darwin' && app.dock) {
      try {
        app.dock.hide();
      } catch {
        /* 没有 Dock 的环境忽略 */
      }
    }
    // sidecar 启动失败不能连累窗口：先建窗口，出问题也要能看见界面和日志
    createWindow();
    startedNormally = true;
    if (!firstRunPending) {
      try {
        startSidecar();
      } catch (err) {
        console.error('[sidecar] 启动异常', err);
        dialog.showErrorBox('内核启动失败', String(err && err.message ? err.message : err));
      }
    } else {
      mainLog('[setup] waiting for first-run model directory');
    }

    // 跑够 STABLE_AFTER_MS 才算"起得来"：崩溃基本都发生在这段窗口里（截图模式除外）
    if (!SHOT_PATH) {
      const stableTimer = setTimeout(() => clearLaunchFailures(), launchguard.STABLE_AFTER_MS);
      if (typeof stableTimer.unref === 'function') stableTimer.unref();
    }

    app.on('activate', () => {
      if (BrowserWindow.getAllWindows().length === 0) createWindow();
      if (!firstRunPending && !childRef && !quitting) startSidecar();
    });
  });

  // 双击文件 / 拖到 Dock 图标
  app.on('open-file', (event, filePath) => {
    event.preventDefault();
    if (win) {
      if (win.isMinimized()) win.restore();
      win.focus();
      if (win.webContents.isLoading()) {
        pendingFile = filePath;
      } else {
        sendToRenderer('file:opened', filePath);
      }
    } else {
      // 首次启动 / 窗口尚未创建：等 did-finish-load 再送，别把用户双击的文件丢掉
      pendingFile = filePath;
    }
  });

  app.on('before-quit', (event) => {
    if (allowQuit) {
      quitting = true;
      // 安全模式里退出不能清零：下次启动还得提醒用户装修复版
      if (startedNormally) clearLaunchFailures();
      stopSidecar();
      return;
    }
    // 正在清理 / 已经弹过面板：别重复弹，等这一次走完
    if (quitConfirming || quitFlow) {
      event.preventDefault();
      return;
    }
    const files = sessionCleanupCandidates();
    if (!files.length) {
      // 没有临时文件要问，但 sidecar/ffmpeg 可能还在跑：先等进程树退出再退出。
      // 先收起窗口并通知渲染层，别让 sidecar 的 down 事件弹成“正在启动转写内核”。
      event.preventDefault();
      quitConfirming = true;
      beginQuitTeardown();
      // 先让内核刷盘，再等它退出：顺序反了，刷盘请求发出去时进程已经在收尸。
      flushWorkspaceBeforeQuit()
        .catch(() => false)
        .then(() => stopSidecarAndWait(5000))
        .finally(() => {
          allowQuit = true;
          app.quit();
        });
      return;
    }
    event.preventDefault();
    requestQuitCleanup('quit', files);
  });

  app.on('window-all-closed', () => {
    // macOS 惯例：关窗不退应用，但这里单窗口工具，关窗即退，避免 sidecar 空转
    app.quit();
  });
}
