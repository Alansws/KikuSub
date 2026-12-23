'use strict';

/**
 * 「一键配置 Agent 技能」：把随包的 skill 目录装到用户的技能根目录。
 *
 * 为什么放主进程：渲染进程没有文件系统权限（contextIsolation + 无 node）。
 * 这里刻意只用 fs/crypto，不引 electron —— 于是可以被 `node --test` 直接覆盖。
 *
 * 安装语义：
 *   - 精确五态模型（not_installed / up_to_date / outdated / customized / newer_installed）；
 *   - 本地有修改或已装更高版本时默认保护，需显式 force=true 才覆盖并先备份至 dataDir/skill-backups；
 *   - 复制完写一份 `references/paths.json`（含 source_hash 与 app_version），告诉 agent 目录与版本指纹。
 */

const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');

const SKILL_NAME = 'kikusub-subtitle';
const SKILL_DIR_NAME = 'kikusub-subtitle';
const MAX_BACKUPS = 5;

/**
 * 用户级技能根：`<home>/.agents/skills/kikusub-subtitle`。
 *
 * DSH（DeepSeek Harness）的用户级技能根只有 `<dshHome>/skills`（`~/.dsh/skills`）与
 * `<agentsHome>/skills`（`~/.agents/skills`）；`~/.claude/skills` 是 Claude Code 的根，
 * DSH **不扫**（`@deepseek-ai/dsh-skill-filesystem` 的根目录表）。装错根的表现就是：
 * 目录明明存在、`SKILL.md` 也合法，但 `/` 斜杠菜单里永远看不到它。
 */
function defaultTargetDir({ home }) {
  return path.join(home, '.agents', 'skills', SKILL_DIR_NAME);
}

/** 忽略 macOS/Windows 系统元数据杂项（如 Finder 自动生成的 `.DS_Store` / `._*`），防止误报「需更新」。 */
function isIgnoredOsJunk(name) {
  return name === '.DS_Store' || name.startsWith('._') || name === 'Thumbs.db';
}

/** 递归列出目录下的文件（相对路径，正斜杠）。 */
function listFiles(dir, prefix = '') {
  let out = [];
  let entries;
  try {
    entries = fs.readdirSync(dir, { withFileTypes: true });
  } catch {
    return out;
  }
  for (const entry of entries) {
    if (isIgnoredOsJunk(entry.name)) continue;
    const rel = prefix ? `${prefix}/${entry.name}` : entry.name;
    if (entry.isDirectory()) out = out.concat(listFiles(path.join(dir, entry.name), rel));
    else out.push(rel);
  }
  return out.sort();
}

function readJson(file) {
  try {
    return JSON.parse(fs.readFileSync(file, 'utf8'));
  } catch {
    return null;
  }
}

/** 计算目录内容 SHA-256 清单与总体摘要，排除指定相对路径。 */
function computeDirDigest(dir, { exclude = [] } = {}) {
  const excluded = new Set(exclude);
  const rels = listFiles(dir).filter((rel) => !excluded.has(rel));
  const files = {};
  const manifest = crypto.createHash('sha256');
  for (const rel of rels) {
    let fileHash = '';
    try {
      const buf = fs.readFileSync(path.join(dir, rel));
      fileHash = crypto.createHash('sha256').update(buf).digest('hex');
    } catch {
      fileHash = 'unreadable';
    }
    files[rel] = fileHash;
    manifest.update(`${rel}\0${fileHash}\n`, 'utf8');
  }
  return {
    hash: rels.length ? manifest.digest('hex') : '',
    files,
  };
}

/** 比较三段语义化版本号（忽略 prerelease 后缀）；非法版本号返回 0。 */
function compareSemver(a, b) {
  const parse = (v) => {
    const core = String(v || '').trim().replace(/^v/i, '').split('-')[0];
    const parts = core.split('.');
    if (parts.length !== 3 || parts.some((p) => !/^\d+$/.test(p))) return null;
    return parts.map((p) => Number(p));
  };
  const pa = parse(a);
  const pb = parse(b);
  if (!pa || !pb) return 0;
  for (let i = 0; i < 3; i += 1) {
    if (pa[i] < pb[i]) return -1;
    if (pa[i] > pb[i]) return 1;
  }
  return 0;
}

function formatBackupStamp(date = new Date()) {
  const pad = (n, len = 2) => String(n).padStart(len, '0');
  return [
    date.getFullYear(),
    pad(date.getMonth() + 1),
    pad(date.getDate()),
    '-',
    pad(date.getHours()),
    pad(date.getMinutes()),
    pad(date.getSeconds()),
    '-',
    pad(date.getMilliseconds(), 3),
  ].join('');
}

