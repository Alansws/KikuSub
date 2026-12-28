/**
 * 轻量级版本更新检查（只提示、不自动下载覆盖）。
 *
 * 设计原则：
 * 1. 绝不阻塞启动，网络失败或超时（4s）一律静默返回 error，不弹窗打扰；
 * 2. 内存缓存 12 小时（手动点击「检查更新」时可传 force: true 强制刷新）；
 * 3. 严格校验外链前缀，只允许打开官方 GitHub Releases 页面；
 * 4. 跳过 draft 与 prerelease，只提示正式版。
 */

const REPO_SLUG = 'Alansws/KikuSub';
const RELEASES_PAGE = `https://github.com/${REPO_SLUG}/releases`;
const RELEASES_URL_OBJ = new URL(RELEASES_PAGE);
const API_URL = `https://api.github.com/repos/${REPO_SLUG}/releases/latest`;
const CACHE_TTL_MS = 12 * 60 * 60 * 1000;
const REQUEST_TIMEOUT_MS = 4000;

/**
 * 解析 semver 主版本三元组（忽略前导 v 与预发布后缀）。
 * 无法解析时返回 null。
 */
function parseSemver(raw) {
  const text = String(raw || '').trim().replace(/^v/i, '');
  const m = text.match(/^(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?/);
  if (!m) return null;
  return {
    major: Number(m[1]),
    minor: Number(m[2]),
    patch: Number(m[3]),
    prerelease: m[4] || '',
  };
}

/**
 * 比较两个版本号：a > b 返回 1，a < b 返回 -1，相等或不可比返回 0。
 * 同主版本下，正式版 > 预发布版（1.2.0 > 1.2.0-beta.1）。
 */
function compareSemver(a, b) {
  const pa = parseSemver(a);
  const pb = parseSemver(b);
  if (!pa || !pb) return 0;
  for (const key of ['major', 'minor', 'patch']) {
    if (pa[key] !== pb[key]) return pa[key] > pb[key] ? 1 : -1;
  }
  if (!pa.prerelease && pb.prerelease) return 1;
  if (pa.prerelease && !pb.prerelease) return -1;
  if (pa.prerelease !== pb.prerelease) return pa.prerelease > pb.prerelease ? 1 : -1;
  return 0;
}

/** 从 Release notes 正文提取第一句简短摘要（去掉 Markdown 标记）。 */
function extractSummary(body) {
  const lines = String(body || '')
    .split(/\r?\n/)
    .map((l) => l.trim())
    .filter((l) => l && !l.startsWith('#') && !l.startsWith('---') && !l.startsWith('>'));
  if (!lines.length) return '';
  const first = lines[0]
    .replace(/^[-*]\s+/, '')
    .replace(/\[([^\]]+)\]\([^)]+\)/g, '$1')
    .replace(/[`*_]/g, '')
    .trim();
  return first.length > 90 ? `${first.slice(0, 89)}…` : first;
}

/** 校验外链是否属于官方 Releases 页。 */
function isSafeReleaseUrl(url) {
  if (typeof url !== 'string' || !url.trim()) return false;
  try {
    const parsed = new URL(url);
    return (
      parsed.protocol === 'https:' &&
      parsed.origin === RELEASES_URL_OBJ.origin &&
      (parsed.pathname === RELEASES_URL_OBJ.pathname ||
        parsed.pathname.startsWith(`${RELEASES_URL_OBJ.pathname}/`))
    );
  } catch {
    return false;
  }
}

/** 将 GitHub latest release 响应归一为前端结构。 */
function parseLatestRelease(data, currentVersion) {
  const cur = String(currentVersion || '0.0.0').replace(/^v/i, '');
  if (!data || typeof data !== 'object' || data.draft || data.prerelease) {
    return {
      ok: true,
      status: 'latest',
      currentVersion: cur,
      latestVersion: cur,
      releaseUrl: RELEASES_PAGE,
      releaseName: '',
      publishedAt: '',
      summary: '',
    };
  }
  const latestRaw = String(data.tag_name || data.name || '').trim();
  const latest = latestRaw.replace(/^v/i, '');
  const hasUpdate = Boolean(latest && compareSemver(latest, cur) > 0);
  const releaseUrl = isSafeReleaseUrl(data.html_url) ? data.html_url : RELEASES_PAGE;
  return {
    ok: true,
    status: hasUpdate ? 'update' : 'latest',
    currentVersion: cur,
    latestVersion: latest || cur,
    releaseUrl,
    releaseName: String(data.name || latestRaw || '').trim(),
    publishedAt: String(data.published_at || '').trim(),
    summary: extractSummary(data.body),
  };
}

function createUpdateChecker({ currentVersion, fetchImpl = globalThis.fetch, now = () => Date.now() }) {
  let cached = null;
  let cachedAt = 0;

  async function check({ force = false } = {}) {
    const ts = now();
    if (!force && cached && ts - cachedAt < CACHE_TTL_MS) {
      return cached;
    }
    const cur = String(currentVersion || '0.0.0').replace(/^v/i, '');
    if (typeof fetchImpl !== 'function') {
      return {
        ok: false,
        status: 'error',
        currentVersion: cur,
        latestVersion: cur,
        releaseUrl: RELEASES_PAGE,
        releaseName: '',
        publishedAt: '',
        summary: '',
        error: 'fetch unavailable',
        checkedAt: ts,
      };
    }

    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);
    try {
      const res = await fetchImpl(API_URL, {
        method: 'GET',
        headers: {
          Accept: 'application/vnd.github+json',
          'User-Agent': `KikuSub/${cur}`,
        },
        signal: controller.signal,
      });
      if (!res || !res.ok) {
        return {
          ok: false,
          status: 'error',
          currentVersion: cur,
          latestVersion: cur,
          releaseUrl: RELEASES_PAGE,
          releaseName: '',
          publishedAt: '',
          summary: '',
          error: `HTTP ${res ? res.status : 'unknown'}`,
          checkedAt: ts,
        };
      }
      const json = await res.json();
      const parsed = { ...parseLatestRelease(json, cur), checkedAt: ts };
      cached = parsed;
      cachedAt = ts;
      return parsed;
    } catch (err) {
      return {
        ok: false,
        status: 'error',
        currentVersion: cur,
        latestVersion: cur,
        releaseUrl: RELEASES_PAGE,
        releaseName: '',
        publishedAt: '',
        summary: '',
        error: err && err.name === 'AbortError' ? 'timeout' : String((err && err.message) || err),
        checkedAt: ts,
      };
    } finally {
      clearTimeout(timer);
    }
  }

  return { check };
}

function registerUpdateIpc({ ipcMain, app, shell, mainLog }) {
  const checker = createUpdateChecker({ currentVersion: app.getVersion() });

  ipcMain.handle('update:check', async (_e, opts) => {
    if (process.env.KIKUSUB_NO_UPDATE_CHECK === '1') {
      const cur = app.getVersion();
      return {
        ok: true,
        status: 'latest',
        currentVersion: cur,
        latestVersion: cur,
        releaseUrl: RELEASES_PAGE,
        releaseName: '',
        publishedAt: '',
        summary: '',
        checkedAt: Date.now(),
      };
    }
    const result = await checker.check({ force: Boolean(opts && opts.force) });
    if (mainLog && result.status === 'update') {
      mainLog('info', `update available: ${result.currentVersion} -> ${result.latestVersion}`);
    }
    return result;
  });

  ipcMain.handle('update:open-release', async (_e, url) => {
    const target = isSafeReleaseUrl(url) ? url : RELEASES_PAGE;
    await shell.openExternal(target);
    return { ok: true, url: target };
  });
}

module.exports = {
  RELEASES_PAGE,
  parseSemver,
  compareSemver,
  extractSummary,
  isSafeReleaseUrl,
  parseLatestRelease,
  createUpdateChecker,
  registerUpdateIpc,
};
