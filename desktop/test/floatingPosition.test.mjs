import assert from 'node:assert/strict';
import test from 'node:test';

import {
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
  assert.equal(narrow.left, 10);
});
