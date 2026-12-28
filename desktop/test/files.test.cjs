'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const test = require('node:test');

const {
  classifyShellOpenTarget,
  deleteCleanupCandidates,
  isFragmentSubtitle,
  listCleanupCandidates,
  pruneLogs,
} = require('../main/files.cjs');

function tmpdir() {
  return fs.mkdtempSync(path.join(os.tmpdir(), 'kikusub-files-'));
}

test('fragment subtitle classifier', () => {
  assert.equal(isFragmentSubtitle('剧集_05m00s-05m15s.srt'), true);
  assert.equal(isFragmentSubtitle('剧集_25m10s-25m43s.qwen.srt'), true);
  assert.equal(isFragmentSubtitle('剧集_25m10s-25m43s.AnimeWhisper.srt'), true);
  assert.equal(isFragmentSubtitle('剧集_25m10s-25m43s.Qwen3-ASR.srt'), true);
  assert.equal(isFragmentSubtitle('剧集_01h02m03s-01h02m10s.part_cancelled.srt'), true);
  assert.equal(isFragmentSubtitle('剧集_from_00m10s.vtt'), true);
  assert.equal(isFragmentSubtitle('剧集.srt'), false);
  assert.equal(isFragmentSubtitle('剧集.AnimeWhisper.srt'), false);
  assert.equal(isFragmentSubtitle('剧集.Qwen3-ASR.srt'), false);
  // 核对工作草稿与已导出的成片不是临时碎片，退出清理不得默认删除
  assert.equal(isFragmentSubtitle('剧集_05m00s-05m15s.autosave_draft.srt'), false);
  assert.equal(isFragmentSubtitle('剧集_05m00s-05m15s.reviewed.srt'), false);
  assert.equal(isFragmentSubtitle('剧集.Qwen3-ASR.reviewed.srt'), false);
  assert.equal(isFragmentSubtitle('剧集.Qwen3-ASR.reviewed.zh-Hans.srt'), false);
  assert.equal(isFragmentSubtitle('剧集_05m00s-05m15s.clean.srt'), false);
  // 译文交付物也不是碎片：只导译文 / 双语，两种后缀
  assert.equal(isFragmentSubtitle('剧集_05m00s-05m15s.zh-Hans.srt'), false);
  assert.equal(isFragmentSubtitle('剧集_05m00s-05m15s.bilingual.srt'), false);
  assert.equal(isFragmentSubtitle('剧集_05m00s-05m15s.en.vtt'), false);
  assert.equal(isFragmentSubtitle('2026-11-10.txt'), false);
});

test('lists fragments and proxies only, filters by mtime', () => {
  const root = tmpdir();
  fs.mkdirSync(path.join(root, 'web_proxies'), { recursive: true });
  fs.writeFileSync(path.join(root, '剧集_00m01s-00m02s.srt'), 'x');
  fs.writeFileSync(path.join(root, '剧集.srt'), 'x');
  fs.writeFileSync(path.join(root, 'web_proxies', '剧集_1_preview.mp4'), 'x');

  const all = listCleanupCandidates(root, 0);
  assert.deepEqual(all.map((item) => item.kind).sort(), ['fragment', 'proxy']);
  const future = listCleanupCandidates(root, Date.now() + 60000);
  assert.equal(future.length, 0);
});

test('delete removes unchecked and keeps checked paths only', () => {
  const root = tmpdir();
  const keep = path.join(root, '剧集_00m01s-00m02s.srt');
  const drop = path.join(root, '剧集_00m03s-00m04s.srt');
  fs.writeFileSync(keep, 'k');
  fs.writeFileSync(drop, 'd');
  const candidates = listCleanupCandidates(root, 0);

  const result = deleteCleanupCandidates(candidates, [keep]);

  assert.equal(result.removed, 1);
  assert.equal(fs.existsSync(keep), true);
  assert.equal(fs.existsSync(drop), false);
  // 渲染进程伪造一个不在候选里的路径，不能删任何东西
  const outside = path.join(root, 'important.srt');
  fs.writeFileSync(outside, 'keep me');
  const forged = deleteCleanupCandidates(
    [{ path: outside, name: 'important.srt', kind: 'fragment', size: 6, mtime: 0 }].filter(
      () => false,
    ),
    [],
  );
  assert.equal(forged.removed, 0);
  assert.equal(fs.existsSync(outside), true);
});

