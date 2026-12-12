/**
 * 唯一分批引擎（`lib/aiChunkPlan.ts`）。
 *
 * 这些用例钉的是 2026-12-11 那次死锁事故的四条根因：
 * 1. 改「每批条数」把处理范围截断成 `1–chunkSize`（**永远不许**）；
 * 2. 单源没有第二版就完全不能分批（隐式门禁，已取消）；
 * 3. 切点按视频时长均分，导致「第 1 批 18 条、第 3 批 290 条」；
 * 4. 已应用的前缀在重切时被清空（`replanRemaining` 必须保住）。
 */

import assert from 'node:assert/strict';
import test from 'node:test';

import {
  DEFAULT_CHUNK_SIZE,
  MAX_CHUNK_SIZE,
  MIN_CHUNK_SIZE,
  buildChunkPlan,
  chunkLabel,
  chunkPlanInSync,
  chunkRange,
  chunkStatus,
  clampChunkSize,
  countChars,
  countCuesInWindow,
  nextTodoChunk,
  replanRemaining,
  sameChunkPlan,
  shouldRecommendChunking,
} from '../renderer/src/lib/aiChunkPlan.ts';

/** 造 n 条等距字幕：每条 1.5s、间隔 0.5s。 */
function cues(n) {
  return Array.from({ length: n }, (_, i) => ({
    start: i * 2,
    end: i * 2 + 1.5,
    text: 'あ'.repeat(10),
  }));
}

/** 批次必须严格覆盖 scope：不重叠、不漏句。 */
function assertCoverage(plan) {
  assert.ok(plan.chunks.length > 0, '至少要有一批');
  assert.equal(plan.chunks[0].from, plan.scopeFrom, '首批必须从 scope 起点开始');
  assert.equal(plan.chunks.at(-1).to, plan.scopeTo, '末批必须覆盖到 scope 终点（不许截断）');
  for (let i = 1; i < plan.chunks.length; i += 1) {
    assert.equal(
      plan.chunks[i].from,
      plan.chunks[i - 1].to + 1,
      `第 ${i + 1} 批必须紧接第 ${i} 批，零重叠零漏句`,
    );
  }
  plan.chunks.forEach((chunk, i) => {
    assert.equal(chunk.index, i + 1);
    assert.equal(chunk.count, chunk.to - chunk.from + 1);
  });
}

test('432 条默认 150 条一批 → 3 批，全覆盖', () => {
  const list = cues(432);
  const plan = buildChunkPlan(list, [], { from: 1, to: 432 }, 150);
  assert.equal(plan.chunks.length, 3);
  assertCoverage(plan);
  assert.equal(plan.chunks.reduce((n, c) => n + c.count, 0), 432);
});

test('改每批 220 条只重切批次，绝不把范围截断成 1–220', () => {
  const list = cues(432);
  const plan = buildChunkPlan(list, [], { from: 1, to: 432 }, 220);
  assert.equal(plan.chunks.length, 2, '432 条按 220 切就是 2 批');
  assertCoverage(plan);
  assert.equal(plan.chunks.at(-1).to, 432, '末批必须到 432，不能停在 220');
  assert.equal(plan.scopeTo, 432, 'scope 本身不能被改写');
  assert.ok(plan.chunks[0].count <= 240 && plan.chunks[0].count >= 180);
});

test('单源（没有第二版）也能自由分批', () => {
  const list = cues(432);
  const plan = buildChunkPlan(list, [], { from: 1, to: 432 }, 150);
  assert.equal(plan.enabled, true);
  assert.equal(plan.chunks.length, 3);
  assertCoverage(plan);
});

test('条数不足一批时退化成 1 批，而不是勾不上的空计划', () => {
  const list = cues(80);
  const plan = buildChunkPlan(list, [], { from: 1, to: 80 }, 150);
  assert.equal(plan.chunks.length, 1);
  assert.equal(plan.chunks[0].from, 1);
  assert.equal(plan.chunks[0].to, 80);
  assert.equal(plan.chunks[0].count, 80);
});

test('章节 Scope 内分批严格落在 180–390 内', () => {
  const list = cues(432);
  const plan = buildChunkPlan(list, [], { from: 180, to: 390 }, 80);
  assert.ok(plan.chunks.length >= 2);
  assertCoverage(plan);
  assert.equal(plan.scopeFrom, 180);
  assert.equal(plan.scopeTo, 390);
  for (const chunk of plan.chunks) {
    assert.ok(chunk.from >= 180, `第 ${chunk.index} 批越界到 ${chunk.from}`);
    assert.ok(chunk.to <= 390, `第 ${chunk.index} 批越界到 ${chunk.to}`);
  }
});

