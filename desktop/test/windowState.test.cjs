'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const test = require('node:test');

const {
  isBoundsVisible,
  loadWindowBounds,
  saveWindowBounds,
} = require('../main/windowState.cjs');

function tmpdir() {
  return fs.mkdtempSync(path.join(os.tmpdir(), 'kikusub-winstate-'));
}

const DISPLAYS = [{ workArea: { x: 0, y: 25, width: 1440, height: 875 } }];

test('saveWindowBounds and loadWindowBounds round-trip valid bounds', () => {
  const dir = tmpdir();
  assert.equal(saveWindowBounds(dir, { x: 100, y: 80, width: 1200, height: 780 }), true);
  const loaded = loadWindowBounds(dir, DISPLAYS);
  assert.deepEqual(loaded, { x: 100, y: 80, width: 1200, height: 780 });
});

test('loadWindowBounds returns null when saved window is off-screen', () => {
  const dir = tmpdir();
  saveWindowBounds(dir, { x: 3000, y: 200, width: 1200, height: 780 });
  assert.equal(loadWindowBounds(dir, DISPLAYS), null);
});

test('isBoundsVisible rejects tiny windows or insufficient overlap', () => {
  assert.equal(isBoundsVisible({ x: 100, y: 100, width: 300, height: 300 }, DISPLAYS), false);
  assert.equal(isBoundsVisible({ x: 1420, y: 100, width: 1000, height: 700 }, DISPLAYS), false);
  assert.equal(isBoundsVisible({ x: 1300, y: 100, width: 1000, height: 700 }, DISPLAYS), true);
});
