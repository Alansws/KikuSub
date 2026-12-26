import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

import { summarizeQaState } from '../renderer/src/lib/qaSummary.ts';
import { timelineQaIssues } from '../renderer/src/lib/timelineQa.ts';
import {
  formatDraftStatus,
  isQaButtonActive,
  jobActionTitle,
  jobTargetView,
  translationsEqual,
} from '../renderer/src/lib/workspaceSyncHelpers.ts';

function makeTrack(lang, texts, base = ['原文1', '原文2']) {
  return {
    lang,
    exists: true,
    count: texts.length,
    texts,
    base,
    stale: [],
    created_at: 1700000000,
    entry: `${lang}.srt`,
  };
}

function makeCue(id, start, end, text = 'こんにちは') {
  return {
    id,
    start,
    end,
    text,
  };
}

test('translationsEqual: 相同轨返回 true，文本/base/语种变化返回 false', () => {
  const local = {
    zh: makeTrack('zh', ['你好', '世界'], ['a', 'b']),
    en: makeTrack('en', ['hello', 'world'], ['a', 'b']),
  };
  assert.equal(
    translationsEqual(local, [
      makeTrack('zh', ['你好', '世界'], ['a', 'b']),
      makeTrack('en', ['hello', 'world'], ['a', 'b']),
    ]),
    true,
  );
  assert.equal(
    translationsEqual(local, [
      makeTrack('zh', ['你好！', '世界'], ['a', 'b']),
      makeTrack('en', ['hello', 'world'], ['a', 'b']),
    ]),
    false,
  );
  assert.equal(
    translationsEqual(local, [
      makeTrack('zh', ['你好', '世界'], ['a', 'c']),
      makeTrack('en', ['hello', 'world'], ['a', 'b']),
    ]),
    false,
  );
  assert.equal(
    translationsEqual(local, [makeTrack('zh', ['你好', '世界'], ['a', 'b'])]),
    false,
  );
  assert.equal(
    translationsEqual(local, [
      makeTrack('zh', ['你好', '世界'], ['a', 'b']),
      makeTrack('ko', ['안녕', '세계'], ['a', 'b']),
    ]),
    false,
  );
});

test('summarizeQaState: 三源相加、qaDetached 屏蔽旧听写待核、dismissed 扣减、tone 优先级', () => {
  // 构造一条时长过短（0.1s）触发时间轴物理 QA issue 的字幕
  const cues = [makeCue('c1', 0, 0.1, 'あ')];
  const full = summarizeQaState({
    qaPayload: { counts: { pending: 2 } },
    handoffPending: 3,
    cues,
    videoFps: 30,
  });
  assert.equal(full.qaDetached, false);
  assert.equal(full.qaPending, 2);
  assert.equal(full.handoffPending, 3);
  assert.ok(full.timelineCount >= 1);
  assert.equal(full.totalBadge, 2 + 3 + full.timelineCount);
  assert.equal(full.badgeTone, 'danger');
  assert.equal(
    full.title,
    `质检待核队列（人耳交接 3 · 时间轴 ${full.timelineCount} · 听写补漏 2）`,
  );

  // qaDetached 屏蔽旧听写待核
  const detached = summarizeQaState({
    qaPayload: { detached: true, counts: { pending: 5 } },
    handoffPending: 1,
    cues: [],
  });
  assert.equal(detached.qaDetached, true);
  assert.equal(detached.qaPending, 0);
  assert.equal(detached.totalBadge, 1);
  assert.equal(detached.badgeTone, 'warn');

  // 全部清空时 badgeTone 为 undefined
  const empty = summarizeQaState({
    qaPayload: null,
    reviewSourceKind: 'import',
    handoffPending: 0,
    cues: [makeCue('c1', 0, 2.0, 'ちょうどいい長さ')],
    videoFps: 30,
  });
  assert.equal(empty.qaDetached, true);
  assert.equal(empty.totalBadge, 0);
  assert.equal(empty.badgeTone, undefined);
});

