'use strict';

/**
 * 主进程日志熔断（内存生命周期专项 Phase 2）。
 *
 * 现场事实：一次 Svelte `effect_update_depth_exceeded` 死循环把日志目录写满
 * 6 个轮转文件共 25+ MB——`console-message` 逐条转写，前端每帧抛一次异常，
 * 主进程每 2ms 追加一行。这里看守三件事：
 *
 * 1. 同指纹在窗口内只放行 `maxPerWindow` 条；
 * 2. 被压掉的条数会在窗口翻转时汇总成一行 `[suppressed N duplicates]`，
 *    不掩盖「这里在刷屏」；
 * 3. `attachRendererConsoleThrottle()` 真的把渲染层 console 接到了熔断器上
 *    （生产只留 error/warning，开发模式连 info 一起走）。
 */

const assert = require('node:assert/strict');
const test = require('node:test');

const {
  LogThrottle,
  attachRendererConsoleThrottle,
  DEFAULT_MAX_PER_WINDOW,
  DEFAULT_WINDOW_MS,
} = require('../main/logThrottle.cjs');

function fakeClock() {
  let now = 0;
  return {
    now: () => now,
    advance: (ms) => {
      now += ms;
    },
  };
}

test('同一条消息在窗口内只放行 3 条，其余压掉', () => {
  const clock = fakeClock();
  const throttle = new LogThrottle({ now: clock.now });
  const results = [];
  for (let i = 0; i < 10; i += 1) {
    results.push(throttle.admit('error', 'Uncaught Error: effect_update_depth_exceeded'));
  }
  assert.equal(results.filter((r) => r.emit).length, DEFAULT_MAX_PER_WINDOW);
  assert.equal(throttle.suppressedCount('error', 'Uncaught Error: effect_update_depth_exceeded'), 7);
});

test('窗口翻转后补一行汇总，并且重新计数', () => {
  const clock = fakeClock();
  const throttle = new LogThrottle({ now: clock.now, windowMs: 1000, maxPerWindow: 1 });
  assert.deepEqual(throttle.admit('error', 'boom'), { emit: true, summary: '' });
  assert.deepEqual(throttle.admit('error', 'boom'), { emit: false, summary: '' });
  assert.deepEqual(throttle.admit('error', 'boom'), { emit: false, summary: '' });
  clock.advance(DEFAULT_WINDOW_MS + 1);
  const next = throttle.admit('error', 'boom');
  assert.equal(next.emit, true);
  assert.equal(next.summary, '[suppressed 2 duplicates]', '不能悄悄吞掉被压的条数');
  assert.equal(throttle.suppressedCount('error', 'boom'), 0, '窗口翻转后重新计数');
});

test('不同消息互不影响（按指纹而不是按级别限流）', () => {
  const clock = fakeClock();
  const throttle = new LogThrottle({ now: clock.now, maxPerWindow: 1 });
  assert.equal(throttle.admit('error', 'A').emit, true);
  assert.equal(throttle.admit('error', 'B').emit, true);
  assert.equal(throttle.admit('error', 'A').emit, false);
  assert.equal(throttle.admit('error', 'B').emit, false);
});

test('级别也参与指纹：同一句话的 warning 与 error 各算一条', () => {
  const clock = fakeClock();
  const throttle = new LogThrottle({ now: clock.now, maxPerWindow: 1 });
  assert.equal(throttle.admit('warning', 'same text').emit, true);
  assert.equal(throttle.admit('error', 'same text').emit, true);
});

function fakeWebContents() {
  const handlers = new Map();
  return {
    on(event, fn) {
      handlers.set(event, fn);
    },
    emit(event, payload) {
      handlers.get(event)?.(payload);
    },
  };
}

test('接线后：错误写进 mainLog，info 在生产被丢掉', () => {
  const lines = [];
  const webContents = fakeWebContents();
  attachRendererConsoleThrottle(webContents, {
    mainLog: (line) => lines.push(line),
    isDev: false,
  });

  webContents.emit('console-message', { level: 'error', message: 'boom' });
  webContents.emit('console-message', { level: 'info', message: 'noise' });
  webContents.emit('console-message', { level: 'warning', message: 'careful' });

  assert.deepEqual(lines, ['[renderer:error] boom', '[renderer:warning] careful']);
});

test('接线后：死循环刷屏不会把日志写爆', () => {
  const lines = [];
  const clock = fakeClock();
  const webContents = fakeWebContents();
  attachRendererConsoleThrottle(webContents, {
    mainLog: (line) => lines.push(line),
    isDev: false,
    throttle: new LogThrottle({ now: clock.now }),
  });

  for (let i = 0; i < 5000; i += 1) {
    webContents.emit('console-message', {
      level: 'error',
      message: 'Uncaught Error: https://svelte.dev/e/effect_update_depth_exceeded',
    });
  }
  assert.ok(lines.length <= DEFAULT_MAX_PER_WINDOW + 1, `只该留几行，实际 ${lines.length} 行`);

  // 下一个窗口开口时补一行汇总，说明这里曾经刷了多少条。
  clock.advance(DEFAULT_WINDOW_MS + 1);
  webContents.emit('console-message', { level: 'error', message: 'Uncaught Error: https://svelte.dev/e/effect_update_depth_exceeded' });
  assert.ok(
    lines.some((line) => line.includes('[suppressed')),
    '必须留一行「压了多少」的痕迹',
  );
});

test('开发模式把 info/debug 也转进终端（但不进用户日志文件）', () => {
  const lines = [];
  const webContents = fakeWebContents();
  const original = console.log;
  const stdout = [];
  console.log = (line) => stdout.push(line);
  try {
    attachRendererConsoleThrottle(webContents, {
      mainLog: (line) => lines.push(line),
      isDev: true,
    });
    webContents.emit('console-message', { level: 'info', message: 'hello' });
  } finally {
    console.log = original;
  }
  assert.deepEqual(stdout, ['[renderer:info] hello']);
  assert.deepEqual(lines, [], 'info 不该进用户日志文件（那是排障噪声）');
});
