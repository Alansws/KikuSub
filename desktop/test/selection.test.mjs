import assert from 'node:assert/strict';
import test from 'node:test';

import {
  clampCueDrag,
  cueBlockAtX,
  cueDragTimes,
  cueRange,
  keysInRange,
  neighborBounds,
  planCueDrag,
  rangeSelection,
} from '../renderer/src/lib/selection.ts';

function cue(start, end, text = '') {
  return { start, end, text };
}

test('rangeSelection includes both ends and spans full blocks', () => {
  const cues = [cue(10, 12), cue(13, 15), cue(16, 18), cue(19, 21)];
  const range = rangeSelection(cues, 1, 2);
  assert.deepEqual(range.indices, [1, 2]);
  assert.deepEqual(range.keys, ['13:15', '16:18']);
  assert.equal(range.start, 13);
  assert.equal(range.end, 18);
});

test('rangeSelection works backwards and dedupes bilingual rows', () => {
  // 双语：同一区间的两行算一块；从第 3 行往回选到第 1 行。
  const cues = [cue(1, 2), cue(1, 2), cue(3, 4), cue(3, 4), cue(5, 6)];
  const range = rangeSelection(cues, 3, 0);
  assert.deepEqual(range.indices, [0, 1, 2, 3]);
  assert.deepEqual(range.keys, ['1:2', '3:4']);
  assert.equal(range.start, 1);
  assert.equal(range.end, 4);
});

test('rangeSelection clamps to the cue table', () => {
  const cues = [cue(0, 1), cue(2, 3)];
  assert.deepEqual(rangeSelection(cues, 0, 99).indices, [0, 1]);
  assert.equal(rangeSelection([], 0, 1), null);
});

test('keysInRange reports blocks overlapping the time window', () => {
  const cues = [cue(0, 1), cue(2, 3), cue(4, 5)];
  assert.deepEqual(keysInRange(cues, 0.5, 4.5), ['0:1', '2:3', '4:5']);
  assert.deepEqual(keysInRange(cues, 1.0, 2.0), []);
});

test('cueDragTimes keeps duration when moving a block', () => {
  const drag = { start: 10, end: 12, edge: 'move', anchorT: 11 };
  const moved = cueDragTimes(drag, 14, 100);
  assert.equal(moved.start, 13);
  assert.equal(moved.end, 15);
  // 拖出片头/片尾时整块被夹住，时长不变
  assert.deepEqual(cueDragTimes(drag, -50, 100), { start: 0, end: 2 });
  assert.deepEqual(cueDragTimes(drag, 500, 100), { start: 98, end: 100 });
});

test('cueDragTimes clamps both edges and rounds to milliseconds', () => {
  const base = { start: 10, end: 12, anchorT: 0 };
  const left = cueDragTimes({ ...base, edge: 'start' }, 12.0004, 100);
  assert.equal(left.end, 12);
  assert.ok(left.start <= 12 - 0.05);
  const right = cueDragTimes({ ...base, edge: 'end' }, 10.0001, 100);
  assert.ok(right.end >= 10 + 0.05);
  assert.equal(right.start, 10);
});

test('cueBlockAtX picks the narrowest block under the cursor', () => {
  const cues = [cue(0, 10), cue(2, 3), cue(2, 3)];
  const xOf = (time) => time * 10;
  const block = cueBlockAtX(cues, 25, xOf);
  assert.equal(block.key, '2:3');
  assert.deepEqual(block.indices, [1, 2]);
  assert.equal(cueBlockAtX(cues, 500, xOf), null);
});

test('cueRange returns the exact cue span and rejects invalid spans', () => {
  assert.deepEqual(cueRange(cue(1.2, 3.4)), { start: 1.2, end: 3.4 });
  assert.equal(cueRange(cue(2, 2)), null);
  assert.equal(cueRange(cue(3, 1)), null);
  assert.equal(cueRange(null), null);
});

test('neighborBounds 排除双语同块并给出紧邻边界', () => {
  // 0/1 是双语同一块；2/3 也是同一块；4 是第三块。
  const cues = [cue(1, 2), cue(1, 2), cue(4, 5), cue(4, 5), cue(8, 9)];
  const bounds = neighborBounds(cues, [2, 3]);
  assert.deepEqual(bounds, { prevEnd: 2, nextStart: 8 });
  // 片头 / 片尾：没有邻居时分别返回 0 与 Infinity
  assert.deepEqual(neighborBounds(cues, [0, 1]), { prevEnd: 0, nextStart: 4 });
  assert.deepEqual(neighborBounds(cues, [4]), { prevEnd: 5, nextStart: Infinity });
});

