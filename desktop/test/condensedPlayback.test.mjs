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

test('skipSilence does not jump over overlapping bilingual cues', () => {
  const overlapCues = [
    { id: 'c1', start: 1.0, end: 4.5 },
    { id: 'c2', start: 1.0, end: 2.2 },
    { id: 'c3', start: 8.0, end: 9.5 },
  ];
  const res = evaluateCondensedStep({
    time: 3.0,
    lastTime: 2.9,
    cues: overlapCues,
    skipSilence: true,
    autoPauseAfterCue: false,
    pausedCueId: null,
  });
  assert.equal(res.action, 'none');
});

test('binary search path handles 1000+ cues accurately for silence skip and auto-pause', () => {
  const manyCues = [];
  for (let i = 0; i < 1200; i += 1) {
    const start = i * 5 + 1;
    manyCues.push({ id: `m${i}`, start, end: start + 2 });
  }
  // 在第 750 句（start=3751, end=3753）与第 751 句（start=3756）之间的静音段
  const seekRes = evaluateCondensedStep({
    time: 3753.4,
    lastTime: 3753.3,
    cues: manyCues,
    skipSilence: true,
    autoPauseAfterCue: false,
    pausedCueId: null,
  });
  assert.equal(seekRes.action, 'seek');
  assert.ok(Math.abs(seekRes.target - 3755.9) < 1e-6);

  // 刚越过第 750 句末尾触发自动暂停
  const pauseRes = evaluateCondensedStep({
    time: 3753.01,
    lastTime: 3752.95,
    cues: manyCues,
    skipSilence: true,
    autoPauseAfterCue: true,
    pausedCueId: null,
  });
  assert.equal(pauseRes.action, 'pause');
  assert.equal(pauseRes.cueId, 'm750');
});

test('autoPauseAfterCue + skipSilence pauses at cue end first, then skips silence after resume', () => {
  const pauseRes = evaluateCondensedStep({
    time: 3.01,
    lastTime: 2.95,
    cues,
    skipSilence: true,
    autoPauseAfterCue: true,
    pausedCueId: null,
  });
  assert.equal(pauseRes.action, 'pause');
  assert.equal(pauseRes.cueId, 'c1');

  const afterResume = evaluateCondensedStep({
    time: 3.3,
    lastTime: 3.2,
    cues,
    skipSilence: true,
    autoPauseAfterCue: true,
    pausedCueId: 'c1',
  });
  assert.equal(afterResume.action, 'seek');
  assert.ok(Math.abs(afterResume.target - 5.9) < 1e-6);
});
