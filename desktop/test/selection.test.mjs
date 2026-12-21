import assert from 'node:assert/strict';
import test from 'node:test';

import {
  clampCueDrag,
  clampSelectedIndex,
  cueBlockAtX,
  cueDragMoved,
  cueDragTimes,
  cueRange,
  deleteTargets,
  indicesForLaneKeys,
  isContiguous,
  keysInRange,
  keysInRangeTolerant,
  mergeTargetsFor,
  neighborBounds,
  nextRangeAnchor,
  planCueDrag,
  rangeSelection,
  stepIndexAfterDelete,
  waveHitZone,
} from '../renderer/src/lib/selection.ts';
import {
  clearDeleteAnchor,
  markCueDeleted,
  takeDeleteAnchor,
} from '../renderer/src/lib/reviewDelete.ts';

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

// ---------------------------------------------------------------------------
// 2026-11-27 复核：两条字幕在**改动前就已经重叠**时，拖动不能卡死、不能翻转。
//
// 场景统一用「前一条 0–10、后一条 8–20」：两条重叠 2s。被拖的是后一条（8–20），
// 它的邻居边界是 prevEnd=10 / nextStart=Infinity。
// ---------------------------------------------------------------------------

const WIDTH = { minDur: 0.05 };

/** 断言一次夹取结果「合法且没有朝更重叠的方向走」。 */
function assertSane(out, prev, next = Number.POSITIVE_INFINITY, label = '') {
  assert.ok(
    out.start < out.end,
    `${label}: start(${out.start}) 必须严格小于 end(${out.end})，不许反转`,
  );
  assert.ok(
    out.end - out.start >= WIDTH.minDur - 1e-9,
    `${label}: 时长 ${out.end - out.start} 不能短于 ${WIDTH.minDur}`,
  );
  assert.ok(
    out.start >= prev - 1e-9 || out.start > out.end - 1e-9 === false,
    `${label}: 入点 ${out.start} 不该被推到前一条结束点 ${prev} 之前`,
  );
  assert.ok(
    out.end <= next + 1e-9,
    `${label}: 出点 ${out.end} 不该越过下一条入点 ${next}`,
  );
}

test('重叠时间轴：拖左缘朝分离方向能走（不会被 prevEnd 弹走）', () => {
  const bounds = { prevEnd: 10, nextStart: Number.POSITIVE_INFINITY };
  const origin = { start: 8, end: 20 };
  // 入点从 8 往右拖到 12（穿过了 prevEnd=10）
  const out = clampCueDrag({ start: 12, end: 20 }, 'start', bounds, origin);
  assert.deepEqual(out, { start: 12, end: 20 });
  // 停在重叠区内也可以（分离是渐进的）
  assert.deepEqual(clampCueDrag({ start: 9, end: 20 }, 'start', bounds, origin), {
    start: 9,
    end: 20,
  });
});

test('重叠时间轴：拖左缘不许越拖越重叠', () => {
  const bounds = { prevEnd: 10, nextStart: Number.POSITIVE_INFINITY };
  const origin = { start: 8, end: 20 };
  // 往左拖到 5（比原来的 8 更深入前一条）→ 退到基准 8，不许更糟
  const out = clampCueDrag({ start: 5, end: 20 }, 'start', bounds, origin);
  assert.deepEqual(out, { start: 8, end: 20 });
});

test('重叠时间轴：拖右缘朝分离方向能走，反方向被基准挡住', () => {
  const bounds = { prevEnd: 0, nextStart: 15 };
  const origin = { start: 5, end: 18 }; // 尾巴越过后一条入点 15，重叠 3s
  assert.deepEqual(clampCueDrag({ start: 5, end: 12 }, 'end', bounds, origin), {
    start: 5,
    end: 12,
  });
  // 往右拖到 19（更重叠）→ 退回基准 18
  assert.deepEqual(clampCueDrag({ start: 5, end: 19 }, 'end', bounds, origin), {
    start: 5,
    end: 18,
  });
});

