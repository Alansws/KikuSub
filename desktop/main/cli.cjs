'use strict';

/**
 * 「安装命令行工具」：把 app 内的 `kikusub` 软链到 `~/.local/bin/kikusub`。
 *
 * 为什么放主进程：渲染层没有文件系统权限。这里刻意只用 fs/path/os，不引
 * electron —— 于是可以像 windowmode.cjs / skill.cjs 一样被 `node --test` 覆盖。
 *
 * 选 `~/.local/bin` 而不是 `/usr/local/bin`：macOS 普通用户对后者通常没有写权限，
 * 首次安装会弹系统授权；`~/.local/bin` 不需要 sudo，卸载也只是删一个软链。
 * 代价是 Finder 启动的 GUI 应用 `process.env.PATH` 不含 `~/.local/bin`，
 * 因此通过纯同步扫描常见 shell RC 文件避免误报，并提供一键写入 `~/.zshrc`。
 *
 * 安全边界：
 * - 只覆盖**指向本 app 或其他 KikuSub 托管位置的符号链接**；遇到同名普通文件直接报错，绝不删用户文件；
 * - 目标不存在时拒绝安装（例如只跑了渲染层构建、没打 CLI）；
 * - 卸载只删指向当前目标、悬空或其他 KikuSub 托管位置的软链。
 */

const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const COMMAND = 'kikusub';
const MAX_RC_BYTES = 512 * 1024;
const SHELL_RC_CANDIDATES = [
  '.zshrc',
  '.zprofile',
  '.zshenv',
  '.bashrc',
  '.bash_profile',
  '.profile',
  '.config/fish/config.fish',
];

function homeDir(home) {
  return home || os.homedir();
}

function binDir(home) {
  return path.join(homeDir(home), '.local', 'bin');
}

function linkPath(home) {
  return path.join(binDir(home), COMMAND);
}

/**
 * app 内 CLI 的真实路径。
 *
 * 打包态在 `Contents/Resources/bin/kikusub`——**不能**放 `Contents/MacOS`：
 * macOS 默认 APFS 大小写不敏感，`MacOS/kikusub` 会解析到主可执行文件 `KikuSub`。
 * 开发态用 `build/pack/dist/kikusub`。
 */
function targetPath({ isPackaged, execPath, resourcesPath, repoRoot }) {
  if (isPackaged) {
    const resources = resourcesPath || path.join(path.dirname(execPath), '..', 'Resources');
    return path.join(resources, 'bin', COMMAND);
  }
  return path.join(repoRoot || process.cwd(), 'build', 'pack', 'dist', COMMAND);
}

function realpathOrNull(target) {
  try {
    return fs.realpathSync(target);
  } catch {
    return null;
  }
}

function inPathList(dir, pathEnv) {
  const wanted = realpathOrNull(dir) || path.resolve(dir);
  return String(pathEnv || '')
    .split(path.delimiter)
    .filter(Boolean)
    .some((entry) => (realpathOrNull(entry) || path.resolve(entry)) === wanted);
}

