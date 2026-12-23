import assert from 'node:assert/strict';
import test from 'node:test';

import {
  MIN_ROLL_CUE_LEN,
  SEAM_GAP_EPS,
  SEAM_GRAB,
  SEAM_OUTER,
  applyCueDragLive,
  applyRollDragLive,
  buildCueBlocks,
  findSeamAtX,
  planRollDrag,
  planRollSeamToPlayhead,
  resolveWaveHover,
  resolveWaveLaneHover,
  rollDragChanges,
  rollDragMoved,
  rollbackCueDrag,
  rollbackRollDrag,
  stepRollDrag,
} from '../renderer/src/lib/cueRoll.ts';

function cue(start, end, text = 'text', extra = {}) {
  return {
    start,
    end,
    text,
    ...extra,
  };
}

// 100px per second
const xOf = (t) => t * 100;

test('buildCueBlocks groups bilingual cues with identical intervals and sorts', () => {
  const cues = [
    cue(2.0, 4.0, 'ja2'),
    cue(0.0, 2.0, 'ja1'),
    cue(0.0, 2.0, 'zh1'),
    cue(2.0, 4.0, 'zh2'),
  ];
  const blocks = buildCueBlocks(cues);
  assert.equal(blocks.length, 2);
  assert.deepEqual(blocks[0], {
    key: '0:2',
    start: 0,
    end: 2,
    indices: [1, 2],
  });
  assert.deepEqual(blocks[1], {
    key: '2:4',
    start: 2,
    end: 4,
    indices: [0, 3],
  });
});

test('findSeamAtX handles 0ms, 15ms micro-gap, 30ms pause, overlap, and narrow blocks', () => {
  // 0ms exact seam at t=2.0 (x=200)
  const exact = [cue(0, 2, 'a'), cue(2, 4, 'b')];
  const hit0 = findSeamAtX(exact, 200 + SEAM_GRAB, xOf, 6);
  assert.ok(hit0);
  assert.equal(hit0.seamTime, 2);
  assert.equal(hit0.seamX, 200);

  // 15ms micro-gap (<= 20ms) -> seamTime is midpoint 2.008 (rounded to ms: 2.0075 -> 2.008)
  const micro = [cue(0, 2.0, 'a'), cue(2.015, 4.0, 'b')];
  const hitMicro = findSeamAtX(micro, 201, xOf, 6);
  assert.ok(hitMicro);
  assert.equal(hitMicro.seamTime, 2.008);

  // 30ms natural pause (> SEAM_GAP_EPS) -> not a seam
  const pause = [cue(0, 2.0, 'a'), cue(2.03, 4.0, 'b')];
  assert.equal(findSeamAtX(pause, 201, xOf, 6), null);

  // Overlapping cues -> not a seam
  const overlap = [cue(0, 2.1, 'a'), cue(2.0, 4.0, 'b')];
  assert.equal(findSeamAtX(overlap, 205, xOf, 6), null);

  // Narrow block (< edgePx * 3 = 18px): 0.1s * 100 = 10px
  const narrow = [cue(0, 0.1, 'a'), cue(0.1, 2.0, 'b')];
  assert.equal(findSeamAtX(narrow, 10, xOf, 6), null);
});

test('resolveWaveLaneHover and resolveWaveHover implement 3-zone hit and clear cueTip off lane', () => {
  const cues = [cue(0, 2.0, '第一句'), cue(2.0, 4.0, '第二句')];
  // Center +-4px -> seam + col-resize
  const center = resolveWaveLaneHover(cues, 203, xOf, 6);
  assert.equal(center.kind, 'seam');
  assert.equal(center.cursor, 'col-resize');

  // 4..10px left side (e.g. x=191, dist=9 <= SEAM_OUTER=10) -> left block end + ew-resize
  const leftOuter = resolveWaveLaneHover(cues, 191, xOf, 6);
  assert.equal(leftOuter.kind, 'block');
  assert.equal(leftOuter.edge, 'end');
  assert.equal(leftOuter.cursor, 'ew-resize');
  assert.equal(leftOuter.hoverKey, '0:2');

  // 4..10px right side (e.g. x=209, dist=9 <= SEAM_OUTER=10) -> right block start + ew-resize
  const rightOuter = resolveWaveLaneHover(cues, 209, xOf, 6);
  assert.equal(rightOuter.kind, 'block');
  assert.equal(rightOuter.edge, 'start');
  assert.equal(rightOuter.cursor, 'ew-resize');
  assert.equal(rightOuter.hoverKey, '2:4');

  // Middle of block -> move + grab
  const mid = resolveWaveLaneHover(cues, 100, xOf, 6);
  assert.equal(mid.kind, 'block');
  assert.equal(mid.edge, 'move');
  assert.equal(mid.cursor, 'grab');

  // resolveWaveHover on lane seam
  const laneSeam = resolveWaveHover('lane', cues, 200, xOf, 800, 6);
  assert.equal(laneSeam.seamTime, 2.0);
  assert.equal(laneSeam.cursor, 'col-resize');
  assert.ok(laneSeam.cueTip?.label.includes('联动接缝'));

  // resolveWaveHover on ruler / playhead / wave clears cueTip & seamTime (Bug 4)
  for (const zone of ['ruler', 'playhead', 'wave']) {
    const state = resolveWaveHover(zone, cues, 200, xOf, 800, 6);
    assert.equal(state.cueTip, null);
    assert.equal(state.seamTime, null);
    assert.equal(state.hoverKey, '');
  }
});

