/**
 * 播放头帧泵（内存生命周期专项 Phase 2）。
 *
 * 现场事实：核对台原先在 `bindVideo` 里 `requestAnimationFrame(tick)` 自循环，
 * 暂停、切到别的 Tab（`App.svelte` 是 Keep-Alive，组件永不卸载）、窗口最小化之后
 * 照样 60fps 空转，叠加 `backgroundThrottling: false` 就是 170% CPU。
 *
 * 这里用**假时钟**驱动纯逻辑，看守四件事：
 * 1. 条件不成立时 `kick()` 不排帧（0fps）；
 * 2. 条件消失后循环自己停转，不会再多跑一帧；
 * 3. 重复 `kick()` 不叠加循环；
 * 4. 播放头推导：暂停时不写 `play.time`、`stopAt` 到点就停、放大后跟随平移。
 */

import assert from 'node:assert/strict';
import test from 'node:test';

import {
  createFramePump,
  createPlayheadTracker,
  needsPlaybackFrames,
} from '../renderer/src/lib/reviewPlaybackLoop.ts';

/** 假 rAF：手动 `flush()` 推进一帧。 */
function fakeRaf() {
  let next = 1;
  const pending = new Map();
  return {
    request: (cb) => {
      const id = next;
      next += 1;
      pending.set(id, cb);
      return id;
    },
    cancel: (id) => {
      pending.delete(id);
    },
    get size() {
      return pending.size;
    },
    flush() {
      const batch = [...pending.entries()];
      pending.clear();
      for (const [, cb] of batch) cb(0);
      return batch.length;
    },
  };
}

function fakeVideo(overrides = {}) {
  return {
    readyState: 4,
    error: null,
    paused: false,
    ended: false,
    currentTime: 12.5,
    pause() {
      this.paused = true;
    },
    ...overrides,
  };
}

test('条件不成立时 kick() 不排帧（暂停且没在擦洗 → 0fps）', () => {
  const raf = fakeRaf();
  const pump = createFramePump({
    shouldRun: () => false,
    frame: () => {
      throw new Error('不该跑到这里');
    },
    request: raf.request,
    cancel: raf.cancel,
  });
  pump.kick();
  assert.equal(raf.size, 0);
  assert.equal(pump.running, false);
  assert.equal(pump.frames, 0);
});

test('条件消失后循环自己停转，只多跑最后一帧', () => {
  const raf = fakeRaf();
  let playing = true;
  const pump = createFramePump({
    shouldRun: () => playing,
    frame: () => {},
    request: raf.request,
    cancel: raf.cancel,
  });
  pump.kick();
  assert.equal(raf.size, 1);
  raf.flush();
  assert.equal(pump.frames, 1);
  assert.equal(raf.size, 1, '还在播就继续排帧');

  playing = false;
  raf.flush(); // 这一帧跑完后 shouldRun() 为 false → 不再排帧
  assert.equal(pump.frames, 2);
  assert.equal(raf.size, 0);
  assert.equal(pump.running, false);
});

test('重复 kick() 不会叠加循环', () => {
  const raf = fakeRaf();
  const pump = createFramePump({
    shouldRun: () => true,
    frame: () => {},
    request: raf.request,
    cancel: raf.cancel,
  });
  pump.kick();
  pump.kick();
  pump.kick();
  assert.equal(raf.size, 1, '同一时刻只能有一帧在排队');
});

test('stop() 立刻取消已排队的帧', () => {
  const raf = fakeRaf();
  const pump = createFramePump({
    shouldRun: () => true,
    frame: () => {},
    request: raf.request,
    cancel: raf.cancel,
  });
  pump.kick();
  pump.stop();
  assert.equal(raf.size, 0);
  raf.flush();
  assert.equal(pump.frames, 0);
});

test('needsPlaybackFrames：擦洗 / 播放 / 隐藏 的组合', () => {
  const video = fakeVideo();
  assert.equal(needsPlaybackFrames({ scrubbing: true, video, stopAt: 0, hidden: true }), true, '擦洗永远要帧');
  assert.equal(needsPlaybackFrames({ scrubbing: false, video, stopAt: 0, hidden: false }), true);
  assert.equal(
    needsPlaybackFrames({ scrubbing: false, video, stopAt: 0, hidden: true }),
    false,
    '窗口隐藏且没在擦洗 → 不排帧',
  );
  const paused = fakeVideo({ paused: true });
  assert.equal(needsPlaybackFrames({ scrubbing: false, video: paused, stopAt: 0, hidden: false }), false);
  assert.equal(
    needsPlaybackFrames({ scrubbing: false, video: paused, stopAt: 0, hidden: false }),
    false,
    '暂停态不该空转',
  );
});

function makeTracker(overrides = {}) {
  const play = { time: 0, playing: false, stopAt: 0 };
  const view = { start: 0, span: 100 };
  const calls = { pan: 0, views: [] };
  const tracker = createPlayheadTracker({
    stepPan: () => {
      calls.pan += 1;
    },
    getVideo: () => overrides.video ?? fakeVideo(),
    scrubActive: () => Boolean(overrides.scrubbing),
    play,
    follow: () => Boolean(overrides.follow),
    getView: () => ({ ...view }),
    setViewStart: (start) => {
      calls.views.push(start);
      view.start = start;
    },
    duration: () => overrides.duration ?? 600,
    clampView: (start, span) => ({ start: Math.max(0, Math.min(start, 600 - span)) }),
  });
  return { tracker, play, view, calls };
}

test('播放中：用 video.currentTime 驱动 play.time', () => {
  const { tracker, play, calls } = makeTracker();
  tracker.step();
  assert.equal(calls.pan, 1, '拖到边缘的自动推进每帧都要走');
  assert.equal(play.time, 12.5);
  assert.equal(play.playing, true);
});

test('擦洗期间不拿滞后的 currentTime 拽回 play.time', () => {
  const { tracker, play } = makeTracker({ scrubbing: true });
  play.time = 40;
  tracker.step();
  assert.equal(play.time, 40, 'seek 未落盘时 currentTime 是滞后的');
  assert.equal(play.playing, true);
});

test('readyState < 2（代理没压好）时不写 play.time，只把 playing 置 false', () => {
  const { tracker, play } = makeTracker({ video: fakeVideo({ readyState: 0 }) });
  play.time = 33;
  tracker.step();
  assert.equal(play.time, 33);
  assert.equal(play.playing, false);
});

test('播到 stopAt 自动暂停并清掉 stopAt', () => {
  const { tracker, play } = makeTracker({ video: fakeVideo({ currentTime: 30 }) });
  play.stopAt = 30;
  play.playing = true;
  tracker.step();
  assert.equal(play.time, 30);
  assert.equal(play.stopAt, 0);
});

test('放大后跟随：播放头出窗就平移视窗', () => {
  const { tracker, view, calls } = makeTracker({
    follow: true,
    duration: 600,
    video: fakeVideo({ currentTime: 95 }),
  });
  view.span = 100;
  view.start = 0;
  tracker.step();
  assert.equal(calls.views.length, 1, '落点 95 - 15 = 80');
  assert.equal(view.start, 80);
});
