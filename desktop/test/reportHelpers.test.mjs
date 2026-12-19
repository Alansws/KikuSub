import assert from 'node:assert/strict';
import test from 'node:test';

import {
  cpsHealthLabel,
  formatElapsedSeconds,
  formatPercent,
  formatRtfSpeed,
  readinessTone,
} from '../renderer/src/lib/reportHelpers.ts';

test('readinessTone maps all statuses and unknown fallback', () => {
  assert.equal(readinessTone('ready').tone, 'ok');
  assert.equal(readinessTone('ready_with_notes').tone, 'warn');
  assert.equal(readinessTone('needs_fix').tone, 'danger');
  assert.equal(readinessTone('empty').tone, 'muted');
  assert.equal(readinessTone(undefined).tone, 'muted');
});

test('formatRtfSpeed handles null, zero, and valid speedX', () => {
  assert.equal(formatRtfSpeed(17.24, 94.2), '1分34秒 · 17.2× 实时');
  assert.equal(formatRtfSpeed(null, 45), '45秒');
  assert.equal(formatRtfSpeed(0, 45), '45秒');
  assert.equal(formatRtfSpeed(undefined, 0), '—');
  assert.equal(formatRtfSpeed(Number.NaN, 30), '30秒');
  assert.equal(formatElapsedSeconds(3665), '1小时1分5秒');
});

test('cpsHealthLabel categorizes speech speed ranges', () => {
  assert.equal(cpsHealthLabel(0), '—');
  assert.equal(cpsHealthLabel(-1), '—');
  assert.equal(cpsHealthLabel(3.2), '偏慢');
  assert.equal(cpsHealthLabel(4.5), '舒适');
  assert.equal(cpsHealthLabel(8.5), '舒适');
  assert.equal(cpsHealthLabel(9.1), '偏快');
});

test('formatPercent clamps and formats ratios safely', () => {
  assert.equal(formatPercent(null), '—');
  assert.equal(formatPercent(undefined), '—');
  assert.equal(formatPercent(0.895), '89.5%');
  assert.equal(formatPercent(1.2), '100.0%');
  assert.equal(formatPercent(-0.1), '0.0%');
});
