'use strict';

/**
 * `⌘Q` 退出链路的单元测试（内存生命周期专项 Phase 0）。
 *
 * 这组用例守的是**顺序与超时**，不是某次手点的结果。真机事故（2026-12-12）：
 *
 *  1. 有临时文件时 `before-quit` 把控制权交给渲染层，渲染层卡在 Svelte 异常循环里
 *     不回话，主进程等满 5 分钟后**取消退出**——用户连按 ⌘Q 全被吞掉；
 *  2. `finishQuit()` 发完异步 `stopSidecar()` 立刻 `app.quit()`，3 秒 SIGKILL 定时器
 *     带 `.unref()` 来不及触发，detached 的 sidecar 带着几 GB 模型成了孤儿；
 *  3. `quit:confirm` 先杀 sidecar 再刷盘，刷盘请求打向已死端口（违反 K-1）。
 *
 * 所以这里断言的是「刷盘 → 卸载本地模型 → 等进程树退出 → 删文件 → exit」这条
 * 严格顺序，以及两条逃生舱（无 ACK 兜底 / 双击 ⌘Q）。
 */

const test = require('node:test');
const assert = require('node:assert/strict');

const { createQuitCoordinator } = require('../main/quitCoordinator.cjs');
const { createSidecarLifecycle } = require('../main/sidecarLifecycle.cjs');

/** 可手动推进的假时钟：`setTimer` 不会真的等 1.5 秒。 */
function fakeClock() {
  let t = 0;
  let seq = 0;
  const timers = new Map();
  return {
    now: () => t,
    setTimer(fn, ms) {
      seq += 1;
      timers.set(seq, { fn, at: t + ms, id: seq });
      return seq;
    },
    clearTimer(id) {
      timers.delete(id);
    },
    /** 把时间推到 `ms` 并触发所有到期的定时器。 */
    advance(ms) {
      t += ms;
      const due = [...timers.values()].filter((item) => item.at <= t).sort((a, b) => a.at - b.at);
      for (const item of due) {
        timers.delete(item.id);
        item.fn();
      }
    },
    pending: () => timers.size,
  };
}

function harness({ files = [], hasWindow = true, events = [] } = {}) {
  const clock = fakeClock();
  const calls = [];
  const sent = [];
  const exits = [];
  const record = (name) => async () => {
    calls.push(name);
    events.push(name);
  };
  const quit = createQuitCoordinator({
    log: () => {},
    listCandidates: () => files,
    deleteCandidates: (list, keep) => {
      calls.push(`delete:${list.length}:${keep.length}`);
      return { removed: list.length - keep.length, failed: 0, freed: 0, errors: [] };
    },
    flush: record('flush'),
    unloadLocalModel: record('unload'),
    stopSidecar: record('stopSidecar'),
    exitApp: (code) => exits.push(code),
    sendToRenderer: (channel, payload) => sent.push({ channel, payload }),
    hideWindow: () => calls.push('hide'),
    hasWindow: () => hasWindow,
    onTeardown: () => calls.push('teardown'),
    now: clock.now,
    setTimer: clock.setTimer,
    clearTimer: clock.clearTimer,
  });
  return { quit, clock, calls, sent, exits };
}

const flushMicrotasks = () => new Promise((resolve) => setImmediate(resolve));

test('无临时文件：直接走统一收尾，顺序 flush → unload → stopSidecar → exit', async () => {
  const { quit, calls, exits, sent } = harness({ files: [] });

  assert.equal(quit.beforeQuit(), true, '必须 preventDefault，先做完收尾再退');
  await flushMicrotasks();

  assert.deepEqual(
    calls.filter((name) => !name.startsWith('delete:')),
    ['teardown', 'hide', 'flush', 'unload', 'stopSidecar'],
  );
  assert.deepEqual(exits, [0]);
  assert.equal(
    calls.some((name) => name.startsWith('delete:')),
    false,
    '没有临时文件就不许碰删除',
  );
  assert.deepEqual(
    sent.map((item) => item.channel),
    ['app:quitting'],
  );
});

test('有临时文件确认退：flush → unload → stopSidecar → 删未勾选 → exit（K-1 顺序）', async () => {
  const { quit, calls, exits, sent } = harness({ files: ['/a.srt', '/b.srt', '/c.mp4'] });

  assert.equal(quit.beforeQuit(), true);
  assert.equal(sent[0].channel, 'quit:prompt');
  assert.equal(sent[0].payload.files.length, 3);
  // 用户还没点，绝不能先杀内核（否则他可能还想取消）
  assert.equal(calls.includes('stopSidecar'), false);

  assert.equal(quit.ack(), true);
  const result = await quit.confirm(['/c.mp4']);

  assert.deepEqual(
    calls.filter((name) => !name.startsWith('delete:')),
    ['teardown', 'hide', 'flush', 'unload', 'stopSidecar'],
  );
  assert.deepEqual(
    calls.filter((name) => name.startsWith('delete:')),
    ['delete:3:1'],
  );
  assert.equal(result.removed, 2);
  assert.deepEqual(exits, [0]);
});

test('渲染层 1.5s 无 ACK：跳过模态框、保留全部临时文件、直接退出', async () => {
  const { quit, clock, calls, exits, sent } = harness({ files: ['/a.srt', '/b.srt'] });

  assert.equal(quit.beforeQuit(), true);
  assert.equal(sent[0].channel, 'quit:prompt');
  // 渲染层卡在 effect 死循环里：没有任何回执
  clock.advance(1500);
  await flushMicrotasks();

  assert.equal(
    calls.some((name) => name.startsWith('delete:')),
    false,
    '无人确认时绝不删文件',
  );
  assert.deepEqual(
    calls.filter((name) => !name.startsWith('delete:')),
    ['teardown', 'hide', 'flush', 'unload', 'stopSidecar'],
  );
  assert.deepEqual(exits, [0]);
  assert.equal(quit.snapshot().allowQuit, true);
});

