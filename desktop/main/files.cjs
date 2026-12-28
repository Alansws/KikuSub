/**
 * 主进程的文件维护（无 Electron 依赖，方便用 node 直接验证）。
 *
 * 两件事：
 *  1. 退出前列出「转写选区碎 SRT」与视频代理，供渲染进程勾选保留；
 *  2. 日志目录的保留策略（按天 + 总量），防止主进程/侧车日志越堆越多。
 */

'use strict';

const fs = require('node:fs');
const path = require('node:path');

const SUBTITLE_EXTS = new Set(['.srt', '.vtt', '.txt']);
const ORPHAN_PROXY_PART_AGE_MS = 3600 * 1000;
// 与 core/subtitles.py 的 format_time_tag 对应：00m40s-00m52s / 01h02m03s
const RANGE_TAG = /_(?:(?:\d{1,})h)?\d{1,}m\d{1,}s-(?:(?:\d{1,})h)?\d{1,}m\d{1,}s(?=[._-]|$)/;
const OPEN_TAG = /_(?:from|to)_(?:(?:\d{1,})h)?\d{1,}m\d{1,}s(?=[._-]|$)/;
// 这些是「工作稿/已导出」而不是临时碎片：即使是区间转写，也不能在退出时默认清掉。
// .autosave_draft 是核对期暂存，用户重新打开应用后要靠它恢复进度。
const WORKING_SUFFIX = /\.(?:autosave_draft|review_draft|reviewed|clean)$/;
// 译文交付物：`{stem}.zh-Hans.srt` / `{stem}.bilingual.srt`。它们同样是成片，
// 不能因为媒体名里带区间标记就在退出时被当成临时碎片删掉（开发文档 §9 R6）。
const TRANSLATION_SUFFIX = /\.(?:[a-z]{2,3}(?:-[a-z]{2,4})?|bilingual)$/;

/** 文件名本身是否是「区间转写」产物（含 .qwen / .part_cancelled / .fixed 等尾缀）。 */
function isFragmentSubtitle(name) {
  const lower = String(name || '').toLowerCase();
  if (!SUBTITLE_EXTS.has(path.extname(lower))) return false;
  const stem = path.basename(lower, path.extname(lower));
  if (WORKING_SUFFIX.test(stem) || TRANSLATION_SUFFIX.test(stem)) return false;
  return RANGE_TAG.test(name) || OPEN_TAG.test(name);
}

function safeStat(target) {
  try {
    return fs.statSync(target);
  } catch {
    return null;
  }
}

/**
 * 从文件名推断「它属于哪部片」（`mediaStem`）。
 *
 * - 代理：`EP01.123456789_preview.mp4` → `EP01`（与 `core/proxy.py::proxy_paths` 同口径）；
 * - 碎片字幕：`EP01.00m40s-00m52s.srt` → `EP01`（在区间标记处截断）。
 *
 * 猜不出来就返回空串：调用方一律按「安全侧」处理（默认保留）。
 */
function mediaStemOf(name, kind) {
  const base = String(name || '');
  if (kind === 'proxy') {
    const match = base.match(/^(.*)_\d+_preview\.mp4$/i);
    return match ? match[1] : '';
  }
  const tag = RANGE_TAG.exec(base) || OPEN_TAG.exec(base);
  if (!tag || tag.index <= 0) return '';
  return base.slice(0, tag.index).replace(/[._-]+$/, '');
}

/**
 * 这个碎片字幕是否已经被「工程字幕」取代。
 *
 * 只做 `existsSync` + 体积检查（**绝不**在同步的 before-quit 里 `JSON.parse`
 * 几十 MB 的 workspace.json）：空文件不算快照。
 */
function isSupersededFragment(dir, stem) {
  if (!stem) return false;
  const candidates = [];
  try {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
      if (!entry.isFile()) continue;
      if (!entry.name.startsWith(`${stem}.`)) continue;
      if (entry.name.endsWith('.workspace.json') || entry.name === `${stem}.autosave_draft.srt`) {
        candidates.push(entry.name);
      }
    }
  } catch {
    return false;
  }
  for (const name of candidates) {
    const full = path.join(dir, name);
    const stat = safeStat(full);
    if (!stat || stat.size <= 0) continue;
    if (name.endsWith('.autosave_draft.srt')) return true;
    try {
      // 超大快照（>10MB）不走全量同步 JSON.parse，改读前 64KB 检查非空 cues 信号或保守返回 false
      if (stat.size > 10 * 1024 * 1024) {
        const fd = fs.openSync(full, 'r');
        try {
          const buf = Buffer.alloc(65536);
          const n = fs.readSync(fd, buf, 0, buf.length, 0);
          const head = buf.slice(0, n).toString('utf8').replace(/^\uFEFF/, '');
          if (/"cues"\s*:\s*\[[^\]]/.test(head)) return true;
        } finally {
          fs.closeSync(fd);
        }
        continue;
      }
      const raw = fs.readFileSync(full, 'utf8').replace(/^\uFEFF/, '');
      const parsed = JSON.parse(raw);
      if (parsed && Array.isArray(parsed.cues) && parsed.cues.length > 0) return true;
    } catch {
      continue;
    }
  }
  return false;
}