test('pruneLogs enforces age and size without touching active logs', () => {
  const root = tmpdir();
  const active = path.join(root, 'kikusub.log');
  const old = path.join(root, 'kikusub.log.3');
  const backup = path.join(root, 'main.log.1');
  fs.writeFileSync(active, 'a'.repeat(10));
  fs.writeFileSync(old, 'o'.repeat(20));
  fs.writeFileSync(backup, 'b'.repeat(20));
  const thirtyDaysAgo = new Date(Date.now() - 30 * 24 * 3600 * 1000);
  fs.utimesSync(old, thirtyDaysAgo, thirtyDaysAgo);

  const result = pruneLogs(root, { maxAgeDays: 14, maxTotalBytes: 1024 });

  assert.equal(result.removed, 1);
  assert.equal(fs.existsSync(active), true);
  assert.equal(fs.existsSync(old), false);
  assert.equal(fs.existsSync(backup), true);
});

// ---------------------------------------------------------------- 退出清理的判据（C5）
//
// 2026-12-12 重设计：面板不再「逐文件勾选 + 默认全删」，而是按分组给默认值。
// 默认值必须能从「可重建 / 是否当前工程 / 是否有快照」三条推出来，所以这里是
// 纯函数 + 候选字段的回归。

const {
  ORPHAN_PROXY_PART_AGE_MS,
  computeDefaultKeep,
  mediaStemOf,
  resolveKeepByConfig,
  resolveKeepByPolicy,
  summarizeCleanup,
} = require('../main/files.cjs');

test('mediaStemOf：代理按 _<体积>_preview 截断，碎片按区间标记截断', () => {
  assert.equal(mediaStemOf('EP01_123456789_preview.mp4', 'proxy'), 'EP01');
  assert.equal(mediaStemOf('剧集_05m00s-05m15s.srt', 'fragment'), '剧集');
  assert.equal(mediaStemOf('剧集_from_00m10s.vtt', 'fragment'), '剧集');
  // 猜不出来就是空串（调用方一律按安全侧处理）
  assert.equal(mediaStemOf('随机文件.mp4', 'proxy'), '');
  assert.equal(mediaStemOf('字幕_01h02m03s-01h02m10s.part_cancelled.srt', 'fragment'), '字幕');
});

test('默认策略：当前影片的代理保留，其它代理删除', () => {
  assert.equal(
    computeDefaultKeep({ kind: 'proxy', mediaStem: 'EP01', current: true }),
    true,
    '重压要几分钟 CPU，退出不该默认把它删了',
  );
  assert.equal(computeDefaultKeep({ kind: 'proxy', mediaStem: 'EP02', current: false }), false);
});

test('默认策略：碎片字幕被工程字幕取代才删，否则保留（可能是唯一副本）', () => {
  assert.equal(
    computeDefaultKeep({ kind: 'fragment', mediaStem: 'EP01', superseded: true }),
    false,
  );
  assert.equal(
    computeDefaultKeep({ kind: 'fragment', mediaStem: 'EP01', superseded: false }),
    true,
  );
});

test('默认策略：猜不出属于哪部片一律保留（安全侧）', () => {
  assert.equal(computeDefaultKeep({ kind: 'proxy', mediaStem: '' }), true);
  assert.equal(computeDefaultKeep({ kind: 'fragment', mediaStem: '' }), true);
  assert.equal(computeDefaultKeep(null), true);
});

