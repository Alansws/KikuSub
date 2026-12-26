import assert from 'node:assert/strict';
import test from 'node:test';

import { buildChunkPlan } from '../renderer/src/lib/aiChunkPlan.ts';
import {
  appliedChunkCount,
  createLifecycle,
  expectedLifecycleTotal,
  lifecycleContextKey,
  lifecycleFreezeKey,
  liveRangeFor,
  markOneToOneApplied,
  markReshapeApplied,
  reconcileLifecycle,
  replanLifecycleSize,
  restoreLifecycleSnapshot,
} from '../renderer/src/lib/aiPlanLifecycle.ts';

function cues(count) {
  const out = [];
  for (let i = 0; i < count; i += 1) {
    out.push({ start: i * 3, end: i * 3 + 2, text: `句${i + 1}` });
  }
  return out;
}

let seq = 1;
const nextId = () => seq++;

test('跨上下文 key 严格隔离：润色与不同语种翻译互不串台', () => {
  assert.equal(lifecycleContextKey('polish'), 'polish');
  assert.equal(lifecycleContextKey('translate', 'zh-Hans'), 'translate:zh-Hans');
  assert.equal(lifecycleContextKey('translate', 'en'), 'translate:en');
  assert.notEqual(
    lifecycleFreezeKey({ mediaId: 'm1', contextKey: lifecycleContextKey('polish'), hasCues: true }),
    lifecycleFreezeKey({ mediaId: 'm1', contextKey: lifecycleContextKey('translate', 'zh-Hans'), hasCues: true }),
  );
  assert.notEqual(
    lifecycleFreezeKey({ mediaId: 'm1', contextKey: lifecycleContextKey('translate', 'zh-Hans'), hasCues: true }),
    lifecycleFreezeKey({ mediaId: 'm1', contextKey: lifecycleContextKey('translate', 'en'), hasCues: true }),
  );
});

test('P2-6：1:1 车道仅改字（条数不变）不误标 stale，结构改动（条数变）标 stale 且不清空进度', () => {
  const list = cues(400);
  const scope = { from: 1, to: 400 };
  const plan = buildChunkPlan(list, [], scope, 150, true);
  let lc = createLifecycle({
    planId: nextId(),
    key: lifecycleFreezeKey({ mediaId: 'm1', contextKey: 'polish', hasCues: true }),
    lane: 'polish',
    scope,
    plan,
    total: 400,
    revision: 10,
  });
  lc = markOneToOneApplied(lc, plan.chunks[0].id, { from: plan.chunks[0].from, to: plan.chunks[0].to }, 11, 1000);
  assert.equal(appliedChunkCount(lc), 1);

  // 仅改字：条数仍为 400
  const textOnly = reconcileLifecycle({
    lifecycle: lc,
    key: lc.key,
    scope,
    total: 400,
    revision: 12,
    cuesA: list,
    chunkSize: 150,
    chunkEnabled: true,
    nextPlanId: nextId,
  });
  assert.equal(textOnly.event, 'updated-rev');
  assert.equal(textOnly.lifecycle.stale, false);
  assert.equal(textOnly.lifecycle.expectedRevision, 12);
  assert.equal(appliedChunkCount(textOnly.lifecycle), 1);

  // 核对台删 1 条：条数 400 → 399，触发 stale 并保留已应用计数与快照
  const list399 = cues(399);
  const structural = reconcileLifecycle({
    lifecycle: textOnly.lifecycle,
    key: lc.key,
    scope: { from: 1, to: 399 },
    total: 399,
    revision: 13,
    cuesA: list399,
    chunkSize: 150,
    chunkEnabled: true,
    nextPlanId: nextId,
  });
  assert.equal(structural.event, 'stale');
  assert.equal(structural.lifecycle.stale, true);
  assert.equal(appliedChunkCount(structural.lifecycle), 1);
  assert.equal(structural.lifecycle.history.length, 1);

  // 若用户又 ⌘Z 回到 400 条，快照可完整恢复
  const restored = restoreLifecycleSnapshot(structural.lifecycle, 400, 14);
  assert.ok(restored);
  assert.equal(restored.stale, false);
  assert.equal(appliedChunkCount(restored), 1);
});

test('⌘Z 撤回润色应用：自动退勾且不触发 stale', () => {
  const list = cues(400);
  const scope = { from: 1, to: 400 };
  const plan = buildChunkPlan(list, [], scope, 150, true);
  let lc = createLifecycle({
    planId: nextId(),
    key: lifecycleFreezeKey({ mediaId: 'm1', contextKey: 'polish', hasCues: true }),
    lane: 'polish',
    scope,
    plan,
    total: 400,
    revision: 5,
  });
  lc = markOneToOneApplied(lc, plan.chunks[0].id, { from: plan.chunks[0].from, to: plan.chunks[0].to }, 6, 2000);
  const res = reconcileLifecycle({
    lifecycle: lc,
    key: lc.key,
    scope,
    total: 400,
    revision: 7,
    redoLabel: 'AI 润色：应用第 1–150 条（12 处）',
    cuesA: list,
    chunkSize: 150,
    chunkEnabled: true,
    nextPlanId: nextId,
  });
  assert.equal(res.event, 'rewound');
  assert.equal(res.lifecycle.stale, false);
  assert.equal(appliedChunkCount(res.lifecycle), 0);
});

test('重排车道 delta 平移与 liveRangeFor 一致，且改每批条数保留已应用前缀', () => {
  const list = cues(500);
  const scope = { from: 1, to: 500 };
  const plan = buildChunkPlan(list, [], scope, 150, true);
  let lc = createLifecycle({
    planId: nextId(),
    key: lifecycleFreezeKey({ mediaId: 'm1', contextKey: 'reshape', hasCues: true }),
    lane: 'reshape',
    scope,
    plan,
    total: 500,
    revision: 1,
  });
  lc = markReshapeApplied(lc, plan.chunks[0].id, { from: 1, to: 150, replaced: 150, inserted: 120 }, 2, 3000);
  assert.equal(expectedLifecycleTotal(lc), 470);
  const second = plan.chunks[1];
  assert.deepEqual(liveRangeFor(lc, second), { from: second.from - 30, to: second.to - 30 });

  const resized = replanLifecycleSize({
    lifecycle: lc,
    cuesA: list,
    chunkSize: 100,
    nextPlanId: nextId,
  });
  assert.equal(resized.plan.chunks[0].id, plan.chunks[0].id);
  assert.equal(appliedChunkCount(resized), 1);
  assert.equal(resized.plan.scopeTo, 500);
});
