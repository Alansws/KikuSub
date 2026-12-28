/**
 * 章节覆盖率合并（问题一回归，2026-12-12）。
 *
 * 锁死三件事：
 *   1. 按 id 只换 `coverage`，标题 / 起止时间 / 顺序一律不动（不能把用户正在拖的端点弹回去）；
 *   2. 缺 id、空输入、没有 coverage 的行都不制造新数组（否则面板每秒重渲染）；
 *   3. 内容等价的新对象不触发替换（服务端每次返回的都是新解析的 JSON）。
 */

import assert from 'node:assert/strict';
import test from 'node:test';

import { CoverageGate, coverageEqual, coverageSyncPlan, mergeCoverage } from '../renderer/src/lib/chapterCoverage.ts';

function cov(overrides = {}) {
  return {
    cue_from: 0,
    cue_to: 2,
    cue_count: 3,
    translated_count: 0,
    missing_count: 3,
    stale_count: 0,
    handoff_pending: 0,
    qa_pending: 0,
    ...overrides,
  };
}

function mark(id, start, end, title, coverage) {
  const row = { id, start, end, title };
  if (coverage) row.coverage = coverage;
  return row;
}

test('按 id 合并覆盖率：句数从 0 变 1，其余字段原样保留', () => {
  const marks = [
    mark('ch-a', 2.2, 3.8, '章节一', cov({ cue_count: 0, missing_count: 0, cue_from: null, cue_to: null })),
    mark('ch-b', 4, 6.2, '章节二', cov({ cue_count: 1 })),
  ];
  const next = mergeCoverage(marks, [
    { id: 'ch-a', coverage: cov({ cue_count: 1, missing_count: 1, cue_from: 1, cue_to: 1 }) },
    { id: 'ch-b', coverage: cov({ cue_count: 1 }) },
  ]);

  assert.equal(next.length, 2);
  assert.notEqual(next, marks, '内容变了必须产出新数组');
  assert.equal(next[0].coverage.cue_count, 1);
  assert.equal(next[0].coverage.cue_from, 1);
  // 除 coverage 之外的字段一个字都不许动（尤其是用户正在拖的端点）
  assert.equal(next[0].title, '章节一');
  assert.equal(next[0].start, 2.2);
  assert.equal(next[0].end, 3.8);
  assert.equal(next[1].title, '章节二');
  assert.equal(next[1].coverage.cue_count, 1);
  // 未变化的行保持同一个对象引用，避免无意义重渲染
  assert.equal(next[1], marks[1]);
});

test('覆盖率内容等价时不产出新数组', () => {
  const marks = [mark('ch-a', 0, 2, '章节一', cov())];
  const same = mergeCoverage(marks, [{ id: 'ch-a', coverage: cov() }]);
  assert.equal(same, marks);
});

test('本地缺 coverage、服务端有：补上', () => {
  const marks = [mark('ch-a', 0, 2, '章节一')];
  const next = mergeCoverage(marks, [{ id: 'ch-a', coverage: cov({ cue_count: 2 }) }]);
  assert.notEqual(next, marks);
  assert.equal(next[0].coverage.cue_count, 2);
  assert.equal(next[0].title, '章节一');
});

test('服务端缺 coverage 或 id 对不上：原样返回', () => {
  const marks = [mark('ch-a', 0, 2, '章节一', cov())];
  assert.equal(mergeCoverage(marks, [{ id: 'ch-a' }]), marks);
  assert.equal(mergeCoverage(marks, [{ id: 'ch-x', coverage: cov({ cue_count: 9 }) }]), marks);
  assert.equal(mergeCoverage(marks, []), marks);
  assert.equal(mergeCoverage(marks, null), marks);
  assert.equal(mergeCoverage(marks, undefined), marks);
});

test('空本地列表不炸，也不产出新数组', () => {
  const empty = [];
  assert.equal(mergeCoverage(empty, [{ id: 'ch-a', coverage: cov() }]), empty);
  assert.deepEqual(mergeCoverage([], []), []);
});

