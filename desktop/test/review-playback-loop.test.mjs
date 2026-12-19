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
  bindVideoFramePump,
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
    seeking: overrides.seeking ? () => true : undefined,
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

test('出点自动停：playing 立刻归零（否则切页守卫会把暂停的视频重新拉起来）', () => {
  const video = fakeVideo({ currentTime: 30 });
  const { tracker, play } = makeTracker({ video });
  play.stopAt = 30;
  play.playing = true;
  play.stalled = true;
  tracker.step();
  assert.equal(video.paused, true);
  assert.equal(play.playing, false, '镜像必须归零');
  assert.equal(play.stalled, false);
  assert.equal(play.stopAt, 0);
});

test('出点自动停不许直写 currentTime（绕过闸门会让下一次试听被判「落点没变」）', () => {
  const video = fakeVideo({ currentTime: 29.996 });
  const { tracker, play } = makeTracker({ video });
  play.stopAt = 30;
  play.playing = true;
  tracker.step();
  assert.equal(video.currentTime, 29.996, '本来就贴着出点，不需要再写一次');
});

test('有在途 seek 时不判停：刚点下的试听不会被立刻掐掉', () => {
  // 位置还在上一处（出点之后），seek 正在路上
  const video = fakeVideo({ currentTime: 45 });
  const { tracker, play } = makeTracker({ video, seeking: true });
  play.stopAt = 30;
  play.playing = true;
  tracker.step();
  assert.equal(video.paused, false, 'seek 还没落地，不能判停');
  assert.equal(play.stopAt, 30, 'stopAt 也不能被清掉');
  assert.equal(play.playing, true);
});

