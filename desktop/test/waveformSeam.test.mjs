import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

import { paintSeamHandle } from '../renderer/src/lib/waveformDraw.ts';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(__dirname, '../..');

function createMockCtx() {
  const rects = [];
  return {
    fillStyle: '',
    globalAlpha: 1,
    rects,
    fillRect(x, y, w, h) {
      rects.push({ x, y, w, h, fillStyle: this.fillStyle, alpha: this.globalAlpha });
    },
  };
}

test('paintSeamHandle draws center line + 2 symmetric grips and resets globalAlpha', () => {
  const ctxIdle = createMockCtx();
  paintSeamHandle(ctxIdle, 120.4, 40, 17, '#3b82f6', false);
  assert.equal(ctxIdle.rects.length, 3);
  assert.equal(ctxIdle.rects[0].w, 2);
  assert.equal(ctxIdle.globalAlpha, 1);

  const ctxActive = createMockCtx();
  paintSeamHandle(ctxActive, 120.4, 40, 17, '#3b82f6', true);
  assert.equal(ctxActive.rects.length, 3);
  assert.equal(ctxActive.rects[0].w, 2.5);
  assert.equal(ctxActive.globalAlpha, 1);
});

test('paintSeamHandle skips safely when x is NaN or laneHeight <= 6', () => {
  const ctx1 = createMockCtx();
  paintSeamHandle(ctx1, Number.NaN, 40, 17, '#3b82f6', false);
  assert.equal(ctx1.rects.length, 0);

  const ctx2 = createMockCtx();
  paintSeamHandle(ctx2, 100, 40, 6, '#3b82f6', true);
  assert.equal(ctx2.rects.length, 0);
});

test('source regression guards for waveform seam wiring and legacy bug fixes', () => {
  const paintSrc = fs.readFileSync(
    path.join(repoRoot, 'desktop/renderer/src/lib/waveformPaint.ts'),
    'utf8',
  );
  assert.match(paintSrc, /seamTime:\s*number \| null/);
  assert.match(paintSrc, /seamActive:\s*boolean/);
  assert.match(paintSrc, /paintSeamHandle\(/);

  const canvasSrc = fs.readFileSync(
    path.join(repoRoot, 'desktop/renderer/src/lib/waveformCanvas.ts'),
    'utf8',
  );
  assert.match(canvasSrc, /seamTime\?:\s*number \| null/);
  assert.match(canvasSrc, /seamActive\?:\s*boolean/);

  const trackSrc = fs.readFileSync(
    path.join(repoRoot, 'desktop/renderer/src/components/review/ReviewWaveTrack.svelte'),
    'utf8',
  );
  assert.match(trackSrc, /onpointercancel/);

  const viewSrc = fs.readFileSync(
    path.join(repoRoot, 'desktop/renderer/src/views/ReviewView.svelte'),
    'utf8',
  );
  assert.doesNotMatch(viewSrc, /Math\.max\(110,/);
  assert.match(viewSrc, /onpointercancel=\{onWavePointerCancel\}/);
  assert.match(viewSrc, /onselectionresize=\{\(edge,\s*e\)\s*=>\s*\{[\s\S]*?e\.button\s*!==\s*0[\s\S]*?setPointerCapture/);
});
