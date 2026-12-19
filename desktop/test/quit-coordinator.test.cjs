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
const {
  createCleanupPolicyStore,
  deriveConfigFromSelection,
  normalizeConfig,
  quitPayload,
  registerQuitIpc,
} = require('../main/quitCleanup.cjs');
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

function harness({ files = [], hasWindow = true, events = [], policy = 'ask', keepByPolicy } = {}) {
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
    // 退出前清理策略（C5）：默认 ask，用例里换成 auto-* 验证「跳过模态框」。
    getPolicy: () => policy,
    setPolicy: (next) => {
      policy = next;
      calls.push(`policy:${next}`);
    },
    resolveKeep: keepByPolicy || ((mode, list) => (mode === 'auto-keep' ? list.map((p) => p) : [])),
    promptPayload: (list) => ({ files: list, summary: { count: list.length }, policy }),
  });
  return { quit, clock, calls, sent, exits, policy: () => policy };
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

// ---------------------------------------------------------------- 清理策略（C5）
//
// `policy !== 'ask'` 时必须**跳过模态框**直接收尾，但仍然走同一条
// `executeFinalQuit()`：刷盘顺序、1.5s ACK 超时、双击 ⌘Q 两条逃生舱全部不变。

const FILES = ['/a.srt', '/b.mp4', '/c.mp4'];

test('policy=auto-keep：不问、不删，直接保留全部退出', async () => {
  const { quit, calls, sent, exits } = harness({
    files: FILES,
    policy: 'auto-keep',
    keepByPolicy: (mode, list) => list.map((p) => p),
  });

  assert.equal(quit.beforeQuit(), true);
  await flushMicrotasks();

  assert.equal(
    sent.some((item) => item.channel === 'quit:prompt'),
    false,
    '非 ask 策略不许弹面板',
  );
  assert.equal(
    calls.some((name) => name.startsWith('delete:')),
    false,
    '全部保留时不该走删除分支',
  );
  assert.deepEqual(exits, [0]);
});

test('policy=auto-delete：不问、清空候选，但顺序仍是刷盘 → 杀内核 → 删文件', async () => {
  const order = [];
  const { quit, exits } = harness({ files: FILES, policy: 'auto-delete', events: order });

  assert.equal(quit.beforeQuit(), true);
  await flushMicrotasks();

  assert.deepEqual(order, ['flush', 'unload', 'stopSidecar']);
  assert.deepEqual(exits, [0]);
});

test('policy=auto-default：按推荐保留（既不是全留也不是全删）', async () => {
  const { quit, calls } = harness({
    files: FILES,
    policy: 'auto-default',
    keepByPolicy: (mode, list) => (mode === 'auto-default' ? [list[0]] : []),
  });

  quit.beforeQuit();
  await flushMicrotasks();

  assert.ok(
    calls.some((name) => name === 'delete:3:1'),
    `应当删 2 留 1，实际调用：${calls.join(' ')}`,
  );
});

test('windowClose 也吃策略：policy=auto-delete 时不拦截关窗', async () => {
  const { quit, exits } = harness({ files: FILES, policy: 'auto-delete' });
  assert.equal(quit.windowClose(), true, '有文件且非 ask：仍然 preventDefault 去做收尾');
  await flushMicrotasks();
  assert.deepEqual(exits, [0]);
});

test('ask 策略仍然弹面板（回归：别把默认行为改成静默删除）', async () => {
  const { quit, sent } = harness({ files: FILES, policy: 'ask' });
  quit.beforeQuit();
  assert.equal(sent.filter((item) => item.channel === 'quit:prompt').length, 1);
});

test('确认时勾「记住选择」：全留 → auto-keep、全删 → auto-delete、混合 → auto-default', async () => {
  for (const [keep, expected] of [
    [FILES, 'auto-keep'],
    [[], 'auto-delete'],
    [['/a.srt'], 'auto-default'],
  ]) {
    const { quit, policy } = harness({ files: FILES });
    quit.beforeQuit();
    await quit.confirm(keep, true);
    assert.equal(policy(), expected, `keep=${keep.length} 应记成 ${expected}`);
  }
});

test('不勾「记住选择」时策略不变', async () => {
  const { quit, policy } = harness({ files: FILES });
  quit.beforeQuit();
  await quit.confirm(['/a.srt'], false);
  assert.equal(policy(), 'ask');
});