function createBackup({ targetDir, backupDir }) {
  fs.mkdirSync(backupDir, { recursive: true });
  const baseName = `${SKILL_DIR_NAME}-${formatBackupStamp()}`;
  let dest = path.join(backupDir, baseName);
  let suffix = 1;
  while (fs.existsSync(dest)) {
    dest = path.join(backupDir, `${baseName}-${suffix}`);
    suffix += 1;
  }
  fs.cpSync(targetDir, dest, { recursive: true });

  const entries = fs
    .readdirSync(backupDir, { withFileTypes: true })
    .filter((e) => e.isDirectory() && e.name.startsWith(`${SKILL_DIR_NAME}-`))
    .map((e) => e.name)
    .sort()
    .reverse();
  for (const oldName of entries.slice(MAX_BACKUPS)) {
    fs.rmSync(path.join(backupDir, oldName), { recursive: true, force: true });
  }
  return dest;
}

/**
 * 当前安装状态（五态模型）。
 */
function status({ sourceDir, targetDir, appVersion = '' }) {
  const normalizedAppVersion = String(appVersion || '');
  const sourceDigest = computeDirDigest(sourceDir);
  const installed = fs.existsSync(path.join(targetDir, 'SKILL.md'));
  const targetDigest = installed
    ? computeDirDigest(targetDir, { exclude: ['references/paths.json'] })
    : { hash: '', files: {} };
  const meta = installed ? readJson(path.join(targetDir, 'references', 'paths.json')) : null;

  const allKeys = Array.from(
    new Set([...Object.keys(sourceDigest.files), ...Object.keys(targetDigest.files)]),
  ).sort();
  const changedFiles = allKeys.filter((rel) => sourceDigest.files[rel] !== targetDigest.files[rel]);

  let state = 'outdated';
  if (!installed) {
    state = 'not_installed';
  } else if (changedFiles.length === 0 && targetDigest.hash === sourceDigest.hash) {
    state = 'up_to_date';
  } else if (
    meta &&
    meta.app_version &&
    normalizedAppVersion &&
    compareSemver(normalizedAppVersion, meta.app_version) < 0
  ) {
    state = 'newer_installed';
  } else if (meta && meta.source_hash && targetDigest.hash !== meta.source_hash) {
    state = 'customized';
  }

  const installedSourceHash = (meta && meta.source_hash) || '';
  const installedAppVersion = (meta && meta.app_version) || '';
  const updateAvailable =
    state === 'outdated' ||
    (state === 'customized' && Boolean(installedSourceHash) && sourceDigest.hash !== installedSourceHash);

  return {
    name: SKILL_NAME,
    sourceDir,
    targetDir,
    installed,
    upToDate: state === 'up_to_date',
    state,
    changedFiles,
    sourceHash: sourceDigest.hash,
    targetHash: targetDigest.hash,
    installedSourceHash,
    installedAppVersion,
    appVersion: normalizedAppVersion,
    updateAvailable,
    fileCount: Object.keys(targetDigest.files).length,
    sourceFileCount: Object.keys(sourceDigest.files).length,
    installedAt: meta && typeof meta.installed_at === 'number' ? meta.installed_at : 0,
    paths: meta || null,
  };
}

/** 整份安装/覆盖。`paths` 由渲染层给（它知道 export_dir / output_dir）。 */
function install({ sourceDir, targetDir, paths = {}, appVersion = '', force = false, backupDir = '' }) {
  if (!fs.existsSync(path.join(sourceDir, 'SKILL.md'))) {
    throw new Error(`随包技能目录不完整：${sourceDir}`);
  }

  const current = status({ sourceDir, targetDir, appVersion });
  const isProtected = current.state === 'customized' || current.state === 'newer_installed';
  if (isProtected && force !== true) {
    return {
      ok: false,
      needsConfirm: true,
      reason: current.state,
      ...current,
    };
  }

  let backupPath = '';
  if (force === true && isProtected && backupDir) {
    backupPath = createBackup({ targetDir, backupDir });
  }

  const sourceDigest = computeDirDigest(sourceDir);
  fs.rmSync(targetDir, { recursive: true, force: true });
  fs.mkdirSync(path.dirname(targetDir), { recursive: true });
  fs.cpSync(sourceDir, targetDir, {
    recursive: true,
    filter: (src) => !isIgnoredOsJunk(path.basename(src)),
  });

  const payload = {
    version: 1,
    skill: SKILL_NAME,
    installed_at: Math.floor(Date.now() / 1000),
    output_dir: String(paths.output_dir || ''),
    export_dir: String(paths.export_dir || ''),
    source_hash: sourceDigest.hash,
    app_version: String(appVersion || ''),
  };
  fs.mkdirSync(path.join(targetDir, 'references'), { recursive: true });
  fs.writeFileSync(
    path.join(targetDir, 'references', 'paths.json'),
    `${JSON.stringify(payload, null, 2)}\n`,
    'utf8',
  );

  return {
    ok: true,
    ...(backupPath ? { backupPath } : {}),
    ...status({ sourceDir, targetDir, appVersion }),
  };
}

module.exports = {
  SKILL_NAME,
  defaultTargetDir,
  listFiles,
  computeDirDigest,
  compareSemver,
  status,
  install,
};