test('多语言译文轨变化也算内容变化', () => {
  const marks = [
    mark('ch-a', 0, 2, '章节一', cov({ translations: { 'zh-Hans': { translated: 0, missing: 3, stale: 0 } } })),
  ];
  const next = mergeCoverage(marks, [
    {
      id: 'ch-a',
      coverage: cov({ translations: { 'zh-Hans': { translated: 3, missing: 0, stale: 0 } } }),
    },
  ]);
  assert.notEqual(next, marks);
  assert.equal(next[0].coverage.translations['zh-Hans'].translated, 3);
});

test('coverageEqual：字段、译文键、undefined 三路都要判对', () => {
  assert.equal(coverageEqual(undefined, undefined), true);
  assert.equal(coverageEqual(undefined, cov()), false);
  assert.equal(coverageEqual(cov(), undefined), false);
  assert.equal(coverageEqual(cov(), cov()), true);
  assert.equal(coverageEqual(cov(), cov({ qa_pending: 1 })), false);
  assert.equal(coverageEqual(cov(), cov({ cue_from: null })), false);
  // 译文轨多一个语言 → 不等
  assert.equal(
    coverageEqual(cov({ translations: { 'zh-Hans': { translated: 1, missing: 0, stale: 0 } } }), cov()),
    false,
  );
  // 同一语言但数字不同 → 不等
  assert.equal(
    coverageEqual(
      cov({ translations: { 'zh-Hans': { translated: 1, missing: 2, stale: 0 } } }),
      cov({ translations: { 'zh-Hans': { translated: 1, missing: 0, stale: 0 } } }),
    ),
    false,
  );
});

// ── 覆盖率刷新计划（C1-fix：编辑态假阳性「外部已更新」回归） ──────────────────
//
// 背景：用户自己在文本框里改一句字幕、跳到下一句时，服务端 `cues_rev` 同样会涨。
// 老实现只看「编辑态 + cues 推进」就把 chapters 记进 deferredDomains 并点亮
// 「外部已更新 · 刷新」，可 `syncCuesIfChanged()` 的 sameContent 比对已经认定
// 「服务端和本地一致」——那是用户自己的改动。下面这几条把这个结论钉死。

function plan(overrides = {}) {
  return coverageSyncPlan({
    cuesAdvanced: false,
    translationsAdvanced: false,
    qaAdvanced: false,
    chaptersAdvanced: false,
    editing: false,
    cuesOutcome: 'unchanged',
    ...overrides,
  });
}

test('用户在编辑态改字幕（内容与本地一致）：只刷新覆盖率，绝不推迟/弹提示', () => {
  assert.equal(
    plan({ cuesAdvanced: true, editing: true, cuesOutcome: 'unchanged' }),
    'refresh',
    '自己的改动不能变成「外部已更新 · 刷新」',
  );
});

test('外部改字幕且用户正在打字：覆盖率跟着字幕一起推迟', () => {
  assert.equal(plan({ cuesAdvanced: true, editing: true, cuesOutcome: 'deferred' }), 'defer');
});

test('外部改字幕但用户没在编辑：立即刷新覆盖率', () => {
  assert.equal(plan({ cuesAdvanced: true, cuesOutcome: 'applied' }), 'refresh');
});

test('译文在编辑态推进：未传 translationsOutcome 时按编辑态推迟，显式传入时按实际结论', () => {
  assert.equal(plan({ translationsAdvanced: true, editing: true }), 'defer');
  assert.equal(plan({ translationsAdvanced: true, editing: false }), 'refresh');
  assert.equal(
    plan({ translationsAdvanced: true, editing: true, translationsOutcome: 'unchanged' }),
    'refresh',
  );
  assert.equal(
    plan({ translationsAdvanced: true, editing: true, translationsOutcome: 'deferred' }),
    'defer',
  );
  assert.equal(
    plan({ translationsAdvanced: true, editing: false, translationsOutcome: 'applied' }),
    'refresh',
  );
});

