/**
 * 视频监看区 IINA 风格触控板双指横滑关键帧擦洗单测。
 */

import assert from 'node:assert/strict';
import test from 'node:test';

import {
  KEYFRAME_SEEK_EPSILON,
  TRACKPAD_SCRUB_SIGN,
  createStageTrackpadScrubber,
  formatScrubDelta,
  nearestKeyframeIndex,
  stepDirectionalKeyframe,
} from '../renderer/src/lib/stageTrackpadScrub.ts';

function makeHarness(opts = {}) {
  let time = opts.start ?? 10;
  let playing = opts.playing ?? false;
  let nowMs = 0;
  const duration = opts.duration ?? 120;
  const keyframes = opts.keyframes ?? [];
  const log = {
    begins: 0,
    ends: 0,
    pauses: 0,
    resumes: 0,
    keyframeSeeks: [],
    fallbackSeeks: [],
    commits: [],
    finishes: [],
    huds: [],
  };
  let pendingLanded = null;
  const scrubber = createStageTrackpadScrubber({
    getDuration: () => duration,
    getTime: () => time,
    getPlaying: () => playing,
    getKeyframes: () => keyframes,
    now: () => nowMs,
    onBegin: () => {
      log.begins += 1;
    },
    onEnd: () => {
      log.ends += 1;
    },
    pause: () => {
      playing = false;
      log.pauses += 1;
    },
    resume: () => {
      playing = true;
      log.resumes += 1;
    },
    setTime: (t) => {
      time = t;
    },
    seekKeyframe: (t) => {
      log.keyframeSeeks.push(t);
    },
    seekFallback: (t) => {
      log.fallbackSeeks.push(t);
    },
    commitSeek: (t, onLanded) => {
      log.commits.push(t);
      pendingLanded = onLanded;
    },
    onFinish: (t) => {
      log.finishes.push(t);
    },
    onHud: (hud) => {
      log.huds.push(hud);
    },
  });
  return {
    scrubber,
    log,
    getTime: () => time,
    isPlaying: () => playing,
    advance(ms) {
      nowMs += ms;
    },
    land() {
      const fn = pendingLanded;
      pendingLanded = null;
      fn?.();
    },
  };
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

test('formatScrubDelta 覆盖 <60s / >=60s / >=3600s 且不溢出', () => {
  assert.equal(formatScrubDelta(0), '');
  assert.equal(formatScrubDelta(0.02), '');
  assert.equal(formatScrubDelta(12.44), '+12.4s');
  assert.equal(formatScrubDelta(-3.2), '-3.2s');
  assert.equal(formatScrubDelta(75), '+1:15');
  assert.equal(formatScrubDelta(-124), '-2:04');
  assert.equal(formatScrubDelta(3725), '+1:02:05');
  assert.equal(formatScrubDelta(-3600), '-1:00:00');
});

test('nearestKeyframeIndex 与 stepDirectionalKeyframe 绝不逆向回跳', () => {
  const kfs = [0, 8, 16, 24];
  assert.equal(nearestKeyframeIndex([], 5), -1);
  assert.equal(nearestKeyframeIndex(kfs, 10), 1);

  // 关键体验回归：在 10s 向右微滑 +1s 到 11s，最近关键帧是 8s，但必须返回 null（绝不倒跳！）
  assert.equal(stepDirectionalKeyframe(kfs, 11, 10, 1, 100), null);
  // 越过 16s 后才前进到 16s
  assert.deepEqual(stepDirectionalKeyframe(kfs, 16.5, 10, 1, 100), { time: 16, index: 2 });

  // 左滑时同理：在 14s 左滑到 12s 不跳回 16s
  assert.equal(stepDirectionalKeyframe(kfs, 12, 14, -1, 100), null);
  // 左滑越过 8s 后吸附到 8s
  assert.deepEqual(stepDirectionalKeyframe(kfs, 7.5, 14, -1, 100), { time: 8, index: 1 });
});

test('轴向锁：纵向滑动放行，捏合(ctrlKey)放行，水平滑动消费', () => {
  const h = makeHarness({ keyframes: [0, 5, 10, 15, 20] });
  assert.equal(TRACKPAD_SCRUB_SIGN, -1);
  assert.equal(h.scrubber.onWheel({ deltaX: -20, deltaY: 0, ctrlKey: true }), false);
  assert.equal(h.scrubber.onWheel({ deltaX: 1, deltaY: 12 }), false);
  // 锁定 vertical 后同手势小幅横向偏移也放行
  h.advance(16);
  assert.equal(h.scrubber.onWheel({ deltaX: -8, deltaY: 0 }), false);
  // 超过 idle 间隔后重新锁定为 horizontal
  h.advance(250);
  assert.equal(h.scrubber.onWheel({ deltaX: -20, deltaY: 1 }), true);
  assert.equal(h.scrubber.active, true);
  h.scrubber.cancel();
});

test('右滑跨关键帧时带 +1ms 防跌回偏移，并保持收口落点为 displayedTime', async () => {
  const h = makeHarness({ start: 10, duration: 900, keyframes: [0, 8, 16, 24], playing: true });
  // duration=900 => baseSecPerPx = 0.22; deltaX=-40 => dx=40, speedBoost≈1.833 => dt≈16.1s
  h.scrubber.onWheel({ deltaX: -40, deltaY: 0 });
  assert.equal(h.log.pauses, 1);
  assert.equal(h.log.keyframeSeeks.length, 1);
  assert.ok(
    Math.abs(h.log.keyframeSeeks[0] - (24 + KEYFRAME_SEEK_EPSILON)) < 1e-6,
    '预览关键帧 seek 必须带 +1ms 微前移',
  );
  await sleep(220);
  assert.equal(h.log.commits[0], 24);
  h.land();
  assert.equal(h.log.resumes, 1);
  h.scrubber.cancel();
});

test('大 GOP 内微调未跨过关键帧时，收口精确落到 virtualTime', async () => {
  const h = makeHarness({ start: 10, duration: 120, keyframes: [0, 20, 40] });
  h.scrubber.onWheel({ deltaX: -20, deltaY: 0 });
  assert.equal(h.log.keyframeSeeks.length, 0);
  await sleep(220);
  assert.equal(h.log.commits.length, 1);
  assert.ok(h.log.commits[0] > 10 && h.log.commits[0] < 20);
  h.scrubber.cancel();
});

test('惯性尾段衰减截断并进 cooldown 吸收尾帧，方向反转立即唤醒', () => {
  const h = makeHarness({ start: 10, duration: 900, keyframes: [0, 8, 16, 24, 32] });
  assert.equal(h.scrubber.onWheel({ deltaX: -20, deltaY: 0 }), true);
  // 连续 4 帧低幅衰减 -> 自动 finish(true) 进入 cooldown
  for (const dx of [-0.9, -0.8, -0.6, -0.4]) {
    h.advance(16);
    assert.equal(h.scrubber.onWheel({ deltaX: dx, deltaY: 0 }), true);
  }
  assert.equal(h.scrubber.active, false);
  assert.equal(h.log.commits.length, 1);

  // 同向微弱尾帧被吸收，不重开会话
  h.advance(16);
  assert.equal(h.scrubber.onWheel({ deltaX: -0.3, deltaY: 0 }), true);
  assert.equal(h.scrubber.active, false);

  // 反向发力 -> 立即唤醒新会话
  h.advance(16);
  assert.equal(h.scrubber.onWheel({ deltaX: 10, deltaY: 0 }), true);
  assert.equal(h.scrubber.active, true);
  h.scrubber.cancel();
});

test('cancel() 阻断在途 onLanded 回调，不误拉起播放', async () => {
  const h = makeHarness({ start: 10, duration: 120, keyframes: [0, 5, 10, 15], playing: true });
  h.scrubber.onWheel({ deltaX: -15, deltaY: 0 });
  await sleep(220);
  assert.equal(h.log.commits.length, 1);
  h.scrubber.cancel();
  h.land();
  assert.equal(h.log.resumes, 0);
});