test('seek 落地后（busy 结束）下一帧照常判停', () => {
  const video = fakeVideo({ currentTime: 30 });
  const { tracker, play } = makeTracker({ video });
  play.stopAt = 30;
  play.playing = true;
  tracker.step();
  assert.equal(video.paused, true);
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

// ---------------------------------------------------------------- Audio-First 前后台恢复（2026-12-13 Q3）
//
// 现场：切去 Chrome 再 ⌘Tab 切回来，经常听出「某一个音被重复播放」——根因是旧代码
// 在 onForeground 写了 `node.currentTime += 0.001` 冲刷了音频管线。
// 这里锁死五条：
//   1. 切后台任意时长回来，绝不写入 `currentTime`（seeking 写入次数恒为 0）；
//   2. 纯音频（totalVideoFrames 恒为 0 / 无 getVideoPlaybackQuality）回来同样绝不写 `currentTime`；
//   3. 被系统暂停过仍会重新起播，但同样绝不写 `currentTime`；
//   4. 离开前是暂停、或 `bgPlaying` 消费后多出 focus 事件，绝不自动起播；
//   5. 回前台通知看门狗重置基线、唤醒帧泵，解绑后一个监听器都不留。

function fakeHost(hidden = false) {
  const listeners = new Map();
  return {
    hidden,
    addEventListener(type, fn) {
      if (!listeners.has(type)) listeners.set(type, new Set());
      listeners.get(type).add(fn);
    },
    removeEventListener(type, fn) {
      listeners.get(type)?.delete(fn);
    },
    emit(type) {
      for (const fn of [...(listeners.get(type) ?? [])]) fn();
    },
    count(type) {
      return listeners.get(type)?.size ?? 0;
    },
    total() {
      let n = 0;
      for (const set of listeners.values()) n += set.size;
      return n;
    },
  };
}

function fakeNode(overrides = {}) {
  const host = fakeHost();
  let time = overrides.currentTime ?? 10;
  let seeks = 0;
  const node = {
    ...host,
    readyState: 4,
    error: null,
    paused: false,
    ended: false,
    duration: 100,
    frames: 0,
    plays: 0,
    get seeks() {
      return seeks;
    },
    get currentTime() {
      return time;
    },
    set currentTime(v) {
      time = v;
      seeks += 1;
    },
    getVideoPlaybackQuality() {
      return { totalVideoFrames: node.frames };
    },
    play() {
      node.plays += 1;
      node.paused = false;
      return Promise.resolve();
    },
    ...overrides,
  };
  if ('currentTime' in overrides) {
    // 保留 getter/setter 计数能力，只覆写初始值
    Object.defineProperty(node, 'currentTime', {
      get: () => time,
      set: (v) => {
        time = v;
        seeks += 1;
      },
      enumerable: true,
      configurable: true,
    });
  }
  return node;
}

function fakePump() {
  const pump = {
    kicks: 0,
    stopped: 0,
    running: false,
    frames: 0,
    kick() {
      pump.kicks += 1;
    },
    stop() {
      pump.stopped += 1;
    },
  };
  return pump;
}

/** 接管 Date.now，模拟离开任意时长。 */
function withClock(startMs) {
  const real = Date.now;
  let now = startMs;
  Date.now = () => now;
  return {
    advance(ms) {
      now += ms;
    },
    restore() {
      Date.now = real;
    },
  };
}

test('后台 30 秒回来：被系统暂停过就重新起播，但绝不写 currentTime（0 次 seek）', () => {
  const clock = withClock(1_000_000);
  try {
    const node = fakeNode();
    const pump = fakePump();
    const vis = fakeHost(false);
    const win = fakeHost(false);
    bindVideoFramePump(node, pump, vis, win);

    vis.hidden = true;
    vis.emit('visibilitychange'); // 进后台，此刻还在播
    node.paused = true; // 系统随后把播放暂停了
    clock.advance(30_000);
    vis.hidden = false;
    vis.emit('visibilitychange'); // 回前台

    assert.equal(node.plays, 1, '必须重新起播');
    assert.equal(node.seeks, 0, 'Audio-First：回前台绝不写 currentTime');
    assert.equal(node.currentTime, 10);
    assert.ok(pump.kicks > 0, '回前台要唤醒帧泵');
  } finally {
    clock.restore();
  }
});

test('P-R2 回归：切后台任意时长（400ms / 3s / 30s / 5min），视频与纯音频回来 seek 次数恒为 0', () => {
  const clock = withClock(1_500_000);
  try {
    for (const cfg of [
      { label: '视频继续解码', framesAfter: 62 },
      { label: '视频被遮挡帧数未涨', framesAfter: 0 },
      { label: '纯音频 totalVideoFrames=0', framesAfter: 0, videoWidth: 0 },
      { label: '纯音频无 getVideoPlaybackQuality', framesAfter: 0, getVideoPlaybackQuality: undefined },
    ]) {
      for (const awayMs of [400, 3_000, 30_000, 300_000]) {
        const node = fakeNode(cfg);
        const pump = fakePump();
        const vis = fakeHost(false);
        const win = fakeHost(false);
        bindVideoFramePump(node, pump, vis, win);

        win.emit('blur');
        vis.hidden = true;
        vis.emit('visibilitychange');
        node.frames = cfg.framesAfter;
        clock.advance(awayMs);
        vis.hidden = false;
        vis.emit('visibilitychange');
        win.emit('focus');

        assert.equal(node.seeks, 0, `${cfg.label} 离开 ${awayMs}ms 回来不许写 currentTime`);
        assert.equal(node.plays, 0, '本来就在播，不需要再 play()');
      }
    }
  } finally {
    clock.restore();
  }
});

test('blur 之后系统暂停再发 visibilitychange(hidden)：不覆盖最初的 bgPlaying，回前台仍能续播', () => {
  const node = fakeNode();
  const pump = fakePump();
  const vis = fakeHost(false);
  const win = fakeHost(false);
  bindVideoFramePump(node, pump, vis, win);

  win.emit('blur'); // 离开时正在播
  node.paused = true; // 窗口被遮挡后系统暂停
  vis.hidden = true;
  vis.emit('visibilitychange');

  vis.hidden = false;
  vis.emit('visibilitychange');
  win.emit('focus');

  assert.equal(node.plays, 1, 'blur 时在播，回来应恢复播放');
  assert.equal(node.seeks, 0, '恢复播放时不写 currentTime');
});

test('回前台通知停滞看门狗重置基线', () => {
  const node = fakeNode();
  const pump = fakePump();
  const vis = fakeHost(false);
  const win = fakeHost(false);
  let restarts = 0;
  bindVideoFramePump(node, pump, vis, win, { onForeground: () => (restarts += 1) });

  vis.hidden = true;
  vis.emit('visibilitychange');
  vis.hidden = false;
  vis.emit('visibilitychange');
  assert.equal(restarts, 1);
  assert.equal(node.seeks, 0);
});

test('blur / focus 与 visibilitychange 同效；离开前是暂停就绝不起播', () => {
  const clock = withClock(3_000_000);
  try {
    const node = fakeNode({ paused: true });
    const pump = fakePump();
    const vis = fakeHost(false);
    const win = fakeHost(false);
    bindVideoFramePump(node, pump, vis, win);

    win.emit('blur');
    clock.advance(30_000);
    win.emit('focus');

    assert.equal(node.plays, 0, '离开前是暂停的，回来不许自动起播');
    assert.equal(node.seeks, 0);
  } finally {
    clock.restore();
  }
});

test('bgPlaying 消费后清零：多出来的 focus 事件不会把暂停的播放器拉起来', () => {
  const clock = withClock(4_000_000);
  try {
    const node = fakeNode();
    const pump = fakePump();
    const vis = fakeHost(false);
    const win = fakeHost(false);
    bindVideoFramePump(node, pump, vis, win);

    // 一次完整的「后台 5s → 回前台」：本来在播，0 play、0 seek
    vis.hidden = true;
    vis.emit('visibilitychange');
    clock.advance(5_000);
    vis.hidden = false;
    vis.emit('visibilitychange');
    assert.equal(node.plays, 0);
    assert.equal(node.seeks, 0);

    // 回前台后用户手动暂停，此时又来一次 focus（没有新的 blur）：绝不能自动起播
    node.paused = true;
    node.emit('pause');
    win.emit('focus');
    assert.equal(node.plays, 0, 'bgPlaying 没清零就会在这里把暂停的播放器拉起来');
  } finally {
    clock.restore();
  }
});

test('解绑后 node / document / window 上一个监听器都不留，并停掉帧泵', () => {
  const node = fakeNode();
  const pump = fakePump();
  const vis = fakeHost(false);
  const win = fakeHost(false);
  const unbind = bindVideoFramePump(node, pump, vis, win);
  assert.ok(node.total() > 0);
  unbind();
  assert.equal(node.total(), 0);
  assert.equal(vis.total(), 0, 'visibilitychange 必须解绑');
  assert.equal(win.total(), 0, 'blur / focus 必须解绑（原草案漏了 focus 泄漏）');
  assert.equal(pump.stopped, 1);
});

// ---------------------------------------------------------------- 状态不许说谎（C2 §2.4.4 治 D）

function stalledTracker(video, play) {
  return createPlayheadTracker({
    stepPan: () => {},
    getVideo: () => video,
    scrubActive: () => false,
    play,
    follow: () => false,
    getView: () => ({ start: 0, span: 100 }),
    setViewStart: () => {},
    duration: () => 600,
    clampView: (start) => ({ start }),
  });
}

test('缓冲中（readyState === 1）：playing 保持 true，stalled 置 true（按钮不许翻成暂停）', () => {
  const play = { time: 5, playing: false, stopAt: 0, stalled: false };
  stalledTracker(fakeVideo({ readyState: 1, currentTime: 5 }), play).step();
  assert.equal(play.playing, true, 'readyState 1 只是缓冲，<video> 并没有暂停');
  assert.equal(play.stalled, true);
  assert.equal(play.time, 5, '缓冲时不用滞后的 currentTime 拽播放头');
});

test('readyState === 0（代理没压好）：playing 与 stalled 都为 false，不许谎称在播', () => {
  const play = { time: 33, playing: true, stopAt: 0, stalled: true };
  stalledTracker(fakeVideo({ readyState: 0, currentTime: 0 }), play).step();
  assert.equal(play.playing, false);
  assert.equal(play.stalled, false);
  assert.equal(play.time, 33);
});

test('正常播放：stalled 为 false', () => {
  const play = { time: 0, playing: false, stopAt: 0, stalled: true };
  stalledTracker(fakeVideo({ readyState: 4, currentTime: 8 }), play).step();
  assert.equal(play.playing, true);
  assert.equal(play.stalled, false);
  assert.equal(play.time, 8);
});

test('play 上没声明 stalled 的旧夹具不炸（可选字段）', () => {
  const play = { time: 0, playing: false, stopAt: 0 };
  stalledTracker(fakeVideo({ readyState: 1, currentTime: 2 }), play).step();
  assert.equal(play.playing, true);
  assert.equal('stalled' in play, false, '不该给旧夹具凭空加字段');
});

test('原生 video.seeking === true 时（即使 seekGate.busy === false）绝不触发 onPlayingTick', () => {
  const play = { time: 5, playing: false, stopAt: 0 };
  let ticks = 0;
  const tracker = createPlayheadTracker({
    stepPan: () => {},
    getVideo: () => fakeVideo({ readyState: 4, currentTime: 5, seeking: true }),
    scrubActive: () => false,
    play,
    follow: () => false,
    getView: () => ({ start: 0, span: 100 }),
    setViewStart: () => {},
    duration: () => 600,
    clampView: (start) => ({ start }),
    seeking: () => false,
    onPlayingTick: () => {
      ticks += 1;
      return false;
    },
  });
  tracker.step();
  assert.equal(ticks, 0, '原生解码器在途 seeking 期间不得触发浓缩跳句回调');
});