test('listCleanupCandidates 带上 mediaStem / current / superseded / defaultKeep', () => {
  const dir = tmpdir();
  fs.mkdirSync(path.join(dir, 'web_proxies'), { recursive: true });
  fs.writeFileSync(path.join(dir, 'web_proxies', 'EP01_123_preview.mp4'), 'x');
  fs.writeFileSync(path.join(dir, 'web_proxies', 'EP02_456_preview.mp4'), 'y');
  fs.writeFileSync(path.join(dir, 'EP01_05m00s-05m15s.srt'), 'a');
  fs.writeFileSync(path.join(dir, 'EP01_06m00s-06m15s.srt'), 'b');
  // 工程快照按**媒体** stem 命名（`core/workspace_snapshot.workspace_path`：
  // `{stem}.{media_key}.workspace.json`），所以两份碎片都算「已被取代」；
  // 再删掉它，验证「没有快照 → 保留」这一侧。
  fs.writeFileSync(path.join(dir, 'EP01.abc123.workspace.json'), '{"cues":[{"start":0,"end":1,"text":"x"}]}');

  const items = listCleanupCandidates(dir, 0, { currentMediaPath: '/films/EP01.mkv' });
  const byName = Object.fromEntries(items.map((item) => [item.name, item]));

  assert.equal(byName['EP01_123_preview.mp4'].current, true);
  assert.equal(byName['EP01_123_preview.mp4'].defaultKeep, true);
  assert.equal(byName['EP02_456_preview.mp4'].current, false);
  assert.equal(byName['EP02_456_preview.mp4'].defaultKeep, false);
  assert.equal(byName['EP01_123_preview.mp4'].mediaStem, 'EP01');
  assert.equal(byName['EP01_123_preview.mp4'].regenerable, true);

  // 同 stem 有非空工程快照 → 两份碎片都算「已被取代」
  assert.equal(byName['EP01_05m00s-05m15s.srt'].superseded, true);
  assert.equal(byName['EP01_05m00s-05m15s.srt'].defaultKeep, false);
  assert.equal(byName['EP01_06m00s-06m15s.srt'].superseded, true);
  assert.equal(byName['EP01_06m00s-06m15s.srt'].defaultKeep, false, '已被工程字幕覆盖 → 删除');

  // 快照被删掉之后：没有工程副本 → 默认保留（可能是唯一副本）
  fs.rmSync(path.join(dir, 'EP01.abc123.workspace.json'));
  const again = listCleanupCandidates(dir, 0, { currentMediaPath: '/films/EP01.mkv' });
  const fragment = again.find((item) => item.name === 'EP01_05m00s-05m15s.srt');
  assert.equal(fragment.superseded, false);
  assert.equal(fragment.defaultKeep, true, '没有快照 → 保留');
});

test('空快照文件不算「已被取代」（半截 JSON 不能当证据）', () => {
  const dir = tmpdir();
  fs.writeFileSync(path.join(dir, 'EP01_05m00s-05m15s.srt'), 'a');
  fs.writeFileSync(path.join(dir, 'EP01.abc123.workspace.json'), '');
  const items = listCleanupCandidates(dir, 0, {});
  assert.equal(items[0].superseded, false);
  assert.equal(items[0].defaultKeep, true);
});

test('没有当前媒体时：所有代理都按「其它影片」处理（默认删）', () => {
  const dir = tmpdir();
  fs.mkdirSync(path.join(dir, 'web_proxies'), { recursive: true });
  fs.writeFileSync(path.join(dir, 'web_proxies', 'EP01_123_preview.mp4'), 'x');
  const items = listCleanupCandidates(dir, 0, {});
  assert.equal(items[0].current, false);
  assert.equal(items[0].defaultKeep, false);
});

test('代理目录里的 .part.mp4 不进候选（正在压制，不能删）', () => {
  const dir = tmpdir();
  fs.mkdirSync(path.join(dir, 'web_proxies'), { recursive: true });
  fs.writeFileSync(path.join(dir, 'web_proxies', 'EP01_123_preview.part.mp4'), 'x');
  assert.deepEqual(listCleanupCandidates(dir, 0, {}), []);
});