test('summarizeQaState: dismissedTimelineIds 扣减时间轴问题数', () => {
  const cues = [makeCue('c1', 0, 0.1, 'あ')];
  const issues = timelineQaIssues(cues, { fps: 30 });
  assert.ok(issues.length >= 1);
  const before = summarizeQaState({
    qaPayload: null,
    handoffPending: 0,
    cues,
    videoFps: 30,
  });
  assert.equal(before.timelineCount, issues.length);
  const after = summarizeQaState({
    qaPayload: null,
    handoffPending: 0,
    cues,
    videoFps: 30,
    dismissedTimelineIds: new Set(issues.map((it) => it.id)),
  });
  assert.equal(after.timelineCount, 0);
  assert.equal(after.totalBadge, 0);
});

test('summarizeQaState: garbleErrorCount 联动 totalBadge、danger 色调与 title', () => {
  const withGarble = summarizeQaState({
    qaPayload: { counts: { pending: 0 } },
    handoffPending: 1,
    garbleErrorCount: 2,
    cues: [],
    videoFps: 30,
  });
  assert.equal(withGarble.garbleErrors, 2);
  assert.equal(withGarble.mustPending, 3);
  assert.equal(withGarble.totalBadge, 3);
  assert.equal(withGarble.badgeTone, 'danger');
  assert.equal(
    withGarble.title,
    '质检待核队列（乱码 2 · 人耳交接 1 · 时间轴 0 · 听写补漏 0）',
  );

  const noGarble = summarizeQaState({
    qaPayload: { counts: { pending: 0 } },
    handoffPending: 1,
    garbleErrorCount: 0,
    cues: [],
    videoFps: 30,
  });
  assert.equal(noGarble.garbleErrors, 0);
  assert.equal(noGarble.totalBadge, 1);
  assert.equal(noGarble.badgeTone, 'warn');
  assert.equal(
    noGarble.title,
    '质检待核队列（人耳交接 1 · 时间轴 0 · 听写补漏 0）',
  );
});