test('stepRollDrag snaps with 1.4x hysteresis, clamps to 0.05s min length, and drops guide on clamp', () => {
  const cues = [cue(1.0, 2.0, 'a'), cue(2.0, 3.0, 'b')];
  const seam = findSeamAtX(cues, 200, xOf, 6);
  assert.ok(seam);

  // Snap targets: playhead at 2.35, plus an out-of-bounds target at 2.98 (within 0.05 of right.end=3.0)
  const drag = planRollDrag(seam, 2.0, [2.35, 2.98]);

  // Snap to 2.35 when within threshold 0.05
  const s1 = stepRollDrag(drag, 2.32, 0.05, 10, true);
  assert.equal(s1.time, 2.35);
  assert.equal(s1.guide, 2.35);

  // 1.4x hysteresis: activeGuide = 2.35, pointerT = 2.41 (delta = 0.06 <= 0.05*1.4 = 0.07)
  drag.activeGuide = s1.guide;
  const s2 = stepRollDrag(drag, 2.41, 0.05, 10, true);
  assert.equal(s2.time, 2.35);
  assert.equal(s2.guide, 2.35);

  // Clamping to right.end - MIN_ROLL_CUE_LEN (2.95) clears guide if snappedTarget was 2.98
  drag.activeGuide = null;
  const s3 = stepRollDrag(drag, 2.96, 0.05, 10, true);
  assert.equal(s3.time, 3.0 - MIN_ROLL_CUE_LEN);
  assert.equal(s3.guide, null);

  // Clamping to left.start + MIN_ROLL_CUE_LEN (1.05)
  const s4 = stepRollDrag(drag, 0.5, 0.05, 10, false);
  assert.equal(s4.time, 1.0 + MIN_ROLL_CUE_LEN);
  assert.equal(s4.guide, null);
});

test('rollDragMoved, rollDragChanges, applyRollDragLive, and rollbackRollDrag handle bilingual 4-line blocks', () => {
  const cues = [
    cue(0.0, 2.0, 'L-ja'),
    cue(0.0, 2.0, 'L-zh'),
    cue(2.0, 4.0, 'R-ja'),
    cue(2.0, 4.0, 'R-zh'),
  ];
  const seam = findSeamAtX(cues, 200, xOf, 6);
  assert.ok(seam);
  const drag = planRollDrag(seam, 2.0, []);

  // Not moved yet
  assert.equal(rollDragMoved(drag), false);

  drag.moved = true;
  drag.curTime = 2.5;
  assert.equal(rollDragMoved(drag), true);

  applyRollDragLive(cues, drag, 2.5);
  assert.equal(cues[0].end, 2.5);
  assert.equal(cues[1].end, 2.5);
  assert.equal(cues[2].start, 2.5);
  assert.equal(cues[3].start, 2.5);

  const changes = rollDragChanges(drag);
  assert.deepEqual(changes, [
    { index: 0, start: 0.0, end: 2.5 },
    { index: 1, start: 0.0, end: 2.5 },
    { index: 2, start: 2.5, end: 4.0 },
    { index: 3, start: 2.5, end: 4.0 },
  ]);

  rollbackRollDrag(cues, drag);
  assert.equal(cues[0].end, 2.0);
  assert.equal(cues[1].end, 2.0);
  assert.equal(cues[2].start, 2.0);
  assert.equal(cues[3].start, 2.0);

  // Also check applyCueDragLive / rollbackCueDrag
  applyCueDragLive(cues, [0, 1], 0.2, 2.2);
  assert.equal(cues[0].start, 0.2);
  assert.equal(cues[1].end, 2.2);
  rollbackCueDrag(cues, { indices: [0, 1], start: 0.0, end: 2.0 });
  assert.equal(cues[0].start, 0.0);
  assert.equal(cues[1].end, 2.0);
});

test('planRollSeamToPlayhead selects nearest valid seam, supports bilingual line 2 and duration=0', () => {
  // Empty cues
  const empty = planRollSeamToPlayhead([], 0, 1.0, 10);
  assert.equal(empty.ok, false);

  // Single cue (no connected seam)
  const single = planRollSeamToPlayhead([cue(0, 2, 'a')], 0, 1.0, 10);
  assert.equal(single.ok, false);
  assert.equal(single.reason, '当前字幕两侧没有相连的接缝');

  // Bilingual 3 blocks: [0..2], [2..4], [4..6], select line 2 of middle block (index 3)
  const cues = [
    cue(0, 2, '1-ja'),
    cue(0, 2, '1-zh'),
    cue(2, 4, '2-ja'),
    cue(2, 4, '2-zh'),
    cue(4, 6, '3-ja'),
    cue(4, 6, '3-zh'),
  ];

  // Playhead at 3.6 -> closer to right seam (4.0) than left seam (2.0)
  const rightPick = planRollSeamToPlayhead(cues, 3, 3.6, 10);
  assert.equal(rightPick.ok, true);
  assert.equal(rightPick.time, 3.6);
  assert.equal(rightPick.changes.length, 4);
  assert.deepEqual(rightPick.changes, [
    { index: 2, start: 2, end: 3.6 },
    { index: 3, start: 2, end: 3.6 },
    { index: 4, start: 3.6, end: 6 },
    { index: 5, start: 3.6, end: 6 },
  ]);

  // Playhead at 2.2 with duration === 0 (must not clamp to 0!)
  const durZero = planRollSeamToPlayhead(cues, 3, 2.2, 0);
  assert.equal(durZero.ok, true);
  assert.equal(durZero.time, 2.2);
  assert.equal(durZero.seam.left.start, 0);
  assert.equal(durZero.seam.right.end, 4);

  // Out of bounds playhead
  const oob = planRollSeamToPlayhead(cues, 3, 8.0, 10);
  assert.equal(oob.ok, false);
  assert.equal(oob.reason, '播放头超出相邻两句的可调整范围');
});