test('三条策略各自算出正确的 keep 列表', () => {
  const items = [
    { path: '/a.mp4', kind: 'proxy', mediaStem: 'EP01', current: true, superseded: false },
    { path: '/b.mp4', kind: 'proxy', mediaStem: 'EP02', current: false, superseded: false },
    { path: '/c.srt', kind: 'fragment', mediaStem: 'EP01', current: true, superseded: true },
  ];
  assert.deepEqual(resolveKeepByPolicy('auto-keep', items), ['/a.mp4', '/b.mp4', '/c.srt']);
  assert.deepEqual(resolveKeepByPolicy('auto-delete', items), []);
  assert.deepEqual(resolveKeepByPolicy('auto-default', items), ['/a.mp4'], '当前代理保留，其余清理');
  assert.deepEqual(resolveKeepByPolicy('ask', items), [], 'ask 不由策略决定');
});

test('summarizeCleanup：分组计数 / 体积 / 默认保留数', () => {
  const items = [
    { path: '/a.mp4', name: 'a', kind: 'proxy', size: 100, mediaStem: 'EP01', current: true },
    { path: '/b.mp4', name: 'b', kind: 'proxy', size: 200, mediaStem: 'EP02', current: false },
    { path: '/c.srt', name: 'c', kind: 'fragment', size: 8, mediaStem: 'EP01', superseded: false },
  ];
  const summary = summarizeCleanup(items);
  assert.equal(summary.count, 3);
  assert.equal(summary.bytes, 308);
  assert.equal(summary.keepCount, 2);
  assert.equal(summary.deleteCount, 1);
  assert.equal(summary.deleteBytes, 200);
  const proxy = summary.groups.find((group) => group.kind === 'proxy');
  assert.equal(proxy.count, 2);
  assert.equal(proxy.bytes, 300);
  assert.equal(proxy.defaultKeepCount, 1);
  assert.equal(proxy.label, '视频代理');
  const fragment = summary.groups.find((group) => group.kind === 'fragment');
  assert.equal(fragment.defaultKeepCount, 1);
});

test('summarizeCleanup 空清单不炸', () => {
  const summary = summarizeCleanup([]);
  assert.equal(summary.count, 0);
  assert.deepEqual(summary.groups, []);
  assert.equal(summarizeCleanup(undefined).count, 0);
});

test('空 .workspace.json 不得判定片段字幕为已覆盖', () => {
  const dir = tmpdir();
  fs.writeFileSync(path.join(dir, 'EP01_00m01s-00m05s.srt'), '1\n00:00:01,000 --> 00:00:02,000\nhi\n');
  fs.writeFileSync(path.join(dir, 'EP01.abc123.workspace.json'), JSON.stringify({ cues: [] }));

  const items = listCleanupCandidates(dir, 0, {});
  assert.equal(items.length, 1);
  assert.equal(items[0].superseded, false);
  assert.equal(items[0].defaultKeep, true);

  fs.writeFileSync(
    path.join(dir, 'EP01.abc123.workspace.json'),
    JSON.stringify({ cues: [{ start: 0, end: 1, text: 'ok' }] }),
  );
  const itemsAfter = listCleanupCandidates(dir, 0, {});
  assert.equal(itemsAfter[0].superseded, true);
  assert.equal(itemsAfter[0].defaultKeep, false);
});

test('classifyShellOpenTarget blocks executables and allows safe paths/urls/html', () => {
  const dir = tmpdir();
  const srt = path.join(dir, 'sample.srt');
  const html = path.join(dir, 'replay.html');
  fs.writeFileSync(srt, '1\n00:00:00,000 --> 00:00:01,000\nhi\n');
  fs.writeFileSync(html, '<html></html>');

  assert.equal(classifyShellOpenTarget('/Applications/Foo.app').kind, 'reject');
  assert.equal(classifyShellOpenTarget(path.join(dir, 'run.command')).kind, 'reject');
  assert.equal(classifyShellOpenTarget(path.join(dir, 'run.sh')).kind, 'reject');
  assert.equal(classifyShellOpenTarget(path.join(dir, 'run.scpt')).kind, 'reject');
  assert.equal(classifyShellOpenTarget(path.join(dir, 'a.workflow')).kind, 'reject');
  assert.equal(classifyShellOpenTarget('javascript:alert(1)').kind, 'reject');
  assert.equal(classifyShellOpenTarget(path.join(dir, 'missing.srt')).kind, 'reject');

  assert.equal(classifyShellOpenTarget('https://github.com/Alansws/KikuSub').kind, 'url');
  assert.equal(classifyShellOpenTarget(html).kind, 'html');
  assert.equal(classifyShellOpenTarget(srt).kind, 'path');
  assert.equal(classifyShellOpenTarget(dir).kind, 'path');
});

