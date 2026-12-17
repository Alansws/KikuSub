import test from 'node:test';
import assert from 'node:assert/strict';

import { evaluateCondensedStep } from '../renderer/src/lib/condensedPlayback.ts';

const cues = [
  { id: 'c1', start: 1.0, end: 3.0 },
  { id: 'c2', start: 6.0, end: 8.5 },
];

test('skipSilence seeks over silence gap > 0.6s to next cue - 0.1s', () => {
  const res = evaluateCondensedStep({
    time: 3.2,
    lastTime: 3.1,
    cues,
    skipSilence: true,
    autoPauseAfterCue: false,
    pausedCueId: null,
  });
  assert.equal(res.action, 'seek');
  assert.ok(Math.abs(res.target - 5.9) < 1e-6);
});

test('skipSilence does not seek while inside a cue or when gap <= 0.6s', () => {
  const inside = evaluateCondensedStep({
    time: 2.0,
    lastTime: 1.9,
    cues,
    skipSilence: true,
    autoPauseAfterCue: false,
    pausedCueId: null,
  });
  assert.equal(inside.action, 'none');

  const shortGap = evaluateCondensedStep({
    time: 5.5,
    lastTime: 5.4,
    cues,
    skipSilence: true,
    autoPauseAfterCue: false,
    pausedCueId: null,
  });
  assert.equal(shortGap.action, 'none');
});

test('autoPauseAfterCue pauses once at cue end and avoids re-pausing same cue', () => {
  const pauseRes = evaluateCondensedStep({
    time: 3.01,
    lastTime: 2.95,
    cues,
    skipSilence: false,
    autoPauseAfterCue: true,
    pausedCueId: null,
  });
  assert.equal(pauseRes.action, 'pause');
  assert.equal(pauseRes.cueId, 'c1');
  assert.equal(pauseRes.stopAt, 3.0);

  const resumedSameCue = evaluateCondensedStep({
    time: 3.03,
    lastTime: 3.01,
    cues,
    skipSilence: false,
    autoPauseAfterCue: true,
    pausedCueId: 'c1',
  });
  assert.equal(resumedSameCue.action, 'none');
});