/** 纯同步扫描常见 shell RC 文件，判断 `~/.local/bin`（或指定 dir）是否已配置进 PATH。 */
function detectShellPathConfig({ home, dir } = {}) {
  const root = homeDir(home);
  for (const rel of SHELL_RC_CANDIDATES) {
    const rcPath = path.join(root, rel);
    let stat;
    try {
      stat = fs.statSync(rcPath);
    } catch {
      continue;
    }
    if (!stat.isFile() || stat.size > MAX_RC_BYTES) continue;
    let text;
    try {
      text = fs.readFileSync(rcPath, 'utf8');
    } catch {
      continue;
    }
    for (const line of text.split(/\r?\n/)) {
      const clean = line.replace(/#.*$/, '').trim();
      if (!clean) continue;
      if (
        (clean.includes('.local/bin') || (dir && clean.includes(dir))) &&
        /\b(PATH|path|fish_add_path)\b/.test(clean)
      ) {
        return { configured: true, file: `~/${rel}` };
      }
    }
  }
  return { configured: false, file: '' };
}

/** 识别软链目标是否属于另一个位置的 KikuSub.app 或开发态构建产物。 */
function isKikusubManagedTarget(p) {
  if (!p) return false;
  const norm = String(p).replace(/\\/g, '/');
  return /(?:KikuSub[^/]*\.app\/Contents\/Resources\/bin\/kikusub|\/build\/pack\/dist\/kikusub)$/i.test(norm);
}

function status({ home, target, pathEnv = process.env.PATH }) {
  const link = linkPath(home);
  const dir = binDir(home);
  const envInPath = inPathList(dir, pathEnv);
  const shellCfg = detectShellPathConfig({ home, dir });
  const result = {
    command: COMMAND,
    target: target || '',
    linkPath: link,
    binDir: dir,
    targetExists: Boolean(target && fs.existsSync(target)),
    installed: false,
    upToDate: false,
    inPath: envInPath || shellCfg.configured,
    pathConfigured: shellCfg.configured,
    pathSource: envInPath ? 'env' : shellCfg.file,
    rawTarget: '',
    resolvedTarget: '',
    brokenLink: false,
    pointsToOtherKikusub: false,
    conflict: false,
    error: '',
  };
  let info = null;
  try {
    info = fs.lstatSync(link);
  } catch {
    return result;
  }
  if (!info.isSymbolicLink()) {
    result.conflict = true;
    result.error = `${link} 已存在且不是软链（可能是用户自己放的文件），不会覆盖。`;
    return result;
  }
  let rawTarget = '';
  try {
    rawTarget = fs.readlinkSync(link);
  } catch {
    rawTarget = '';
  }
  const resolved = realpathOrNull(link) || '';
  result.installed = true;
  result.rawTarget = rawTarget;
  result.resolvedTarget = resolved;
  result.upToDate = Boolean(target && resolved && resolved === realpathOrNull(target));
  result.brokenLink = Boolean(result.installed && !resolved);
  result.pointsToOtherKikusub = Boolean(
    result.installed &&
      !result.upToDate &&
      !result.brokenLink &&
      isKikusubManagedTarget(rawTarget || resolved),
  );
  return result;
}

function install({ home, target }) {
  if (!target || !fs.existsSync(target)) {
    throw new Error(`找不到 app 内的 kikusub：${target || '(空)'}；先重新构建 .app`);
  }
  const link = linkPath(home);
  fs.mkdirSync(path.dirname(link), { recursive: true });

  let info = null;
  try {
    info = fs.lstatSync(link);
  } catch {
    info = null;
  }
  if (info && !info.isSymbolicLink()) {
    throw new Error(`${link} 已存在且不是软链；请先手动移走它再安装。`);
  }

  const temp = `${link}.tmp.${process.pid}`;
  try {
    fs.rmSync(temp, { force: true });
    fs.symlinkSync(target, temp);
    fs.renameSync(temp, link);
  } finally {
    try {
      if (fs.existsSync(temp)) fs.rmSync(temp, { force: true });
    } catch {
      /* 清理失败不影响结果 */
    }
  }
  return { ok: true, linkPath: link, target };
}

function uninstall({ home, target }) {
  const link = linkPath(home);
  let info = null;
  try {
    info = fs.lstatSync(link);
  } catch {
    return { ok: true, removed: false };
  }
  if (!info.isSymbolicLink()) {
    throw new Error(`${link} 不是软链，拒绝删除（它不是 kikusub 安装的）。`);
  }
  let rawTarget = '';
  try {
    rawTarget = fs.readlinkSync(link);
  } catch {
    rawTarget = '';
  }
  const resolved = realpathOrNull(link);
  const canRemove =
    !resolved ||
    !target ||
    resolved === realpathOrNull(target) ||
    isKikusubManagedTarget(rawTarget || resolved);
  if (!canRemove) {
    throw new Error(`${link} 指向别的程序（${resolved || rawTarget || '已失效'}），拒绝删除。`);
  }
  fs.rmSync(link, { force: true });
  return { ok: true, removed: true };
}

/** 幂等将 `~/.local/bin` 写入 `~/.zshrc`（默认）。 */
function configurePath({ home, shellFile = '.zshrc' } = {}) {
  const dir = binDir(home);
  const shellCfg = detectShellPathConfig({ home, dir });
  if (shellCfg.configured) {
    return { ok: true, alreadyConfigured: true, file: shellCfg.file };
  }
  const rcPath = path.join(homeDir(home), shellFile);
  fs.mkdirSync(path.dirname(rcPath), { recursive: true });
  let existing = '';
  try {
    existing = fs.readFileSync(rcPath, 'utf8');
  } catch {
    existing = '';
  }
  const prefix = !existing ? '' : existing.endsWith('\n') ? '\n' : '\n\n';
  const block = `${prefix}# Added by KikuSub\nexport PATH="$HOME/.local/bin:$PATH"\n`;
  fs.writeFileSync(rcPath, existing + block, 'utf8');
  return { ok: true, alreadyConfigured: false, file: `~/${shellFile}` };
}

/** 设置页展示的 PATH 引导（macOS 默认不读 ~/.local/bin）。 */
function pathHint({ home } = {}) {
  const dir = binDir(home);
  const line = `export PATH="$HOME/.local/bin:$PATH"`;
  return {
    binDir: dir,
    line,
    command: `echo '${line}' >> ~/.zshrc && source ~/.zshrc`,
    note: 'macOS 默认不把 ~/.local/bin 放进 PATH（默认不在 PATH 里）；写入后重开终端。部分 Agent 不读 .zshrc，必要时在它的环境里显式加。',
  };
}

module.exports = {
  COMMAND,
  SHELL_RC_CANDIDATES,
  binDir,
  linkPath,
  targetPath,
  detectShellPathConfig,
  isKikusubManagedTarget,
  status,
  install,
  uninstall,
  configurePath,
  pathHint,
};