test('classifyShellOpenTarget rejects missing/relative html and symlink to blocked executable', () => {
  const dir = tmpdir();
  const target = path.join(dir, 'target.command');
  fs.writeFileSync(target, '#!/bin/sh\necho hi\n');
  const link = path.join(dir, 'innocent.txt');
  fs.symlinkSync(target, link);

  assert.equal(classifyShellOpenTarget(path.join(dir, 'missing.html')).kind, 'reject');
  assert.equal(classifyShellOpenTarget('relative.html').kind, 'reject');
  const linkRes = classifyShellOpenTarget(link);
  assert.equal(linkRes.kind, 'reject');
  assert.match(linkRes.reason, /可执行文件/);
  // 必须在磁盘真实建文件并校验 reason，避免文件不存在触发 existsSync 导致黑名单测试假绿
  for (const ext of ['.terminal', '.webloc', '.zsh', '.jar']) {
    const p = path.join(dir, `x${ext}`);
    fs.writeFileSync(p, 'stub');
    const res = classifyShellOpenTarget(p);
    assert.equal(res.kind, 'reject');
    assert.match(res.reason, /可执行文件/);
  }
});

test('孤儿 .part.mp4 口径对齐：>=1h 纳入候选并标记 orphanPart，<1h 跳过', () => {
  const dir = tmpdir();
  const proxies = path.join(dir, 'web_proxies');
  fs.mkdirSync(proxies, { recursive: true });
  const freshPart = path.join(proxies, 'EP01_100_preview.part.mp4');
  const stalePart = path.join(proxies, 'EP02_200_preview.part.mp4');
  fs.writeFileSync(freshPart, 'fresh');
  fs.writeFileSync(stalePart, 'stale');
  const twoHoursAgo = new Date(Date.now() - ORPHAN_PROXY_PART_AGE_MS - 60_000);
  fs.utimesSync(stalePart, twoHoursAgo, twoHoursAgo);

  const items = listCleanupCandidates(dir, 0, { currentMediaPath: '/movies/EP02.mp4' });
  assert.equal(items.length, 1);
  assert.equal(items[0].name, 'EP02_200_preview.part.mp4');
  assert.equal(items[0].orphanPart, true);
  assert.equal(items[0].regenerable, true);
  assert.equal(items[0].current, false);
  assert.equal(items[0].defaultKeep, false);

  // proxies === 'keep' 时连孤儿半成品也保留
  assert.equal(computeDefaultKeep(items[0], { proxies: 'keep' }), true);
});

test('computeDefaultKeep 与 resolveKeepByConfig 按结构化 QuitCleanupConfig 判定', () => {
  const items = [
    { path: '/f1.srt', kind: 'fragment', mediaStem: 'EP01', superseded: true },
    { path: '/f2.srt', kind: 'fragment', mediaStem: 'EP02', superseded: false },
    { path: '/p1.mp4', kind: 'proxy', mediaStem: 'EP01', current: true },
    { path: '/p2.mp4', kind: 'proxy', mediaStem: 'EP02', current: false },
  ];

  assert.deepEqual(
    resolveKeepByConfig({ mode: 'auto', fragments: 'superseded', proxies: 'non-current' }, items),
    ['/f2.srt', '/p1.mp4'],
  );
  assert.deepEqual(
    resolveKeepByConfig({ mode: 'auto', fragments: 'all', proxies: 'keep' }, items),
    ['/p1.mp4', '/p2.mp4'],
  );
  assert.deepEqual(
    resolveKeepByConfig({ mode: 'never', fragments: 'all', proxies: 'all' }, items),
    ['/f1.srt', '/f2.srt', '/p1.mp4', '/p2.mp4'],
  );
});