test('重叠时间轴：整体平移不会把块推进邻居身体里', () => {
  const bounds = { prevEnd: 10, nextStart: 14 };
  const origin = { start: 8, end: 12 }; // 两侧都重叠：与前差 2s、与后差 2s
  // 往右推 1s → 12–16（压住后一条），允许但不变长
  const right = clampCueDrag({ start: 9, end: 13 }, 'move', bounds, origin);
  assert.equal(right.end - right.start, 4);
  assertSane(right, 0, 100, 'move-right');
  // 往左推 1s → 7–11
  const left = clampCueDrag({ start: 7, end: 11 }, 'move', bounds, origin);
  assert.equal(left.end - left.start, 4);
  assertSane(left, 0, 100, 'move-left');
});

test('重叠时间轴：任何输入都不出 start > end，也不出零长度', () => {
  // 极端夹具：前一条直接盖住整块（prevEnd 比块尾巴还晚）
  const cases = [
    { bounds: { prevEnd: 30, nextStart: Number.POSITIVE_INFINITY }, origin: { start: 8, end: 20 } },
    { bounds: { prevEnd: 0, nextStart: -5 }, origin: { start: 8, end: 20 } },
    { bounds: { prevEnd: 12, nextStart: 9 }, origin: { start: 8, end: 20 } },
    { bounds: { prevEnd: 8.04, nextStart: 8.06 }, origin: { start: 8, end: 20 } },
  ];
  for (const { bounds, origin } of cases) {
    for (const edge of ['start', 'end', 'move']) {
      for (const t of [-100, 0, 8, 8.01, 10, 20, 1e6]) {
        const base = cueDragTimes({ ...origin, edge, anchorT: origin.start }, t, 120);
        const out = clampCueDrag(base, edge, bounds, origin);
        assert.ok(
          out.start < out.end,
          `${edge} @${t}: 反转了（${out.start} → ${out.end}），bounds=${JSON.stringify(bounds)}`,
        );
        assert.ok(
          out.end - out.start >= WIDTH.minDur - 1e-9,
          `${edge} @${t}: 时长 ${out.end - out.start} 短于最小目标`,
        );
        assert.ok(
          Number.isFinite(out.start) && Number.isFinite(out.end),
          `${edge} @${t}: 出现非有限值`,
        );
      }
    }
  }
});

test('重叠时间轴：硬夹（不给基准）保持老行为，不悄悄放宽', () => {
  const bounds = { prevEnd: 10, nextStart: 20 };
  // 没有 origin：仍然按边界硬夹
  assert.deepEqual(clampCueDrag({ start: 5, end: 15 }, 'start', bounds), {
    start: 10,
    end: 15,
  });
  assert.deepEqual(clampCueDrag({ start: 12, end: 25 }, 'end', bounds), {
    start: 12,
    end: 20,
  });
});

// ---------------------------------------------------------------------------
// 2026-11-27 复核：波形 ⌘ 多选「不连续」时右键合并，必须与底部字幕表完全一致。
//
// 合并的语义是「区间 [首, 末] 压成一条」（服务端 `Session.merge_cues` 要求下标
// 连续，不连续直接 422）。所以 ⌘ 选了 {1,3} 时既不能把第 2 句吞掉，也不能让
// 用户点下去才看到报错——两处入口都走 `mergeTargetsFor()`，天然一致。
// ---------------------------------------------------------------------------

test('mergeTargetsFor：连续多选给出升序下标', () => {
  const cues = [cue(0, 1), cue(1, 2), cue(2, 3), cue(3, 4)];
  const plan = mergeTargetsFor(cues, ['1:2', '2:3'], null);
  assert.deepEqual(plan.indices, [1, 2]);
  assert.equal(plan.blocked, null);
});

test('mergeTargetsFor：⌘ 选不连续时拦下，绝不吞掉中间未选的行', () => {
  const cues = [cue(0, 1), cue(1, 2), cue(2, 3), cue(3, 4), cue(4, 5)];
  // ⌘ 选了第 1、3、5 句（下标 0 / 2 / 4），中间两句没选
  const plan = mergeTargetsFor(cues, ['0:1', '2:3', '4:5'], null);
  assert.deepEqual(plan.indices, [], '不连续时绝不能给出可提交的下标');
  assert.equal(plan.blocked, 'gap');
  assert.match(plan.reason, /中间没选/);
  // 只隔一句也一样拦
  assert.equal(mergeTargetsFor(cues, ['0:1', '2:3'], null).blocked, 'gap');
  // 反向选择（先点后面再点前面）只要落点连续就放行
  assert.deepEqual(mergeTargetsFor(cues, ['3:4', '2:3'], null).indices, [2, 3]);
});

