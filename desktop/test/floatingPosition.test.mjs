import assert from 'node:assert/strict';
import test from 'node:test';

import {
  clampToViewport,
  computePopoverPosition,
  computeTooltipPosition,
} from '../renderer/src/lib/floatingPosition.ts';

test('computeTooltipPosition clamps horizontally near right inspector left edge', () => {
  const pos = computeTooltipPosition(
    { left: 1090, top: 240, width: 16, height: 16 },
    { width: 240, height: 48 },
    { width: 1360, height: 838 },
    'top',
  );
  assert.equal(pos.placement, 'top');
  assert.ok(pos.left >= 10);
  assert.ok(pos.left + 240 <= 1350);
  assert.equal(pos.top, 240 - 48 - 8);
});

test('computeTooltipPosition clamps near left/right viewport edge without clipping', () => {
  const nearLeft = computeTooltipPosition(
    { left: 18, top: 200, width: 16, height: 16 },
    { width: 220, height: 44 },
    { width: 1360, height: 838 },
    'top',
  );
  assert.equal(nearLeft.left, 10);

  const nearRight = computeTooltipPosition(
    { left: 1330, top: 200, width: 16, height: 16 },
    { width: 220, height: 44 },
    { width: 1360, height: 838 },
    'top',
  );
  assert.equal(nearRight.left, 1360 - 220 - 10);
});

test('computeTooltipPosition flips top <-> bottom when vertical space is tight', () => {
  const flipDown = computeTooltipPosition(
    { left: 400, top: 20, width: 16, height: 16 },
    { width: 180, height: 48 },
    { width: 1360, height: 838 },
    'top',
  );
  assert.equal(flipDown.placement, 'bottom');
  assert.equal(flipDown.top, 20 + 16 + 8);

  const flipUp = computeTooltipPosition(
    { left: 400, top: 800, width: 16, height: 16 },
    { width: 180, height: 48 },
    { width: 1360, height: 838 },
    'bottom',
  );
  assert.equal(flipUp.placement, 'top');
});

test('computeTooltipPosition flips left <-> right when horizontal space is tight', () => {
  const flipRight = computeTooltipPosition(
    { left: 24, top: 300, width: 16, height: 16 },
    { width: 200, height: 40 },
    { width: 1360, height: 838 },
    'left',
  );
  assert.equal(flipRight.placement, 'right');
  assert.equal(flipRight.left, 24 + 16 + 8);
});

test('computePopoverPosition aligns right and flips upward near bottom edge', () => {
  const normal = computePopoverPosition(
    { left: 900, top: 64, width: 180, height: 24 },
    { width: 424, height: 280 },
    { width: 1360, height: 838 },
    'right',
  );
  assert.equal(normal.placement, 'bottom');
  assert.equal(normal.left, 900 + 180 - 424);
  assert.equal(normal.top, 64 + 24 + 6);

  const nearBottom = computePopoverPosition(
    { left: 900, top: 760, width: 180, height: 24 },
    { width: 424, height: 260 },
    { width: 1360, height: 838 },
    'right',
  );
  assert.equal(nearBottom.placement, 'top');
  assert.equal(nearBottom.top, 760 - 260 - 6);
});

test('computePopoverPosition clamps left edge when right-aligned on narrow viewport', () => {
  const narrow = computePopoverPosition(
    { left: 100, top: 80, width: 120, height: 24 },
    { width: 424, height: 220 },
    { width: 1000, height: 700 },
    'right',
  );
  // 2026-12-10：Popover 的默认边距从 10 收到 8（POPOVER_MARGIN），
  // 和「贴窗口边时浮层与边缘的呼吸」对齐；Tooltip 仍是 10。
  assert.equal(narrow.left, 8);
});

test('computePopoverPosition 用 8px 边距夹紧（POPOVER_MARGIN 默认值）', () => {
  // 触发器贴着窗口右缘：右对齐 + 浮层比触发器宽 → 左缘不得小于 8
  const nearRight = computePopoverPosition(
    { left: 1000, top: 200, width: 60, height: 26 },
    { width: 248, height: 190 },
    { width: 1080, height: 680 },
    'right',
  );
  assert.ok(nearRight.left >= 8, `left=${nearRight.left}`);
  assert.ok(nearRight.left + 248 <= 1080 - 8, `right=${nearRight.left + 248}`);

  // 触发器贴着窗口左缘：左对齐 → 仍是 8
  const nearLeft = computePopoverPosition(
    { left: 2, top: 200, width: 40, height: 26 },
    { width: 300, height: 200 },
    { width: 1080, height: 680 },
    'left',
  );
  assert.equal(nearLeft.left, 8);
});

test('computePopoverPosition 在垂直方向也夹紧：浮层比视口还高时压到 8', () => {
  // 上翻也装不下（浮层 900 高 > 视口 680）：top 必须被压回 8，不能是负数
  const tall = computePopoverPosition(
    { left: 400, top: 660, width: 100, height: 26 },
    { width: 340, height: 900 },
    { width: 1080, height: 680 },
    'right',
  );
  assert.equal(tall.top, 8);
  assert.equal(tall.placement, 'top');
});

test('computePopoverPosition 贴底边时向上翻转并留出 gap', () => {
  const flipped = computePopoverPosition(
    { left: 300, top: 640, width: 120, height: 24 },
    { width: 200, height: 180 },
    { width: 1080, height: 680 },
    'center',
  );
  assert.equal(flipped.placement, 'top');
  assert.equal(flipped.top, 640 - 180 - 6);
  // center 对齐：触发器中心 360 - 100 = 260
  assert.equal(flipped.left, 260);
});

test('clampToViewport 在浮层比视口宽时退化成 margin', () => {
  const out = clampToViewport({ left: 500, top: 500 }, { width: 2000, height: 2000 }, { width: 1080, height: 680 });
  assert.deepEqual(out, { left: 8, top: 8 });
});