test('skipPromptWhenNothingToClean：全部推荐保留时不弹模态框直接退出', async () => {
  const candidateObjects = [
    { path: '/a.srt', kind: 'fragment', mediaStem: 'EP01', superseded: false, defaultKeep: true },
    { path: '/p.mp4', kind: 'proxy', mediaStem: 'EP01', current: true, defaultKeep: true },
  ];
  const calls = [];
  const sent = [];
  const exits = [];
  const quit = createQuitCoordinator({
    listCandidates: () => candidateObjects,
    deleteCandidates: () => {
      calls.push('delete');
      return { removed: 0, failed: 0, freed: 0, errors: [] };
    },
    flush: async () => calls.push('flush'),
    unloadLocalModel: async () => calls.push('unload'),
    stopSidecar: async () => {
      calls.push('stopSidecar');
      return { ok: true };
    },
    exitApp: (code) => exits.push(code),
    sendToRenderer: (ch) => sent.push(ch),
    getConfig: () => ({
      mode: 'ask',
      fragments: 'superseded',
      proxies: 'non-current',
      skipPromptWhenNothingToClean: true,
    }),
  });

  assert.equal(quit.beforeQuit(), true);
  await flushMicrotasks();
  assert.equal(sent.includes('quit:prompt'), false, '无建议清理项时不应弹窗');
  assert.equal(calls.includes('delete'), false);
  assert.deepEqual(exits, [0]);
});

test('精准规则推导：推荐全删时不误存为 all，按组分别推导 fragments/proxies', async () => {
  const allRecommendedDelete = [
    { path: '/f1.srt', kind: 'fragment', mediaStem: 'EP01', superseded: true, defaultKeep: false },
    { path: '/p1.mp4', kind: 'proxy', mediaStem: 'EP02', current: false, defaultKeep: false },
  ];
  let savedConfig = null;
  const quit = createQuitCoordinator({
    listCandidates: () => allRecommendedDelete,
    deleteCandidates: () => ({ removed: 2, failed: 0, freed: 0, errors: [] }),
    exitApp: () => {},
    getConfig: () => ({
      mode: 'ask',
      fragments: 'superseded',
      proxies: 'non-current',
      skipPromptWhenNothingToClean: true,
    }),
    setConfig: (cfg) => {
      savedConfig = cfg;
    },
  });

  quit.beforeQuit();
  await quit.confirm([], true);
  assert.deepEqual(savedConfig, {
    mode: 'auto',
    fragments: 'superseded',
    proxies: 'non-current',
    skipPromptWhenNothingToClean: true,
  });

  // 按组分别推导：删除全部碎片 + 保留全部代理
  const mixed = [
    { path: '/f1.srt', kind: 'fragment', mediaStem: 'EP01', superseded: false, defaultKeep: true },
    { path: '/p1.mp4', kind: 'proxy', mediaStem: 'EP02', current: false, defaultKeep: false },
  ];
  const derived = deriveConfigFromSelection(mixed, ['/p1.mp4'], {
    mode: 'ask',
    fragments: 'superseded',
    proxies: 'non-current',
    skipPromptWhenNothingToClean: true,
  });
  assert.deepEqual(derived, {
    mode: 'auto',
    fragments: 'all',
    proxies: 'keep',
    skipPromptWhenNothingToClean: true,
  });
});

test('normalizeConfig 兼容旧字符串与 quit:reveal 白名单校验', async () => {
  assert.deepEqual(normalizeConfig('auto-keep'), {
    mode: 'never',
    fragments: 'keep',
    proxies: 'keep',
    skipPromptWhenNothingToClean: true,
  });
  assert.deepEqual(normalizeConfig('auto-delete'), {
    mode: 'auto',
    fragments: 'all',
    proxies: 'all',
    skipPromptWhenNothingToClean: true,
  });

  let prefs = { quitCleanup: 'auto-default' };
  const store = createCleanupPolicyStore({
    loadPreferences: () => prefs,
    savePreferences: (next) => {
      prefs = next;
    },
  });
  assert.equal(store.get(), 'auto-default');
  assert.equal(store.getConfig().mode, 'auto');

  const handlers = new Map();
  const revealed = [];
  registerQuitIpc(
    {
      handle: (ch, fn) => handlers.set(ch, fn),
      on: () => {},
    },
    {
      pendingFiles: () => [{ path: '/tmp/ok.srt', kind: 'fragment' }],
      ack: () => {},
      confirm: async () => ({}),
      cancel: () => true,
    },
    {
      getPolicy: store.get,
      setPolicy: store.set,
      showItemInFolder: (p) => revealed.push(p),
    },
  );

  assert.equal(await handlers.get('quit:reveal')(null, '/tmp/evil.srt'), false);
  assert.equal(await handlers.get('quit:reveal')(null, '/tmp/ok.srt'), true);
  assert.deepEqual(revealed, ['/tmp/ok.srt']);
  const payload = quitPayload([{ path: '/tmp/ok.srt', kind: 'fragment', mediaStem: 'x', superseded: false }], store.getConfig());
  assert.equal(payload.config.mode, 'auto');
});