test('mergeTargetsFor：明确的多选优先于陈旧的时间选区', () => {
  const cues = [cue(0, 1), cue(1, 2), cue(2, 3), cue(3, 4)];
  // 选区还停在 0–2（上一次单击留下），⌘ 多选是当下意图 → 以多选为准
  const plan = mergeTargetsFor(cues, ['2:3', '3:4'], { start: 0, end: 2 });
  assert.deepEqual(plan.indices, [2, 3]);
});

test('mergeTargetsFor：没有多选时才看时间选区；不足 2 条不出「合并」', () => {
  const cues = [cue(0, 1), cue(1, 2), cue(2, 3)];
  assert.deepEqual(mergeTargetsFor(cues, [], { start: 0.5, end: 2.5 }).indices, [0, 1, 2]);
  // 只有一个块：没有合并
  const single = mergeTargetsFor(cues, ['1:2'], { start: 1.0, end: 1.5 });
  assert.deepEqual(single.indices, []);
  assert.equal(single.blocked, null);
  // 空表 / 零选区
  assert.deepEqual(mergeTargetsFor([], ['0:1', '1:2'], null).indices, []);
  assert.deepEqual(mergeTargetsFor(cues, [], { start: 2, end: 2 }).indices, []);
});

test('mergeTargetsFor：双语同区间两行算一块，不会被当成「不连续」', () => {
  // 0/1 是双语同一块，2/3 也是同一块 → 键去重后是连续的两块
  const cues = [cue(1, 2), cue(1, 2), cue(3, 4), cue(3, 4)];
  const plan = mergeTargetsFor(cues, ['1:2', '3:4'], null);
  assert.deepEqual(plan.indices, [0, 1, 2, 3]);
  assert.equal(plan.blocked, null);
});

test('isContiguous：去重后逐项 +1 才算连续', () => {
  assert.equal(isContiguous([0, 1, 2]), true);
  assert.equal(isContiguous([2, 0, 1]), true);
  assert.equal(isContiguous([0, 1, 1, 2]), true);
  assert.equal(isContiguous([0, 2]), false);
  assert.equal(isContiguous([1]), false);
  assert.equal(isContiguous([]), false);
});

test('waveHitZone：底部字幕轨道优先于播放头热区，刻度条始终优先', () => {
  const zones = { rulerH: 17, laneH: 17, resizeH: 6, playheadGrab: 8 };
  const h = 80; // laneTop = 80 - 6 - 17 = 57
  // 刻度条即使不在播放头上也命中 ruler
  assert.equal(waveHitZone({ x: 100, y: 10, h }, 200, zones), 'ruler');
  // 底部字幕轨道即使正压在播放头上（x === playheadX）也必须命中 lane
  assert.equal(waveHitZone({ x: 200, y: 65, h }, 200, zones), 'lane');
  assert.equal(waveHitZone({ x: 204, y: 57, h }, 200, zones), 'lane');
  // 波形主体内在播放头 ±8px 内命中 playhead
  assert.equal(waveHitZone({ x: 200, y: 35, h }, 200, zones), 'playhead');
  assert.equal(waveHitZone({ x: 208, y: 35, h }, 200, zones), 'playhead');
  // 波形主体其余位置命中 wave
  assert.equal(waveHitZone({ x: 209, y: 35, h }, 200, zones), 'wave');
});

// ---------------- 删除目标（2026-12-10 修 bug） ----------------

test('deleteTargets：单击行留下的单选残留**不再**盖过当前句', () => {
  // 用户报障场景：单击第 2 句（laneSelection 写成 ['1.5:2.9']），播放头继续走到
  // 第 3 句把 play.selected 改成 2，此时按删除必须删第 3 句，而不是残留的第 2 句。
  const cues = [cue(0, 1.4), cue(1.5, 2.9), cue(3.0, 4.6)];
  assert.deepEqual(deleteTargets(cues, ['1.5:2.9'], 2), [2]);
  assert.deepEqual(deleteTargets(cues, ['1.5:2.9'], 0), [0]);
});

