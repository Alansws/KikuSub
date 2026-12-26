/**
 * 单飞 seek 闸门（C2 §2.4.1 治 A）。
 *
 * 锁死四件事：
 *   1. 连点 40 次章节只产生 2 次 seek（在途 1 次 + 落最新 pending 1 次），落点精确；
 *   2. `seeked` 永不触发时 150ms 超时也必须把 pending 落下去（不能永久 inflight）；
 *   3. 逐帧步进（0.033s / 0.017s）绝不被去重阈值吞掉；
 *   4. 节流只作用于擦洗中段，显式跳转永远立即落点；dispose 之后不再写、不留监听器。
 *
 * 2026-12-12 第二批追加两条（现场 bug 的根因）：
 *   5. 去重要与 DOM 对账：位置被别处挪走后，同一个目标必须重新落点；
 *   6. `onLanded` 的兑现时机：`seeked` / 超时 / 去重命中各一次，cancel 时一次都不许有。
 */

import assert from 'node:assert/strict';
import test from 'node:test';

import {
  DEFAULT_EXACT_TIMEOUT_MS,
  DEFAULT_TIMEOUT_MS,
  SEEK_EPSILON,
  createSeekGate,
} from '../renderer/src/lib/seekGate.ts';

/** 极简 `<video>` 替身：只实现闸门用到的三样（currentTime / duration / seeked）。 */
function fakeVideo(duration = 100) {
  const listeners = new Map();
  let time = 0;
  const writes = [];
  return {
    duration,
    paused: true,
    ended: false,
    readyState: 4,
    writes,
    get currentTime() {
      return time;
    },
    set currentTime(v) {
      time = v;
      writes.push(v);
    },
    addEventListener(type, fn) {
      if (!listeners.has(type)) listeners.set(type, new Set());
      listeners.get(type).add(fn);
    },
    removeEventListener(type, fn) {
      listeners.get(type)?.delete(fn);
    },
    listenerCount(type) {
      return listeners.get(type)?.size ?? 0;
    },
    /** 模拟浏览器 seek 完成。 */
    seeked() {
      for (const fn of [...(listeners.get('seeked') ?? [])]) fn();
    },
  };
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

test('无在途 seek 时立即写，且夹紧在 [0, duration]', () => {
  const el = fakeVideo(100);
  const gate = createSeekGate({ getVideo: () => el });
  gate.request(12.5, { exact: true });
  assert.deepEqual(el.writes, [12.5]);
  assert.equal(gate.inflight, true);
  gate.request(500, { exact: true }); // 超片尾：夹到 duration
  el.seeked();
  assert.deepEqual(el.writes, [12.5, 100]);
  gate.dispose();
});

test('连点 40 次章节：只写 2 次，落点是最后一次的精确值', () => {
  const el = fakeVideo();
  const gate = createSeekGate({ getVideo: () => el });
  for (let i = 1; i <= 40; i += 1) gate.request(i * 0.5, { exact: true });
  // 在途 1 次，其余 39 次只覆盖 pending
  assert.equal(el.writes.length, 1);
  assert.equal(el.writes[0], 0.5);
  assert.equal(gate.pending, 20);
  el.seeked();
  assert.deepEqual(el.writes, [0.5, 20]);
  assert.equal(gate.pending, null);
  assert.equal(gate.inflight, true);
  gate.dispose();
});

test('seeked 永不触发：超时后照样落最新 pending，不会永久 inflight', async () => {
  const el = fakeVideo();
  const gate = createSeekGate({ getVideo: () => el, timeoutMs: 10 });
  gate.request(3, { exact: true });
  gate.request(9, { exact: true });
  assert.deepEqual(el.writes, [3]);
  await sleep(30);
  assert.deepEqual(el.writes, [3, 9], '超时兜底必须把 pending 落下去');
  assert.equal(gate.pending, null);
  gate.dispose();
});

test('逐帧步进不被吞：一帧 0.033s / 0.017s 都必须真的写', () => {
  const el = fakeVideo();
  const gate = createSeekGate({ getVideo: () => el });
  gate.request(10, { exact: true });
  el.seeked();
  gate.request(10 + 1 / 30, { exact: true });
  el.seeked();
  gate.request(10 + 1 / 30 + 1 / 60, { exact: true });
  assert.equal(el.writes.length, 3);
  assert.ok(Math.abs(el.writes[1] - (10 + 1 / 30)) < 1e-9);
  assert.ok(SEEK_EPSILON < 1 / 60, '去重阈值必须小于 60fps 一帧');
  gate.dispose();
});

test('与上一次落点几乎相同（< 0.004）不重复写', () => {
  const el = fakeVideo();
  const gate = createSeekGate({ getVideo: () => el });
  gate.request(10, { exact: true });
  el.seeked();
  gate.request(10.002, { exact: true });
  assert.equal(el.writes.length, 1);
  gate.request(10.01, { exact: true });
  assert.equal(el.writes.length, 2);
  gate.dispose();
});

test('擦洗中段受节流：紧跟的第二次请求延后落点，最终值仍是最后那个', async () => {
  const el = fakeVideo();
  const gate = createSeekGate({ getVideo: () => el, minIntervalMs: 20 });
  gate.request(1);
  el.seeked();
  gate.request(2); // 距上次写入太近 → 进节流窗口
  assert.deepEqual(el.writes, [1]);
  gate.request(3); // 覆盖 pending
  await sleep(40);
  assert.deepEqual(el.writes, [1, 3], '节流窗口到点后只落最新值');
  gate.dispose();
});

test('显式跳转绕过节流：紧跟着的 exact 请求立即落点', () => {
  const el = fakeVideo();
  const gate = createSeekGate({ getVideo: () => el, minIntervalMs: 5000 });
  gate.request(1);
  el.seeked();
  gate.request(7, { exact: true });
  assert.deepEqual(el.writes, [1, 7], '点了章节就必须立刻动，不能等 5 秒节流');
  gate.dispose();
});

test('cancel 清 pending 且不再写；在途标记复位', async () => {
  const el = fakeVideo();
  const gate = createSeekGate({ getVideo: () => el, timeoutMs: 10 });
  gate.request(1, { exact: true });
  gate.request(5, { exact: true });
  gate.cancel();
  assert.equal(gate.pending, null);
  assert.equal(gate.inflight, false);
  assert.equal(el.listenerCount('seeked'), 0, 'cancel 必须解绑 seeked');
  await sleep(30);
  assert.deepEqual(el.writes, [1], 'cancel 之后超时也不能再落点');
  gate.dispose();
});

test('dispose 之后 request 无效，监听器与定时器全部回收', async () => {
  const el = fakeVideo();
  const gate = createSeekGate({ getVideo: () => el, timeoutMs: 10 });
  gate.request(1, { exact: true });
  gate.dispose();
  assert.equal(el.listenerCount('seeked'), 0);
  gate.request(9, { exact: true });
  await sleep(30);
  assert.deepEqual(el.writes, [1]);
});

test('没有 <video> 时不抛错、不排队', () => {
  const gate = createSeekGate({ getVideo: () => null });
  gate.request(3, { exact: true });
  assert.equal(gate.inflight, false);
  assert.equal(gate.pending, null);
  gate.dispose();
});

test('默认超时：擦洗中段 150ms、显式 exact 跳转放宽至 380ms（适配外接盘大文件）', () => {
  assert.equal(DEFAULT_TIMEOUT_MS, 150);
  assert.equal(DEFAULT_EXACT_TIMEOUT_MS, 380);
});

test('exact 跳转使用更长超时，擦洗中段仍用短超时', async () => {
  const el = fakeVideo();
  const gate = createSeekGate({ getVideo: () => el, timeoutMs: 15, exactTimeoutMs: 60 });
  let landed = 0;
  gate.request(10, { exact: true, onLanded: () => (landed += 1) });
  await sleep(25);
  assert.equal(landed, 0, '25ms 内 exact 跳转不应过早超时');
  await sleep(55);
  assert.equal(landed, 1, '超过 exactTimeoutMs 后仍兜底兑现');
  gate.dispose();
});

// ------------------------------------------------- 去重与 DOM 对账（2026-12-12 第二批）

test('位置被别处挪走后，同一个目标必须重新落点（试听卡死的根因）', () => {
  const el = fakeVideo();
  const gate = createSeekGate({ getVideo: () => el });
  gate.request(0.52, { exact: true });
  el.seeked();
  // 播放头跟踪器在出点停住时会直接改 currentTime（不经过闸门）：DOM 到了 1.5，
  // 闸门还以为在 0.52。再点同一句试听，如果只比 lastTarget 就会整条丢弃。
  el.currentTime = 1.5;
  gate.request(0.52, { exact: true });
  assert.deepEqual(el.writes, [0.52, 1.5, 0.52], '必须重新落回入点');
  gate.dispose();
});

test('记账与 DOM 都在目标附近时才去重', () => {
  const el = fakeVideo();
  const gate = createSeekGate({ getVideo: () => el });
  gate.request(10, { exact: true });
  el.seeked();
  gate.request(10.001, { exact: true });
  assert.equal(el.writes.length, 1, '两个都在阈值内 → 不重复写');
  gate.dispose();
});

test('onLanded 在 seeked 之后兑现一次（调用方据此起播）', () => {
  const el = fakeVideo();
  const gate = createSeekGate({ getVideo: () => el });
  const landed = [];
  gate.request(4, { exact: true, onLanded: () => landed.push(el.currentTime) });
  assert.deepEqual(landed, [], '还没落点，不许回调');
  el.seeked();
  assert.deepEqual(landed, [4]);
  el.seeked(); // 重复的 seeked 事件不该再回调
  assert.deepEqual(landed, [4]);
  gate.dispose();
});

test('去重命中也要回调（否则调用方永远等不到「可以播了」）', () => {
  const el = fakeVideo();
  const gate = createSeekGate({ getVideo: () => el });
  gate.request(4, { exact: true });
  el.seeked();
  let landed = 0;
  gate.request(4.001, { exact: true, onLanded: () => (landed += 1) });
  assert.equal(landed, 1);
  gate.dispose();
});

test('超时兜底同样兑现 onLanded', async () => {
  const el = fakeVideo();
  const gate = createSeekGate({ getVideo: () => el, timeoutMs: 10 });
  let landed = 0;
  gate.request(4, { exact: true, onLanded: () => (landed += 1) });
  await sleep(30);
  assert.equal(landed, 1, 'seeked 不来也不能让调用方干等');
  gate.dispose();
});

test('cancel 丢掉未兑现的回调（卸载后不许再起播）', () => {
  const el = fakeVideo();
  const gate = createSeekGate({ getVideo: () => el, timeoutMs: 10 });
  let landed = 0;
  gate.request(4, { exact: true, onLanded: () => (landed += 1) });
  gate.cancel();
  assert.equal(landed, 0);
  gate.dispose();
});

test('busy 覆盖「在途」与「待落」两种状态', () => {
  const el = fakeVideo();
  const gate = createSeekGate({ getVideo: () => el });
  assert.equal(gate.busy, false);
  gate.request(1, { exact: true });
  assert.equal(gate.busy, true, '在途');
  gate.request(2, { exact: true });
  assert.equal(gate.busy, true, '还有 pending');
  el.seeked();
  assert.equal(gate.busy, true, 'pending 刚落下去，仍然在途');
  el.seeked();
  assert.equal(gate.busy, false);
  gate.dispose();
});

test('单次请求可传入 minIntervalMs 覆盖默认节流间隔（不破坏缺省 110ms 行为）', async () => {
  const el = fakeVideo();
  const gate = createSeekGate({ getVideo: () => el, minIntervalMs: 110 });
  gate.request(1);
  el.seeked();
  gate.request(2, { minIntervalMs: 20 });
  assert.deepEqual(el.writes, [1], '20ms 内仍应单飞节流');
  await sleep(35);
  assert.deepEqual(el.writes, [1, 2], '传入 20ms 后不应再等默认 110ms');
  gate.dispose();
});