/**
 * 退出前的临时产物清单（`sinceMs` = 0 表示全量）。
 *
 * 每一条都带「删了会怎样」的判据，供面板分组与默认勾选：
 *
 * | 字段 | 含义 |
 * | --- | --- |
 * | `mediaStem` | 属于哪部片（猜不出是 `''`） |
 * | `regenerable` | 能不能重建（代理总能重压；碎片字幕要看是否已被工程字幕取代） |
 * | `superseded` | 碎片字幕：同 stem 已有非空工程快照 / 暂存草稿 |
 * | `current` | 是否属于当前打开的那部片 |
 * | `defaultKeep` | 按策略表算出的默认值（见 `computeDefaultKeep`） |
 * | `group` | `proxy` / `fragment`（面板分组用） |
 */
function listCleanupCandidates(outputDir, sinceMs = 0, options = {}) {
  const out = path.resolve(outputDir);
  const items = [];
  const threshold = Number(sinceMs) || 0;
  const currentStem = options.currentMediaPath
    ? path.basename(String(options.currentMediaPath), path.extname(String(options.currentMediaPath)))
    : '';

  const collect = (dir, kind) => {
    let entries;
    try {
      entries = fs.readdirSync(dir, { withFileTypes: true });
    } catch {
      return;
    }
    for (const entry of entries) {
      if (!entry.isFile()) continue;
      const full = path.join(dir, entry.name);
      const isFragment = kind === 'fragment' && isFragmentSubtitle(entry.name);
      const isProxy = kind === 'proxy' && entry.name.toLowerCase().endsWith('.mp4');
      if (!isFragment && !isProxy) continue;
      const isPartProxy = isProxy && entry.name.toLowerCase().includes('.part.');
      const stat = safeStat(full);
      if (!stat) continue;
      if (isPartProxy && Date.now() - stat.mtimeMs < ORPHAN_PROXY_PART_AGE_MS) continue;
      if (threshold && stat.mtimeMs < threshold) continue;
      const mediaStem = mediaStemOf(entry.name, kind);
      const superseded = isFragment ? isSupersededFragment(out, mediaStem) : false;
      const current = isPartProxy ? false : Boolean(mediaStem) && mediaStem === currentStem;
      items.push({
        path: full,
        name: entry.name,
        kind,
        group: kind,
        size: stat.size,
        mtime: stat.mtimeMs,
        mediaStem,
        regenerable: isProxy ? true : superseded,
        superseded,
        current,
        orphanPart: isPartProxy,
        defaultKeep: computeDefaultKeep(
          { kind, mediaStem, current, superseded, orphanPart: isPartProxy },
          options.config,
        ),
      });
    }
  };

  collect(out, 'fragment');
  collect(path.join(out, 'web_proxies'), 'proxy');

  items.sort((a, b) => {
    if (a.kind !== b.kind) return a.kind === 'fragment' ? -1 : 1;
    return a.name.localeCompare(b.name, 'zh-Hans-CN');
  });
  return items;
}

/**
 * 默认保留策略（纯函数，写死判据，不让渲染层猜）：
 *
 * - 代理 · 属于当前打开的片 → **保留**（重压要几分钟 CPU，退出不该默认把它删了）
 * - 代理 · 其它片 → 删除（可重建）
 * - 碎片字幕 · 已被工程字幕取代 → 删除
 * - 碎片字幕 · 没有工程快照 → **保留**（可能是唯一副本）
 * - 猜不出属于哪部片 / 解析失败 → **保留**（安全侧）
 */
function computeDefaultKeep(item, config) {
  if (!item) return true;
  if (item.orphanPart === true) return config?.proxies === 'keep';
  if (!item.mediaStem) return true;
  if (item.kind === 'proxy') {
    const rule = config?.proxies ?? 'non-current';
    if (rule === 'keep') return true;
    if (rule === 'all') return false;
    return Boolean(item.current);
  }
  if (item.kind === 'fragment') {
    const rule = config?.fragments ?? 'superseded';
    if (rule === 'keep') return true;
    if (rule === 'all') return false;
    return !item.superseded;
  }
  return true;
}