test('workspaceSync 接入 refreshGarble 静态守卫', () => {
  const dir = path.dirname(fileURLToPath(import.meta.url));
  const syncSrc = fs.readFileSync(
    path.join(dir, '../renderer/src/lib/workspaceSync.svelte.ts'),
    'utf8',
  );
  assert.match(syncSrc, /import\s*\{[^}]*\brefreshGarble\b[^}]*\}\s*from\s*'\.\/garble\.svelte'/);
  assert.match(
    syncSrc,
    /async function syncMediaSwitch[\s\S]*?Promise\.allSettled\(\[[\s\S]*?refreshGarble\(\)/,
  );
  assert.match(
    syncSrc,
    /if\s*\(qaAdvanced\)\s*\{[\s\S]*?refreshGarble\(\)/,
  );
});

test('isQaButtonActive: 停靠与浮窗模式激活态判定', () => {
  assert.equal(
    isQaButtonActive({ floating: true, open: true, inspectorOpen: false, inspectorTab: 'cue', view: 'export' }),
    true,
  );
  assert.equal(
    isQaButtonActive({ floating: true, open: false, inspectorOpen: true, inspectorTab: 'qa', view: 'review' }),
    false,
  );
  assert.equal(
    isQaButtonActive({ floating: false, open: true, inspectorOpen: false, inspectorTab: 'qa', view: 'review' }),
    false,
  );
  assert.equal(
    isQaButtonActive({ floating: false, open: true, inspectorOpen: true, inspectorTab: 'qa', view: 'export' }),
    false,
  );
  assert.equal(
    isQaButtonActive({ floating: false, open: true, inspectorOpen: true, inspectorTab: 'cue', view: 'review' }),
    false,
  );
  assert.equal(
    isQaButtonActive({ floating: false, open: true, inspectorOpen: true, inspectorTab: 'qa', view: 'review' }),
    true,
  );
});

test('jobTargetView & jobActionTitle: 分发不同后台任务跳转视图与提示', () => {
  assert.equal(jobTargetView('export'), 'export');
  assert.equal(jobTargetView('proxy'), 'review');
  assert.equal(jobTargetView('transcribe'), 'transcribe');
  assert.equal(jobTargetView(undefined), 'transcribe');

  assert.equal(jobActionTitle('export', '编码中'), '编码中（点击回到导出页）');
  assert.equal(jobActionTitle('proxy', '压制中'), '压制中（点击回到核对台）');
  assert.equal(jobActionTitle('transcribe'), '后台任务进行中（点击回到转写页）');
});

test('formatDraftStatus: saving / !exists / saved_at===0 / 条数漂移兜底', () => {
  assert.deepEqual(
    formatDraftStatus({ saving: true, exists: true, saved_at: 0, count: 10, path: '' }, 10),
    {
      label: '正在自动保存…',
      title: '正在自动保存工作区…',
      pending: false,
    },
  );
  assert.equal(
    formatDraftStatus({ saving: false, exists: false, saved_at: 0, count: 0, path: '' }, 5).label,
    '等待自动保存',
  );
  assert.equal(
    formatDraftStatus({ saving: false, exists: false, saved_at: 0, count: 0, path: '' }, 5).pending,
    true,
  );

  // saved_at === 0 绝不渲染成 08:00
  const epochZero = formatDraftStatus(
    { saving: false, exists: true, saved_at: 0, count: 12, path: '/tmp/a.srt' },
    12,
  );
  assert.equal(epochZero.label, '已自动保存 · 12 条');
  assert.equal(epochZero.pending, false);

  // 条数漂移
  const drifted = formatDraftStatus(
    { saving: false, exists: true, saved_at: 0, count: 10, path: '/tmp/a.srt' },
    12,
  );
  assert.equal(drifted.label, '已自动保存 · 10 条（当前 12 条）');
  assert.equal(drifted.pending, true);
  assert.ok(drifted.title.includes('12'));
});

test('workspaceSync & handoff: qaAdvanced/换片接入 refreshHandoff，且并发重入补拉不丢更新', () => {
  const dir = path.dirname(fileURLToPath(import.meta.url));
  const syncSrc = fs.readFileSync(
    path.join(dir, '../renderer/src/lib/workspaceSync.svelte.ts'),
    'utf8',
  );
  const handoffSrc = fs.readFileSync(
    path.join(dir, '../renderer/src/lib/handoff.svelte.ts'),
    'utf8',
  );
  assert.match(syncSrc, /import\s*\{[^}]*\brefreshHandoff\b[^}]*\}\s*from\s*'\.\/handoff\.svelte'/);
  assert.match(
    syncSrc,
    /async function syncMediaSwitch[\s\S]*?Promise\.allSettled\(\[[\s\S]*?refreshHandoff\(\)/,
    'syncMediaSwitch 必须并行刷新 refreshHandoff()',
  );
  assert.match(
    syncSrc,
    /if\s*\(qaAdvanced\)\s*\{[\s\S]*?refreshHandoff\(\)/,
    'qaAdvanced 分支必须刷新 refreshHandoff()',
  );
  assert.match(handoffSrc, /let\s+queued\s*=\s*false/);
  assert.match(
    handoffSrc,
    /if\s*\(inflight\)\s*\{[\s\S]*?queued\s*=\s*true;[\s\S]*?return;/,
    'refreshHandoff 并发重入必须置 queued = true 而非静默丢弃',
  );
});

test('Agent 驾驶舱常驻、切工程防串片与历史面板分工静态守卫', () => {
  const dir = path.dirname(fileURLToPath(import.meta.url));
  const syncSrc = fs.readFileSync(
    path.join(dir, '../renderer/src/lib/workspaceSync.svelte.ts'),
    'utf8',
  );
  const drawerSrc = fs.readFileSync(
    path.join(dir, '../renderer/src/components/AgentMonitorDrawer.svelte'),
    'utf8',
  );
  const statusSrc = fs.readFileSync(
    path.join(dir, '../renderer/src/components/StatusBar.svelte'),
    'utf8',
  );

  assert.match(syncSrc, /registerProjectHydrateHook\(/);
  assert.match(syncSrc, /pollEpoch/);
  assert.match(syncSrc, /if\s*\(\s*epoch\s*!==\s*pollEpoch\s*\)\s*return;/);

  assert.doesNotMatch(drawerSrc, /openHistoryPanel/);
  assert.doesNotMatch(drawerSrc, /查看全部历史/);
  assert.doesNotMatch(drawerSrc, /rollbackAgentEntry/);
  assert.doesNotMatch(drawerSrc, /label:\s*'扫漏'|label:\s*'补漏'/);
  assert.match(drawerSrc, /openQaPanel/);
  assert.match(drawerSrc, /normalizePipelineStage/);
  assert.match(drawerSrc, /isLocalModelTimelineEntry/);

  assert.match(statusSrc, /const\s+showAgentCapsule\s*=\s*\$derived\(\s*app\.connected\s*\)/);
});