test('后台任务运行中 + 无临时文件 + auto-keep：仍弹退出确认，取消继续运行，确认按顺序退出', async () => {
  const order = [];
  const sent = [];
  const q = createQuitCoordinator({
    listCandidates: () => [],
    getPolicy: () => 'auto-keep',
    listActiveJobs: async () => ({ active: true, kinds: ['transcribe'], labels: ['语音转写'] }),
    flushRenderer: async () => { order.push('flushRenderer'); return true; },
    flush: async () => { order.push('flush'); return true; },
    unloadLocalModel: async () => { order.push('unload'); return true; },
    stopSidecar: async () => { order.push('stop'); return { ok: true }; },
    exitApp: () => { order.push('exit'); },
    sendToRenderer: (ch, payload) => sent.push({ ch, payload }),
    hasWindow: () => true,
  });

  assert.equal(q.beforeQuit(), true);
  await new Promise((r) => setTimeout(r, 20));
  const promptEvt = sent.find((e) => e.ch === 'quit:prompt');
  assert.ok(promptEvt, '应发出 quit:prompt');
  assert.equal(promptEvt.payload.activeJobs.active, true);
  assert.deepEqual(q.pendingActiveJobs(), { active: true, kinds: ['transcribe'], labels: ['语音转写'] });

  // 点取消继续运行
  assert.equal(q.cancel(), true);
  assert.equal(q.snapshot().state, 'idle');

  // 再次按 ⌘Q 并确认退出
  assert.equal(q.beforeQuit(), true);
  await new Promise((r) => setTimeout(r, 20));
  q.ack();
  await q.confirm([], false);
  assert.deepEqual(order, ['flushRenderer', 'flush', 'unload', 'stop', 'exit']);
});

test('后台任务运行中 + 2s 内二次 ⌘Q：触发双击逃生舱直接退出', async () => {
  let t = 1000;
  let exited = false;
  const q = createQuitCoordinator({
    listCandidates: () => [],
    listActiveJobs: async () => ({ active: true, kinds: ['export'], labels: ['视频导出'] }),
    exitApp: () => { exited = true; },
    sendToRenderer: () => {},
    hasWindow: () => true,
    now: () => t,
  });

  assert.equal(q.beforeQuit(), true);
  await new Promise((r) => setTimeout(r, 20));
  t += 400;
  assert.equal(q.beforeQuit(), true);
  await new Promise((r) => setTimeout(r, 350));
  assert.equal(exited, true);
});

test('flushRenderer 超时 (>300ms) 不阻塞 executeFinalQuit，仍按时完成 flush 与退出', async () => {
  const order = [];
  const q = createQuitCoordinator({
    listCandidates: () => [],
    flushRenderer: () => new Promise(() => {}), // 永不 resolve
    flush: async () => { order.push('flush'); return true; },
    unloadLocalModel: async () => { order.push('unload'); return true; },
    stopSidecar: async () => { order.push('stop'); return { ok: true }; },
    exitApp: () => { order.push('exit'); },
    sendToRenderer: () => {},
  });

  const start = Date.now();
  await q.executeFinalQuit({ files: [], keep: [], remove: false, kind: 'quit' });
  const elapsed = Date.now() - start;
  assert.ok(elapsed < 1000, `flushRenderer 超时应 ≤300ms 兜底，实际耗时 ${elapsed}ms`);
  assert.deepEqual(order, ['flush', 'unload', 'stop', 'exit']);
});