/** 按结构化 QuitCleanupConfig 算出要保留的路径列表。 */
function resolveKeepByConfig(config, items = []) {
  const list = Array.isArray(items) ? items : [];
  if (config && config.mode === 'never') return list.map((item) => item.path);
  return list.filter((item) => computeDefaultKeep(item, config)).map((item) => item.path);
}

/** 按策略算出要保留的路径列表（`auto-*` 三条策略共用）。 */
function resolveKeepByPolicy(policy, items = []) {
  const list = Array.isArray(items) ? items : [];
  if (policy === 'auto-keep') return list.map((item) => item.path);
  if (policy === 'auto-delete') return [];
  if (policy === 'auto-default') {
    return list.filter((item) => computeDefaultKeep(item)).map((item) => item.path);
  }
  return [];
}

const GROUP_LABEL = { proxy: '视频代理', fragment: '片段字幕' };
const GROUP_NOTE = {
  proxy: '可重建：重压约几分钟。当前影片的代理默认保留。',
  fragment: '已被当前工程字幕覆盖的默认删除；没有工程快照的默认保留（可能是唯一副本）。',
};

/** 面板顶部的汇总：分组计数 / 体积 / 默认保留数（主进程算，渲染层只展示）。 */
function summarizeCleanup(items = [], config) {
  const list = Array.isArray(items) ? items : [];
  const groups = new Map();
  let bytes = 0;
  let keepBytes = 0;
  let keepCount = 0;
  for (const item of list) {
    const key = item.kind === 'proxy' ? 'proxy' : 'fragment';
    const group = groups.get(key) || {
      kind: key,
      label: GROUP_LABEL[key],
      note: GROUP_NOTE[key],
      count: 0,
      bytes: 0,
      defaultKeepCount: 0,
      defaultKeepBytes: 0,
      regenerable: key === 'proxy',
    };
    const size = Number(item.size) || 0;
    group.count += 1;
    group.bytes += size;
    if (computeDefaultKeep(item, config)) {
      group.defaultKeepCount += 1;
      group.defaultKeepBytes += size;
      keepBytes += size;
      keepCount += 1;
    }
    groups.set(key, group);
    bytes += size;
  }
  return {
    count: list.length,
    bytes,
    keepCount,
    keepBytes,
    deleteCount: list.length - keepCount,
    deleteBytes: Math.max(0, bytes - keepBytes),
    groups: Array.from(groups.values()),
  };
}

/**
 * 删除未勾选的候选文件。
 *
 * 只允许删除 `candidates` 里出现过的路径，渲染进程无法通过伪造路径删别的文件。
 */
function deleteCleanupCandidates(candidates, keepPaths = []) {
  const allowed = new Map(candidates.map((item) => [path.resolve(item.path), item]));
  const keep = new Set((keepPaths || []).map((p) => path.resolve(String(p))));
  let removed = 0;
  let failed = 0;
  let freed = 0;
  const errors = [];

  for (const [full, item] of allowed) {
    if (keep.has(full)) continue;
    try {
      const stat = safeStat(full);
      fs.unlinkSync(full);
      removed += 1;
      freed += stat ? stat.size : item.size || 0;
    } catch (err) {
      failed += 1;
      errors.push(`${item.name}: ${err && err.message ? err.message : err}`);
    }
  }
  return { removed, failed, freed, errors };
}

function isLogFile(name) {
  const lower = String(name || '').toLowerCase();
  return lower.endsWith('.log') || lower.includes('.log.');
}

/**
 * 日志保留：默认保留 14 天、整个日志目录最多 64 MB。
 *
 * 只删轮转出来的备份（kikusub.log.1 / main.log.1 …），永远不碰正在写的
 * `kikusub.log` 与 `main.log`——正在写的那个由 RotatingFileHandler 自己轮转。
 */
function pruneLogs(logDir, options = {}) {
  const dir = path.resolve(logDir);
  const maxAgeDays = options.maxAgeDays ?? 14;
  const maxTotalBytes = options.maxTotalBytes ?? 64 * 1024 * 1024;
  const activeNames = new Set(options.activeNames || ['kikusub.log', 'main.log']);
  const cutoff = Date.now() - maxAgeDays * 24 * 60 * 60 * 1000;

  let entries;
  try {
    entries = fs.readdirSync(dir, { withFileTypes: true });
  } catch {
    return { removed: 0, freed: 0, totalBytes: 0, kept: 0 };
  }

  const files = [];
  for (const entry of entries) {
    if (!entry.isFile() || !isLogFile(entry.name)) continue;
    const full = path.join(dir, entry.name);
    const stat = safeStat(full);
    if (!stat) continue;
    files.push({ path: full, name: entry.name, size: stat.size, mtimeMs: stat.mtimeMs });
  }

  let removed = 0;
  let freed = 0;
  const remove = (file) => {
    try {
      fs.unlinkSync(file.path);
      removed += 1;
      freed += file.size;
      return true;
    } catch {
      return false;
    }
  };

  // 1) 过期备份
  for (const file of files) {
    if (activeNames.has(file.name)) continue;
    if (file.mtimeMs < cutoff) remove(file);
  }

  // 2) 总量上限：从最旧的备份开始删，直到达标或只剩活动日志
  let remaining = files.filter((file) => fs.existsSync(file.path));
  let total = remaining.reduce((n, file) => n + file.size, 0);
  const backups = remaining
    .filter((file) => !activeNames.has(file.name))
    .sort((a, b) => a.mtimeMs - b.mtimeMs);
  for (const file of backups) {
    if (total <= maxTotalBytes) break;
    if (remove(file)) total -= file.size;
  }
  remaining = files.filter((file) => fs.existsSync(file.path));

  return {
    removed,
    freed,
    totalBytes: remaining.reduce((n, file) => n + file.size, 0),
    kept: remaining.length,
  };
}

