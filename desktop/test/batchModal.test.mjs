import test from 'node:test';
import assert from 'node:assert/strict';
import {
  BATCH_PRESETS,
  clampModalRect,
  computeInitialRect,
  DEFAULT_MODAL_SIZE,
  MIN_MODAL_SIZE,
  resizeModalRect,
  VIEWPORT_MARGIN,
} from '../renderer/src/lib/batchModalGeometry.ts';

test('computeInitialRect centers default size on normal desktop viewport', () => {
  const r = computeInitialRect(1440, 900);
  assert.equal(r.width, DEFAULT_MODAL_SIZE.width);
  assert.equal(r.height, DEFAULT_MODAL_SIZE.height);
  assert.equal(r.x, Math.round((1440 - DEFAULT_MODAL_SIZE.width) / 2));
  assert.equal(r.y, Math.round((900 - DEFAULT_MODAL_SIZE.height) / 2));
});

test('computeInitialRect shrinks cleanly on narrow viewport', () => {
  const r = computeInitialRect(600, 440);
  assert.equal(r.width, 600 - VIEWPORT_MARGIN * 2);
  assert.equal(r.height, 440 - VIEWPORT_MARGIN * 2);
  assert.equal(r.x, VIEWPORT_MARGIN);
  assert.equal(r.y, VIEWPORT_MARGIN);
});

test('clampModalRect clamps top-left and bottom-right overflow back into viewport', () => {
  const tl = clampModalRect({ x: -120, y: -50, width: 860, height: 620 }, 1280, 800);
  assert.equal(tl.x, VIEWPORT_MARGIN);
  assert.equal(tl.y, VIEWPORT_MARGIN);

  const br = clampModalRect({ x: 900, y: 500, width: 860, height: 620 }, 1280, 800);
  assert.equal(br.x, 1280 - 860 - VIEWPORT_MARGIN);
  assert.equal(br.y, 800 - 620 - VIEWPORT_MARGIN);
});

test('resizeModalRect enforces minimum size and viewport maximums across edges', () => {
  const start = { x: 200, y: 100, width: 800, height: 550 };

  const shrunk = resizeModalRect(start, -400, -300, 'se', 1440, 900);
  assert.equal(shrunk.width, MIN_MODAL_SIZE.width);
  assert.equal(shrunk.height, MIN_MODAL_SIZE.height);

  const expandedE = resizeModalRect(start, 1000, 500, 'e', 1440, 900);
  assert.equal(expandedE.width, 1440 - 200 - VIEWPORT_MARGIN);
  assert.equal(expandedE.height, start.height);

  const expandedS = resizeModalRect(start, 500, 1000, 's', 1440, 900);
  assert.equal(expandedS.width, start.width);
  assert.equal(expandedS.height, 900 - 100 - VIEWPORT_MARGIN);
});

test('BATCH_PRESETS defines expected pipeline mappings', () => {
  const byKey = new Map(BATCH_PRESETS.map((p) => [p.key, [...p.steps]]));
  assert.deepEqual(byKey.get('transcribe_only'), ['transcribe']);
  assert.deepEqual(byKey.get('transcribe_polish'), ['transcribe', 'polish']);
  assert.deepEqual(byKey.get('full_bilingual'), ['transcribe', 'polish', 'translate', 'export']);
});