test('clampCueDrag 拖左缘被前一条的结束点挡住（可贴到 0ms）', () => {
  const bounds = { prevEnd: 10, nextStart: 20 };
  assert.deepEqual(clampCueDrag({ start: 8, end: 12 }, 'start', bounds), {
    start: 10,
    end: 12,
  });
  // 不与前一条冲突时不动
  assert.deepEqual(clampCueDrag({ start: 15, end: 18 }, 'start', bounds), {
    start: 15,
    end: 18,
  });
});

test('clampCueDrag 拖右缘被后一条的开始点挡住（可贴到 0ms）', () => {
  const bounds = { prevEnd: 0, nextStart: 20 };
  assert.deepEqual(clampCueDrag({ start: 12, end: 25 }, 'end', bounds), {
    start: 12,
    end: 20,
  });
  assert.deepEqual(clampCueDrag({ start: 12, end: 18 }, 'end', bounds), {
    start: 12,
    end: 18,
  });
});

test('clampCueDrag 整体平移夹在前后邻居之间，时长不变', () => {
  const bounds = { prevEnd: 10, nextStart: 20 };
  // 4 秒的块在 10..20 的空档里最多能到 16
  assert.deepEqual(clampCueDrag({ start: 14, end: 18 }, 'move', bounds), {
    start: 14,
    end: 18,
  });
  assert.deepEqual(clampCueDrag({ start: 16, end: 20 }, 'move', bounds), {
    start: 16,
    end: 20,
  });
  assert.deepEqual(clampCueDrag({ start: 6, end: 10 }, 'move', bounds), {
    start: 10,
    end: 14,
  });
  assert.deepEqual(clampCueDrag({ start: 18, end: 22 }, 'move', bounds), {
    start: 16,
    end: 20,
  });
});

test('clampCueDrag 空档比块还窄时不硬夹（本来就重叠的时间轴要能拖开）', () => {
  const bounds = { prevEnd: 10, nextStart: 12 };
  const out = clampCueDrag({ start: 5, end: 15 }, 'move', bounds);
  assert.deepEqual(out, { start: 5, end: 15 });
});

test('planCueDrag：窄块整块移动，边缘命中改端点，且冻结邻句边界', () => {
  const cues = [cue(0, 2), cue(4, 8), cue(9, 11)];
  const xOf = (time) => time * 10;
  const block = cueBlockAtX(cues, 60, xOf); // 4..8 的块
  // 块宽 40px ≥ 18：点中心 = 移动
  const middle = planCueDrag(cues, block, 60, xOf, 6, 6, 100, 6);
  assert.equal(middle.edge, 'move');
  assert.equal(middle.mode, 'cue-move');
  assert.deepEqual(middle.drag.bounds, { prevEnd: 2, nextStart: 9 });
  // 点在左缘 = 拖入点
  assert.equal(planCueDrag(cues, block, 41, xOf, 6, 6, 100, 6).edge, 'start');
  // 点在右缘 = 拖出点
  assert.equal(planCueDrag(cues, block, 79, xOf, 6, 6, 100, 6).edge, 'end');
  // 全景里只有几像素宽的块：两端抓手会重叠，整块当移动
  const tiny = cueBlockAtX([cue(4, 4.2)], 42, xOf);
  const tinyPlan = planCueDrag([cue(4, 4.2)], tiny, 41, xOf, 4, 4, 100, 6);
  assert.equal(tinyPlan.edge, 'move');
});

test('planCueDrag 的吸附候选由调用方冻结（拖动中播放头继续走不影响）', () => {
  const cues = [cue(0, 2), cue(4, 8)];
  const block = cueBlockAtX(cues, 60, (t) => t * 10);
  const plan = planCueDrag(cues, block, 60, (t) => t * 10, 6, 6, 100, 6, [0, 2, 9]);
  assert.deepEqual(plan.drag.snapTargets, [0, 2, 9]);
});