const BLOCKED_OPEN_EXTS = new Set([
  '.app',
  '.command',
  '.sh',
  '.scpt',
  '.scptd',
  '.workflow',
  '.pkg',
  '.dmg',
  '.exe',
  '.bat',
  '.cmd',
  '.vbs',
  '.ps1',
  '.action',
  '.terminal',
  '.tool',
  '.osa',
  '.applescript',
  '.zsh',
  '.bash',
  '.jar',
  '.webloc',
  '.inetloc',
]);

function classifyShellOpenTarget(target) {
  if (typeof target !== 'string' || !target.trim()) return { kind: 'reject', reason: '' };
  const s = target.trim();
  if (/^https?:\/\//i.test(s)) return { kind: 'url', target: s };
  if (/^[a-z][a-z0-9+.-]+:/i.test(s)) {
    return { kind: 'reject', reason: '不支持的链接协议' };
  }
  const ext = path.extname(s).toLowerCase();
  if (BLOCKED_OPEN_EXTS.has(ext)) {
    return { kind: 'reject', reason: '出于安全原因，禁止直接打开可执行文件' };
  }
  if (!path.isAbsolute(s) || !fs.existsSync(s)) {
    return { kind: 'reject', reason: '文件或目录不存在或不是绝对路径' };
  }
  let realPath;
  try {
    realPath = fs.realpathSync(s);
  } catch {
    return { kind: 'reject', reason: '无法解析文件路径' };
  }
  if (BLOCKED_OPEN_EXTS.has(path.extname(realPath).toLowerCase())) {
    return { kind: 'reject', reason: '出于安全原因，禁止直接打开可执行文件' };
  }
  if (/\.html?$/i.test(realPath)) return { kind: 'html', target: realPath };
  return { kind: 'path', target: realPath };
}

function isPermissionError(err) {
  return Boolean(err && (err.code === 'EACCES' || err.code === 'EPERM'));
}

function modelsPresent(dir, onPermissionError) {
  if (!dir) return false;
  const whisper = path.join(dir, 'anime-whisper', 'model.safetensors');
  try {
    fs.accessSync(whisper, fs.constants.R_OK);
    return true;
  } catch (err) {
    if (isPermissionError(err) && typeof onPermissionError === 'function') {
      onPermissionError(whisper, err);
    }
  }
  const qwenDir = path.join(dir, 'qwen3-asr-ja-anime');
  try {
    fs.accessSync(path.join(qwenDir, 'config.json'), fs.constants.R_OK);
    return fs.readdirSync(qwenDir).some((name) => name.endsWith('.safetensors'));
  } catch (err) {
    if (isPermissionError(err) && typeof onPermissionError === 'function') {
      onPermissionError(qwenDir, err);
    }
    return false;
  }
}

function findToolInDirs(name, dirs, onPermissionError) {
  if (!name || !Array.isArray(dirs)) return null;
  for (const dir of dirs) {
    if (!dir) continue;
    const candidate = path.join(dir, name);
    try {
      fs.accessSync(candidate, fs.constants.F_OK);
      return candidate;
    } catch (err) {
      if (isPermissionError(err) && typeof onPermissionError === 'function') {
        onPermissionError(candidate, err);
      }
    }
  }
  return null;
}

module.exports = {
  ORPHAN_PROXY_PART_AGE_MS,
  classifyShellOpenTarget,
  computeDefaultKeep,
  findToolInDirs,
  isPermissionError,
  mediaStemOf,
  modelsPresent,
  resolveKeepByConfig,
  resolveKeepByPolicy,
  summarizeCleanup,
  deleteCleanupCandidates,
  isFragmentSubtitle,
  isSupersededFragment,
  listCleanupCandidates,
  pruneLogs,
};