test('质检推进也算覆盖率脏，且不受编辑态影响', () => {
  assert.equal(plan({ qaAdvanced: true, editing: true }), 'refresh');
});

test('章节修订号同时推进：整表刷新已含覆盖率，不重复请求', () => {
  assert.equal(plan({ cuesAdvanced: true, chaptersAdvanced: true, cuesOutcome: 'applied' }), 'skip');
  assert.equal(plan({ qaAdvanced: true, chaptersAdvanced: true }), 'skip');
});

test('什么都没推进：跳过', () => {
  assert.equal(plan(), 'skip');
});

// ── 覆盖率刷新闸门（T1-fix：loading/saving 期间刷新被丢弃，2026-12-14） ─────────
//
// 背景：`refreshChapterCoverage()` 老实现是「`loading` / `saving` 就 `return`」。
// 这一丢是永久的——`workspaceSync` 已把版本号记进 `seenRevs`，下一轮不会再触发，
// 于是「刚建好章节 → 立刻写入字幕」这条最常见的路径上，徽标永远停在「0 句」。
// 下面几条把「排队 → 忙完补一次」的状态机钉死。

test('闸门空闲：请求立刻放行，不留脏标记', () => {
  const gate = new CoverageGate();
  assert.equal(gate.request(false), 'run');
  assert.equal(gate.dirty, false);
  assert.equal(gate.release(), 'idle', '没攒过请求就不该补刷');
});

test('闸门忙：请求排队，不会丢', () => {
  const gate = new CoverageGate();
  assert.equal(gate.request(true), 'queued');
  assert.equal(gate.dirty, true);
  // 忙期间再来几次也只攒一个标记（不会排成 N 次补刷）
  assert.equal(gate.request(true), 'queued');
  assert.equal(gate.dirty, true);
});

test('忙完补一次：release 返回 run，且只补一次', () => {
  const gate = new CoverageGate();
  gate.request(true);
  assert.equal(gate.release(), 'run');
  assert.equal(gate.dirty, false);
  assert.equal(gate.release(), 'idle', '补过一次就必须清零，否则会无限补刷');
});

test('「建章 → 立刻写字幕」完整时序：0 句徽标最终会被刷新', () => {
  const gate = new CoverageGate();
  // 1) 建章提交开始（saving = true），字幕随之推进触发刷新 → 被挡下排队
  let saving = true;
  assert.equal(gate.request(saving), 'queued');
  // 2) 保存请求返回，finally 里 saving = false 再 release
  saving = false;
  assert.equal(gate.release(), 'run');
  // 3) 补刷那一次请求在空闲态发出，正常放行
  assert.equal(gate.request(saving), 'run');
});

test('release 之后又撞上忙：重新排队而不是沿用旧标记', () => {
  const gate = new CoverageGate();
  gate.request(true);
  assert.equal(gate.release(), 'run');
  // 补刷那一轮又撞上整表加载（例如 `forPath` 不匹配触发的 loadChapters）
  assert.equal(gate.request(true), 'queued');
  assert.equal(gate.release(), 'run', '新一轮的请求必须还能补发');
  assert.equal(gate.release(), 'idle');
});

test('reset（换片）：上一部片攒的请求不刷到新片上', () => {
  const gate = new CoverageGate();
  gate.request(true);
  gate.reset();
  assert.equal(gate.dirty, false);
  assert.equal(gate.release(), 'idle');
});

test('cuesOutcome 或 translationsOutcome 为 stale 时跳过刷新与推迟', () => {
  assert.equal(
    coverageSyncPlan({
      cuesAdvanced: true,
      translationsAdvanced: false,
      qaAdvanced: false,
      chaptersAdvanced: false,
      editing: false,
      cuesOutcome: 'stale',
    }),
    'skip',
  );
  assert.equal(
    coverageSyncPlan({
      cuesAdvanced: false,
      translationsAdvanced: true,
      qaAdvanced: false,
      chaptersAdvanced: false,
      editing: true,
      cuesOutcome: 'unchanged',
      translationsOutcome: 'stale',
    }),
    'skip',
  );
});