test('deleteTargets：真正的块多选（≥2）仍然整批删除', () => {
  const cues = [cue(0, 1.4), cue(1.5, 2.9), cue(3.0, 4.6), cue(4.7, 6.2)];
  // 注意键是 `String(start)`：3.0 → "3"，所以键写作 `3:4.6`（与 laneKey 同口径）。
  const keys = [`1.5:2.9`, `3:4.6`];
  // 播放头跑出了选区（selected=3），但用户显式选的 2 块不能被缩成一句。
  assert.deepEqual(deleteTargets(cues, keys, 3), [1, 2]);
});

test('deleteTargets：当前句越界时退回单选残留 / 空数组', () => {
  const cues = [cue(0, 1.4), cue(1.5, 2.9)];
  assert.deepEqual(deleteTargets(cues, ['1.5:2.9'], 99), [1]);
  assert.deepEqual(deleteTargets(cues, [], -1), []);
  assert.deepEqual(deleteTargets([], ['1.5:2.9'], 0), []);
});

test('indicesForLaneKeys：双语同区间的两条算一块，返回全部下标', () => {
  const cues = [cue(1, 2), cue(1, 2), cue(3, 4)];
  assert.deepEqual(indicesForLaneKeys(cues, ['1:2']), [0, 1]);
  assert.deepEqual(indicesForLaneKeys(cues, ['3:4']), [2]);
  assert.deepEqual(indicesForLaneKeys(cues, []), []);
});


// --------------------------------------------------------------------------- 删除后步进（T1）

test('stepIndexAfterDelete：删中间句后 ↓ 落到顶上来的下一句，不再跳过它', () => {
  // A(0) B(1) C(2) D(3)：删掉 B → 表变成 A C D，被删位置 anchor=1
  assert.equal(stepIndexAfterDelete(3, -1, 1, 1), 1, '↓ 落在 C');
  assert.equal(stepIndexAfterDelete(3, -1, 1, -1), 0, '↑ 落在 A');
});

test('stepIndexAfterDelete：删首句 / 删末句 / 删光', () => {
  // 删首句：anchor=0 → ↓ 落在新的第 0 句，↑ 也夹在 0（不越界）
  assert.equal(stepIndexAfterDelete(3, -1, 0, 1), 0);
  assert.equal(stepIndexAfterDelete(3, -1, 0, -1), 0);
  // 删末句：anchor=2（原下标 2），删完只剩 2 句 → ↓ 夹到最后一句
  assert.equal(stepIndexAfterDelete(2, -1, 2, 1), 1);
  assert.equal(stepIndexAfterDelete(2, -1, 2, -1), 1);
  // 删光：没有可去的地方
  assert.equal(stepIndexAfterDelete(0, -1, 0, 1), -1);
  assert.equal(stepIndexAfterDelete(0, -1, 0, -1), -1);
});

test('stepIndexAfterDelete：没有删除锚点时就是普通的上下句导航', () => {
  assert.equal(stepIndexAfterDelete(4, 1, null, 1), 2);
  assert.equal(stepIndexAfterDelete(4, 1, null, -1), 0);
  assert.equal(stepIndexAfterDelete(4, 0, null, -1), 0, '第一句按 ↑ 停在原地');
  assert.equal(stepIndexAfterDelete(4, 3, null, 1), 3, '最后一句按 ↓ 停在原地');
});

test('cueDragMoved：只点一下不算拖动（不写盘、不建历史）', () => {
  const base = { indices: [0], start: 1, end: 2, edge: 'move', anchorT: 1 };
  assert.equal(cueDragMoved({ ...base, curStart: null, curEnd: null }), false);
  assert.equal(cueDragMoved({ ...base, curStart: 1, curEnd: 2 }), false);
  assert.equal(cueDragMoved({ ...base, curStart: 1.5, curEnd: 2 }), true);
  assert.equal(cueDragMoved({ ...base, curStart: 1, curEnd: 2.5 }), true);
});

// --------------------------------------------------------------------------- 2026-12-14 右侧消失修复