test('切点吸附到静音间隙最大处，而不是按条数机械均分', () => {
  // 300 条：第 160 条之后插一个 12 秒的大空档（换场）。
  // 理想切点是 151，容差 ±20 覆盖到 161 —— 大空档落在容差内时必须被吸过去。
  const list = [];
  for (let i = 0; i < 300; i += 1) {
    const start = i < 160 ? i * 2 : 160 * 2 + 12 + (i - 160) * 2;
    list.push({ start, end: start + 1.5 });
  }
  const plan = buildChunkPlan(list, [], { from: 1, to: 300 }, 150);
  const first = plan.chunks[0];
  assert.equal(
    first.to,
    160,
    `第一批应切在大空档前（第 160 条），实际切在 ${first.to}`,
  );
  assertCoverage(plan);
});

test('尾部小尾巴并入末批（160 条按 150 切仍是 1 批）', () => {
  const plan = buildChunkPlan(cues(160), [], { from: 1, to: 160 }, 150);
  assert.equal(plan.chunks.length, 1);
  assert.equal(plan.chunks[0].count, 160);
});

test('关闭分批 = 整段 1 批覆盖整个 Scope', () => {
  const plan = buildChunkPlan(cues(432), [], { from: 1, to: 432 }, 150, false);
  assert.equal(plan.enabled, false);
  assert.equal(plan.chunks.length, 1);
  assert.equal(plan.chunks[0].from, 1);
  assert.equal(plan.chunks[0].to, 432);
});

test('已应用第 1 批后改条数：前缀保留，只重切尾部', () => {
  const list = cues(432);
  const plan = buildChunkPlan(list, [], { from: 1, to: 432 }, 220);
  assert.equal(plan.chunks.length, 2);
  const firstId = plan.chunks[0].id;
  const next = replanRemaining(plan, (id) => id === firstId, list, [], 100);
  assert.equal(next.chunks[0].id, firstId, '已应用批次的 id 必须原样保留');
  assert.deepEqual(chunkRange(next.chunks[0]), chunkRange(plan.chunks[0]), '已应用批次边界不许变');
  assert.equal(next.chunkSize, 100);
  assertCoverage(next);
  assert.ok(next.chunks.length > 2, '尾部按 100 条重切后批次应该更多');
});

test('一批都没应用时 replanRemaining 等于整份重切', () => {
  const list = cues(432);
  const plan = buildChunkPlan(list, [], { from: 1, to: 432 }, 150);
  const next = replanRemaining(plan, () => false, list, [], 220);
  assert.equal(next.chunks.length, 2);
  assertCoverage(next);
});

test('全部批次已应用时 replanRemaining 不再造新批', () => {
  const list = cues(432);
  const plan = buildChunkPlan(list, [], { from: 1, to: 432 }, 220);
  const next = replanRemaining(plan, () => true, list, [], 100);
  assert.equal(next.chunks.length, plan.chunks.length);
  assertCoverage(next);
});

test('Q3 默认分批阈值：单源 > 250 / 双源 > 400 / 字符 > 6 万', () => {
  assert.equal(shouldRecommendChunking({ scopeCount: 250, dual: false }), false);
  assert.equal(shouldRecommendChunking({ scopeCount: 251, dual: false }), true);
  assert.equal(shouldRecommendChunking({ scopeCount: 300, dual: true, dualCount: 100 }), false);
  assert.equal(shouldRecommendChunking({ scopeCount: 300, dual: true, dualCount: 101 }), true);
  assert.equal(shouldRecommendChunking({ scopeCount: 40, dual: false, chars: 60_001 }), true);
  assert.equal(shouldRecommendChunking({ scopeCount: 0, dual: false }), false);
});

test('clampChunkSize 夹在 20–2000，非法值回落默认', () => {
  assert.equal(clampChunkSize(0), DEFAULT_CHUNK_SIZE);
  assert.equal(clampChunkSize(-5), DEFAULT_CHUNK_SIZE);
  assert.equal(clampChunkSize(Number.NaN), DEFAULT_CHUNK_SIZE);
  assert.equal(clampChunkSize(1), MIN_CHUNK_SIZE);
  assert.equal(clampChunkSize(99_999), MAX_CHUNK_SIZE);
  assert.equal(clampChunkSize(220), 220);
});

