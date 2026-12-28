const test = require('node:test');
const assert = require('node:assert/strict');
const {
  RELEASES_PAGE,
  compareSemver,
  parseLatestRelease,
  isSafeReleaseUrl,
  createUpdateChecker,
} = require('../main/updateChecker.cjs');

test('compareSemver handles standard, v-prefixed, and prerelease versions', () => {
  assert.equal(compareSemver('1.2.0', '1.1.0'), 1);
  assert.equal(compareSemver('v1.1.1', '1.1.0'), 1);
  assert.equal(compareSemver('1.1.0', '1.1.0'), 0);
  assert.equal(compareSemver('1.0.9', '1.1.0'), -1);
  assert.equal(compareSemver('1.2.0', '1.2.0-beta.1'), 1);
  assert.equal(compareSemver('1.2.0-beta.1', '1.2.0'), -1);
  assert.equal(compareSemver('invalid', '1.1.0'), 0);
});

test('parseLatestRelease detects newer release and sanitizes external URL', () => {
  const res = parseLatestRelease(
    {
      tag_name: 'v1.2.0',
      name: 'KikuSub 1.2.0',
      html_url: `${RELEASES_PAGE}/tag/v1.2.0`,
      published_at: '2026-12-25T00:00:00Z',
      body: '## KikuSub 1.2.0\n\n- 新增柔光字幕导出与版本更新提醒\n',
    },
    '1.1.0',
  );
  assert.equal(res.ok, true);
  assert.equal(res.status, 'update');
  assert.equal(res.latestVersion, '1.2.0');
  assert.equal(res.releaseUrl, `${RELEASES_PAGE}/tag/v1.2.0`);
  assert.equal(res.summary, '新增柔光字幕导出与版本更新提醒');

  // 非官方域名必须被回退到官方 Releases 页
  const untrusted = parseLatestRelease(
    { tag_name: 'v1.2.0', html_url: 'https://evil.example.com/fake' },
    '1.1.0',
  );
  assert.equal(untrusted.releaseUrl, RELEASES_PAGE);
  assert.equal(isSafeReleaseUrl('https://evil.example.com/fake'), false);
});

test('isSafeReleaseUrl enforces exact origin and path boundary', () => {
  assert.equal(isSafeReleaseUrl(RELEASES_PAGE), true);
  assert.equal(isSafeReleaseUrl(`${RELEASES_PAGE}/tag/v1.2.0`), true);
  assert.equal(isSafeReleaseUrl(`${RELEASES_PAGE}-other`), false);
  assert.equal(isSafeReleaseUrl(RELEASES_PAGE.replace('https://', 'http://')), false);
  assert.equal(isSafeReleaseUrl(`${RELEASES_PAGE}/../evil`), false);
  assert.equal(isSafeReleaseUrl('javascript:alert(1)'), false);
});

test('parseLatestRelease ignores draft and prerelease', () => {
  const pre = parseLatestRelease({ tag_name: 'v2.0.0-rc.1', prerelease: true }, '1.1.0');
  assert.equal(pre.status, 'latest');
  const draft = parseLatestRelease({ tag_name: 'v2.0.0', draft: true }, '1.1.0');
  assert.equal(draft.status, 'latest');
});

test('createUpdateChecker caches results and fails gracefully offline', async () => {
  let calls = 0;
  let clock = 1000;
  const checker = createUpdateChecker({
    currentVersion: '1.1.0',
    now: () => clock,
    fetchImpl: async () => {
      calls += 1;
      return {
        ok: true,
        status: 200,
        json: async () => ({ tag_name: 'v1.2.0', html_url: `${RELEASES_PAGE}/tag/v1.2.0` }),
      };
    },
  });

  const first = await checker.check();
  const second = await checker.check();
  assert.equal(first.status, 'update');
  assert.equal(second.status, 'update');
  assert.equal(calls, 1, 'second call within TTL should hit cache');

  const forced = await checker.check({ force: true });
  assert.equal(forced.status, 'update');
  assert.equal(calls, 2, 'force=true should bypass cache');

  const offline = createUpdateChecker({
    currentVersion: '1.1.0',
    fetchImpl: async () => {
      throw new Error('ECONNREFUSED');
    },
  });
  const errRes = await offline.check();
  assert.equal(errRes.ok, false);
  assert.equal(errRes.status, 'error');
  assert.equal(errRes.currentVersion, '1.1.0');
});
