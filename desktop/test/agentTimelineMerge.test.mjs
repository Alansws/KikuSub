import assert from 'node:assert/strict';
import test from 'node:test';

import {
  effectiveTimelineEntries,
  hasActivePipelineStage,
  isLocalModelTimelineEntry,
  mergeAgentTimeline,
  mergeGlobalAgentFeed,
  normalizePipelineStage,
  stageForRunningTask,
} from '../renderer/src/lib/workspaceSyncHelpers.ts';

function row(id, overrides = {}) {
  return {
    id,
    at: 1700000000 + id,
    category: 'edit',
    stage: 'translate',
    label: `修改第 ${id} 条文本`,
    delta: '',
    focus_index: id - 1,
    focus_time: id * 1.5,
    ...overrides,
  };
}

test('mergeAgentTimeline: 空输入或完全一致的快照返回原数组引用', () => {
  const base = [row(1), row(2), row(3)];
  assert.strictEqual(mergeAgentTimeline(base, undefined, 80), base);
  assert.strictEqual(mergeAgentTimeline(base, [], 80), base);

  const duplicate = [row(3), row(1), row(2)];
  assert.strictEqual(mergeAgentTimeline(base, duplicate, 80), base);
});

test('mergeAgentTimeline: 新增条目按 id 升序合并并在超限时截断旧条目', () => {
  const base = [row(1), row(2)];
  const next = mergeAgentTimeline(base, [row(4), row(3)], 3);
  assert.notStrictEqual(next, base);
  assert.deepEqual(
    next.map((item) => item.id),
    [2, 3, 4],
  );
});

test('mergeAgentTimeline: 同 id 条目字段变化时返回新数组', () => {
  const base = [row(1), row(2)];
  const next = mergeAgentTimeline(base, [row(2, { label: '更新后文案', delta: '+1' })], 80);
  assert.notStrictEqual(next, base);
  assert.equal(next[1].label, '更新后文案');
  assert.equal(next[1].delta, '+1');
});

test('mergeAgentTimeline: undone / can_rollback / history_seq / milestone_id 变化时触发刷新', () => {
  const base = [row(1, { history_seq: 10, pre_history_seq: 9, milestone_id: 'ms_1', undone: false, can_rollback: true })];
  const flipped = mergeAgentTimeline(
    base,
    [row(1, { history_seq: 10, pre_history_seq: 9, milestone_id: 'ms_1', undone: true, can_rollback: false })],
    80,
  );
  assert.notStrictEqual(flipped, base);
  assert.equal(flipped[0].undone, true);
  assert.equal(flipped[0].can_rollback, false);
});

test('effectiveTimelineEntries 与 hasActivePipelineStage 纯函数判定', () => {
  const entries = [
    row(1, { category: 'checkpoint', stage: '' }),
    row(2, { category: 'edit', stage: '' }),
  ];
  assert.equal(effectiveTimelineEntries(entries).length, 1);
  assert.equal(hasActivePipelineStage(entries, null), false);
  assert.equal(hasActivePipelineStage(entries, { kind: 'proxy' }), false);
  assert.equal(hasActivePipelineStage(entries, { kind: 'local_polish' }), true);
  assert.equal(hasActivePipelineStage([row(3, { stage: 'review' })], null), true);
  assert.equal(hasActivePipelineStage([row(4, { stage: 'qa' })], null), true);
  assert.equal(hasActivePipelineStage([row(5, { stage: 'retry' })], null), true);
  assert.equal(hasActivePipelineStage([row(6, { stage: 'translate' })], null), true);
});

test('normalizePipelineStage / stageForRunningTask / isLocalModelTimelineEntry 兼容映射', () => {
  assert.equal(normalizePipelineStage('transcribe'), 'transcribe');
  assert.equal(normalizePipelineStage('script_align'), 'transcribe');
  assert.equal(normalizePipelineStage('review'), 'review');
  assert.equal(normalizePipelineStage('polish'), 'review');
  assert.equal(normalizePipelineStage('retry'), 'review');
  assert.equal(normalizePipelineStage('structure'), 'review');
  assert.equal(normalizePipelineStage('translate'), 'translate');
  assert.equal(normalizePipelineStage('qa'), 'qa');
  assert.equal(normalizePipelineStage('scan'), 'qa');
  assert.equal(normalizePipelineStage('export'), 'export');
  assert.equal(normalizePipelineStage('unknown'), '');
  assert.equal(normalizePipelineStage(''), '');

  assert.equal(stageForRunningTask('local_structure'), 'review');
  assert.equal(stageForRunningTask('local_polish'), 'review');
  assert.equal(stageForRunningTask('local_translate'), 'translate');
  assert.equal(stageForRunningTask('local_anomaly_scan'), 'qa');
  assert.equal(stageForRunningTask('export'), 'export');
  assert.equal(stageForRunningTask('proxy'), '');
  assert.equal(stageForRunningTask(null), '');

  assert.equal(isLocalModelTimelineEntry({ label: '本地短批润色第 1/3 批' }), true);
  assert.equal(isLocalModelTimelineEntry({ label: '视觉提取画面文字（12 帧）' }), true);
  assert.equal(isLocalModelTimelineEntry({ label: '视觉探测完成' }), true);
  assert.equal(isLocalModelTimelineEntry({ label: '应用 AI 提案（润色）' }), false);
  assert.equal(isLocalModelTimelineEntry({ label: '局部应用译文' }), false);
});

test('mergeGlobalAgentFeed: 权威快照去重、确定性排序、同引用复用与清理幽灵条目', () => {
  const a1 = row(1, { at: 100, project_id: 'prj_a', media_name: 'ep01.mp4', media_path: '/a.mp4' });
  const b1 = row(1, { at: 100, project_id: 'prj_b', media_name: 'ep02.mp4', media_path: '/b.mp4' });
  const a2 = row(2, { at: 90, project_id: 'prj_a', media_name: 'ep01.mp4', media_path: '/a.mp4' });

  const merged = mergeGlobalAgentFeed([], [b1, a1, a2], 100);
  assert.equal(merged.length, 3);
  assert.deepEqual(
    merged.map((e) => `${e.project_id}:${e.id}`),
    ['prj_a:2', 'prj_a:1', 'prj_b:1'],
  );

  // 完全一致的快照返回原引用
  assert.strictEqual(mergeGlobalAgentFeed(merged, [a1, b1, a2], 100), merged);

  // 超限截断保留最新
  const capped = mergeGlobalAgentFeed(merged, [a2, a1, b1], 2);
  assert.deepEqual(
    capped.map((e) => `${e.project_id}:${e.id}`),
    ['prj_a:1', 'prj_b:1'],
  );

  // 后端不再返回 prj_b 时不会残留幽灵条目
  const afterPurge = mergeGlobalAgentFeed(merged, [a2, a1], 100);
  assert.deepEqual(
    afterPurge.map((e) => `${e.project_id}:${e.id}`),
    ['prj_a:2', 'prj_a:1'],
  );
  assert.deepEqual(mergeGlobalAgentFeed(merged, [], 100), []);
});
