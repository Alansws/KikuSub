/**
 * 导出页波形裁切台的视窗数学（`lib/trimViewport.ts`）。
 *
 * 守三件事：框选后**左右各留微调空隙**（不再 0 边距贴死）、微调把手时**不重缩放**、
 * 触边自动平移的方向与边界钳位。
 */

import assert from 'node:assert/strict';
import test from 'node:test';

import {
  EDGE_PAN_BAND_PX,
  edgePanDelta,
  frameSelectionView,
  isViewComfortable,
  selectionPad,
} from '../renderer/src/lib/trimViewport.ts';

const FULL = (duration) => ({ start: 0, span: duration });

test('留白按片长自适应：短片 1.5s 起，长片封顶 8s', () => {
  assert.equal(selectionPad(0.5, 10), 1.5);
  assert.equal(selectionPad(2, 600), 8);
  // 选区很长时按比例给（35%），保证两侧仍有可拖空间
  assert.equal(selectionPad(40, 100), 14);
});

test('短片框选 2s：视窗把选区放在中间，两侧都有空隙', () => {
  const view = frameSelectionView(20, 22, 120, FULL(120), { force: true });
  const leftGap = 20 - view.start;
  const rightGap = view.start + view.span - 22;
  assert.ok(leftGap > 0.5, `左侧空隙 ${leftGap}`);
  assert.ok(rightGap > 0.5, `右侧空隙 ${rightGap}`);
  // 短选区在中等片长下留白由「片长 2%」主导（此处 2.4s/侧），选区占比约 29%
  const ratio = 2 / view.span;
  assert.ok(ratio > 0.25 && ratio < 0.7, `选区占比 ${ratio}`);
});

test('中选区 30s：两侧留白比例落在 15%–30%', () => {
  const view = frameSelectionView(100, 130, 1800, FULL(1800), { force: true });
  const ratio = 30 / view.span;
  const side = (1 - ratio) / 2;
  assert.ok(side >= 0.15 && side <= 0.30, `单侧留白 ${side}`);
});

test('靠片头 / 片尾的选区：视窗不越界，另一侧补偿', () => {
  const head = frameSelectionView(0, 6, 120, FULL(120), { force: true });
  assert.equal(head.start, 0);
  assert.ok(head.span > 6, '片头选区右侧仍要留出可拖空间');

  const tail = frameSelectionView(114, 120, 120, FULL(120), { force: true });
  assert.ok(Math.abs(tail.start + tail.span - 120) < 0.001, '片尾必须贴住 duration');
  assert.ok(tail.span > 6);
});

test('已在合适的缩放级别框选：不强制重排视窗（避免突兀跳变）', () => {
  const current = { start: 90, span: 50 }; // 选区 100–130 占 60%，两侧各留 20%
  assert.equal(isViewComfortable(100, 130, current), true);
  const kept = frameSelectionView(100, 130, 1800, current);
  assert.deepEqual(kept, current);
  // force=true 才真的重排（「聚焦选区」按钮走这条）
  const forced = frameSelectionView(100, 130, 1800, current, { force: true });
  assert.notDeepEqual(forced, current);
});

test('选区太小或贴边：判定为「不合适」，需要重排', () => {
  const wide = { start: 0, span: 1800 };
  assert.equal(isViewComfortable(100, 130, wide), false, '占比只有 1.7%');
  const tight = { start: 100, span: 30 };
  assert.equal(isViewComfortable(100, 130, tight), false, '贴边、无空隙');
});

test('零宽选区不动视窗（框选没拖出长度时）', () => {
  const current = { start: 10, span: 40 };
  assert.deepEqual(frameSelectionView(50, 50, 600, current), current);
});

test('触边平移：带内才推，方向跟边缘一致', () => {
  const view = { start: 100, span: 20 };
  const W = 600;
  assert.equal(edgePanDelta(W / 2, 0, W, view, 600), 0, '中间不推');
  assert.ok(edgePanDelta(4, 0, W, view, 600) < 0, '贴左边缘往前推');
  assert.ok(edgePanDelta(W - 4, 0, W, view, 600) > 0, '贴右边缘往后推');
  // 越靠边越快
  assert.ok(
    Math.abs(edgePanDelta(1, 0, W, view, 600)) > Math.abs(edgePanDelta(EDGE_PAN_BAND_PX - 2, 0, W, view, 600)),
  );
});

test('触边平移：到片头 / 片尾自动停，不空转', () => {
  const W = 600;
  assert.equal(edgePanDelta(2, 0, W, { start: 0, span: 20 }, 600), 0, '已在片头');
  assert.equal(edgePanDelta(W - 2, 0, W, { start: 580, span: 20 }, 600), 0, '已在片尾');
});

test('触边平移：出界（指针拖到轨道外）仍按最大速度推，但不超过上限', () => {
  const W = 600;
  const inside = edgePanDelta(W - 1, 0, W, { start: 100, span: 20 }, 600);
  const outside = edgePanDelta(W + 200, 0, W, { start: 100, span: 20 }, 600);
  assert.ok(outside > 0);
  assert.ok(outside <= 0.56, `速度上限 ${outside}`);
  assert.ok(outside >= inside, '出界只会更快，不会更慢');
  assert.ok(Math.abs(outside - inside) < 0.06);
});