test('countChars / countCuesInWindow 只算 Scope 内的量', () => {
  const list = cues(10); // 每条 10 个字符
  assert.equal(countChars(list), 100);
  assert.equal(countChars(list, { from: 1, to: 5 }), 50);
  assert.equal(countCuesInWindow(list, 0, 5), 3); // 0–1.5 / 2–3.5 / 4–5.5 与 [0,5) 有重叠
});

test('chunkStatus 优先级：applied > draft > copied > todo', () => {
  const state = {
    applied: { '1': true },
    draft: { '1': true, '151': true },
    copied: { '151': true, '301': true },
  };
  assert.equal(chunkStatus('1', state), 'applied');
  assert.equal(chunkStatus('151', state), 'draft');
  assert.equal(chunkStatus('301', state), 'copied');
  assert.equal(chunkStatus('451', state), 'todo');
});

test('nextTodoChunk 跳过已应用批，全完成返回 0', () => {
  const list = cues(432);
  const plan = buildChunkPlan(list, [], { from: 1, to: 432 }, 150);
  assert.equal(nextTodoChunk(plan, () => false), 1);
  assert.equal(nextTodoChunk(plan, (id) => id === plan.chunks[0].id), 2);
  assert.equal(nextTodoChunk(plan, () => true), 0);
});

test('sameChunkPlan 只比边界与开关，不比时间', () => {
  const a = buildChunkPlan(cues(300), [], { from: 1, to: 300 }, 150);
  const b = buildChunkPlan(cues(300), [], { from: 1, to: 300 }, 150);
  assert.equal(sameChunkPlan(a, b), true);
  const c = buildChunkPlan(cues(300), [], { from: 1, to: 300 }, 100);
  assert.equal(sameChunkPlan(a, c), false);
});

test('chunkLabel 给出批号 / 时间窗 / 条数', () => {
  const plan = buildChunkPlan(cues(432), [], { from: 1, to: 432 }, 220);
  const fmt = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;
  const label = chunkLabel(plan.chunks[0], plan.chunks.length, fmt);
  assert.match(label, /^第 1\/2 批 · \d+:\d{2}–\d+:\d{2} · \d+ 条$/);
});

test('空字幕不炸：返回空计划', () => {
  const plan = buildChunkPlan([], [], { from: 1, to: 1 }, 150);
  assert.equal(plan.chunks.length, 0);
  assert.equal(plan.scopeFrom, 0);
});

/**
 * 2026-12-12（内存生命周期 P2）：`ensureAiChunkPlan()` 的空范围判定。
 *
 * 没有字幕时 `clipSpan()` 给 `{from: 1, to: 0}`，而 `buildChunkPlan()` 对空范围返回
 * `EMPTY_CHUNK_PLAN`（`scopeFrom: 0`）——两者永远不等。旧判定因此恒为「需要重建」，
 * 每次重建都写回 `ai.chunkPlan`，而调用方的 `$effect` 读的正是这个字段：
 * 切到「AI 润色 / 导出 / 词库 / 风格」就无限自激（现场 170% CPU / 25 MB 日志）。
 * 空范围必须直接判「一致」——这是循环的终止条件。
 */
test('空范围永远判定为一致（死循环终止条件）', () => {
  assert.equal(
    chunkPlanInSync({
      span: { from: 1, to: 0, count: 0 },
      plan: { enabled: false, chunkSize: 150, scopeFrom: 0, scopeTo: 0, chunks: [] },
      planCueCount: 0,
      cueCount: 0,
      chunkOn: false,
    }),
    true,
  );
});

test('条数 / 范围 / 开关任一不符就要重建', () => {
  const plan = { enabled: false, chunkSize: 150, scopeFrom: 1, scopeTo: 40, chunks: [] };
  const base = { span: { from: 1, to: 40, count: 40 }, plan, planCueCount: 40, cueCount: 40, chunkOn: false };
  assert.equal(chunkPlanInSync(base), true);
  assert.equal(chunkPlanInSync({ ...base, cueCount: 41 }), false, '条数变了');
  assert.equal(chunkPlanInSync({ ...base, span: { from: 1, to: 39, count: 39 } }), false, '范围变了');
  assert.equal(chunkPlanInSync({ ...base, chunkOn: true }), false, '勾了分批但计划没启用');
});