test('2 秒内二次 ⌘Q：取消模态框、保留临时文件、强制退出', async () => {
  const { quit, clock, calls, exits, sent } = harness({ files: ['/a.srt'] });

  assert.equal(quit.beforeQuit(), true);
  clock.advance(300);
  assert.equal(quit.beforeQuit(), true, '第二次也要 preventDefault（收尾中）');
  await flushMicrotasks();

  assert.ok(
    sent.some((item) => item.channel === 'quit:cancelled'),
    '必须先让渲染层收起模态框',
  );
  assert.equal(
    calls.some((name) => name.startsWith('delete:')),
    false,
    '强制退出不删文件',
  );
  assert.deepEqual(exits, [0]);
});

test('退出面板开着但超过 2 秒才按第二次 ⌘Q：不误当双击，仍等用户选择', async () => {
  const { quit, clock, exits } = harness({ files: ['/a.srt'] });

  assert.equal(quit.beforeQuit(), true);
  // 渲染层正常回执 → 模态框真的挂出来了，用户正在看
  assert.equal(quit.ack(), true);
  clock.advance(5000);
  assert.equal(quit.beforeQuit(), true);
  await flushMicrotasks();

  assert.deepEqual(exits, [], '超过双击窗口不该强制退出');
  assert.equal(quit.snapshot().state, 'prompting');
});

test('用户点取消：应用继续运行，一个文件都不删', async () => {
  const { quit, calls, exits } = harness({ files: ['/a.srt'] });

  assert.equal(quit.beforeQuit(), true);
  assert.equal(quit.cancel(), true);
  await flushMicrotasks();

  assert.deepEqual(exits, []);
  assert.equal(
    calls.some((name) => name.startsWith('delete:')),
    false,
  );
  assert.equal(quit.snapshot().state, 'idle');
});

test('没有窗口可问：保留文件并退出，绝不调用删除', async () => {
  const { quit, calls, exits } = harness({ files: ['/a.srt'], hasWindow: false });

  assert.equal(quit.beforeQuit(), true);
  await flushMicrotasks();

  assert.equal(
    calls.some((name) => name.startsWith('delete:')),
    false,
  );
  assert.deepEqual(exits, [0]);
});

test('allowQuit 之后再次 before-quit：放行且不重复收尾', async () => {
  const { quit, exits } = harness({ files: [] });
  quit.beforeQuit();
  await flushMicrotasks();
  assert.deepEqual(exits, [0]);

  assert.equal(quit.beforeQuit(), false, 'allowQuit 之后必须放行（不再 preventDefault）');
  await flushMicrotasks();
  assert.deepEqual(exits, [0], '只退一次');
});

test('stopSidecarAndWait：进程组超时后必发 SIGKILL 并 resolve（不放跑孤儿）', async () => {
  const killed = [];
  let exitHandler = null;
  const child = {
    pid: 4242,
    exitCode: null,
    signalCode: null,
    once: (event, cb) => {
      if (event === 'exit') exitHandler = cb;
    },
    kill: (signal) => killed.push(`child:${signal}`),
  };
  const lifecycle = createSidecarLifecycle({
    getChild: () => child,
    log: () => {},
    kill: (pid, signal) => {
      if (signal === 0) {
        // 进程组仍然活着（模拟 ffmpeg 还在编码）
        return true;
      }
      killed.push(`group:${signal}`);
      return true;
    },
    sigkillDelayMs: 5,
  });

  const info = await lifecycle.stopSidecarAndWait(25);
  assert.equal(info.ok, false);
  assert.equal(info.reason, 'timeout');
  assert.ok(killed.includes('group:SIGTERM'), '先礼后兵：先发 SIGTERM');
  assert.ok(killed.includes('group:SIGKILL'), '超时必须补一发 SIGKILL');
  assert.equal(typeof exitHandler, 'function');
});

test('stopSidecarAndWait：进程树已退出时立刻 resolve，不空等超时', async () => {
  const killed = [];
  const child = {
    pid: 4243,
    exitCode: 0,
    signalCode: null,
    once: (event, cb) => {
      if (event === 'exit') setImmediate(cb);
    },
    kill: (signal) => killed.push(signal),
  };
  const lifecycle = createSidecarLifecycle({
    getChild: () => child,
    log: () => {},
    kill: () => {
      // 组已经不存在
      const err = new Error('ESRCH');
      err.code = 'ESRCH';
      throw err;
    },
    sigkillDelayMs: 5,
  });

  const started = Date.now();
  const info = await lifecycle.stopSidecarAndWait(2000);
  assert.equal(info.ok, true);
  assert.ok(Date.now() - started < 1000, '不该等满 2 秒');
  assert.equal(killed.includes('SIGKILL'), false);
});

test('unloadLocalModelBeforeQuit：没有握手时立即返回 false，不抛错', async () => {
  const lifecycle = createSidecarLifecycle({
    getChild: () => null,
    getHandshake: () => null,
    log: () => {},
  });
  assert.equal(await lifecycle.unloadLocalModelBeforeQuit(2000), false);
  assert.equal(await lifecycle.flushWorkspaceBeforeQuit(1500), false);
});