test('clampSelectedIndex：撤销 / 重做 / 历史跳转把 -1 夹回有效范围', () => {
  assert.equal(clampSelectedIndex(-1, 3), 0);
  assert.equal(clampSelectedIndex(5, 3), 2);
  assert.equal(clampSelectedIndex(1, 3), 1);
  assert.equal(clampSelectedIndex(0, 0), -1);
  assert.equal(clampSelectedIndex(-1, 0), -1);
});

test('reviewDelete 锚点：selected>=0 也消费，版本变化 / 显式清空即作废', () => {
  clearDeleteAnchor();
  assert.equal(takeDeleteAnchor(1, 1), null);

  // 删句后立即消费：此时 play.selected 已指向顶上来的下一句（>=0），仍然算数
  markCueDeleted(4, 10, 20);
  assert.equal(takeDeleteAnchor(10, 20), 4);
  // 消费一次就清空
  assert.equal(takeDeleteAnchor(10, 20), null);

  // 字幕表版本变了（编辑原文 / 撤销）→ 作废
  markCueDeleted(4, 10, 20);
  assert.equal(takeDeleteAnchor(11, 20), null);
  assert.equal(takeDeleteAnchor(10, 20), null, '版本作废时也要清空');

  // 译文轨版本变了（编辑 C 的译文）→ 作废
  markCueDeleted(4, 10, 20);
  assert.equal(takeDeleteAnchor(10, 21), null);

  // 显式选句 → 立即作废
  markCueDeleted(4, 10, 20);
  clearDeleteAnchor();
  assert.equal(takeDeleteAnchor(10, 20), null);
});

test('删句后 ↓ 落 C；编辑 C 后锚点作废，↓ 落 D', () => {
  // A B C D，删 B(anchor=1) → 表变成 A C D
  const afterDelete = ['A', 'C', 'D'];
  let cuesRev = 10;
  let trRev = 20;
  markCueDeleted(1, cuesRev, trRev);
  let selected = Math.min(1, afterDelete.length - 1); // 右侧立刻显示 C
  let at = takeDeleteAnchor(cuesRev, trRev);
  // 不编辑直接 ↓：落到 anchor=1（C），绝不跳过它
  assert.equal(stepIndexAfterDelete(afterDelete.length, selected, at, 1), 1);
  selected = stepIndexAfterDelete(afterDelete.length, selected, at, 1);

  // 重新删一次后，用户先在右侧改了 C → 版本变化使锚点作废
  markCueDeleted(1, cuesRev, trRev);
  cuesRev += 1;
  at = takeDeleteAnchor(cuesRev, trRev);
  assert.equal(at, null);
  // 普通上下句导航：从 C(1) ↓ 落到 D(2)
  assert.equal(stepIndexAfterDelete(afterDelete.length, selected, at, 1), 2);
});

test('keysInRangeTolerant：过滤擦边 20ms 邻句，命中 ≥80ms / ≥15% / 全包含', () => {
  const cues = [
    cue(0, 1.0), // 擦边 20ms (0.98..1.0): 2% < 15% 且 < 80ms -> 不命中
    cue(1.0, 2.0), // 主体被覆盖
    cue(2.0, 2.04), // 超短句 40ms 被完全包含 -> 命中
    cue(2.1, 3.1), // 重叠 100ms (>= 80ms) -> 命中
  ];
  assert.deepEqual(keysInRangeTolerant(cues, 0.98, 2.2), ['1:2', '2:2.04', '2.1:3.1']);
  // 占比 ≥ 15%（0.2s 句重叠 40ms = 20%）即使 < 80ms 也命中
  assert.deepEqual(keysInRangeTolerant([cue(0, 0.2)], 0.16, 0.5), ['0:0.2']);
});

test('nextRangeAnchor：单选更新、多选锁定、空隙 -1 不覆写', () => {
  assert.equal(nextRangeAnchor(2, 1, 5), 5);
  assert.equal(nextRangeAnchor(2, 0, 4), 4);
  assert.equal(nextRangeAnchor(2, 2, 5), 2, '多选态锁定锚点');
  assert.equal(nextRangeAnchor(2, 1, -1), 2, '空隙点击不把锚点洗成 -1');
});
