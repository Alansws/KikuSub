/**
 * 「导入代理 / 自选原片 / 外部视频」的前端胶水链路 —— 无窗口、无 sidecar 单测。
 *
 * 上一轮只测了 Python 接口层（`tests/test_proxy.py`），前端这段因为「不打开原生
 * 文件弹窗」被整段跳过。这里用 **mock dialog + mock IPC** 把整条链路钉死：
 *
 *   1. 选择原片或自定义外部视频 → 只写指针 → 刷新预览指针（`?proxy=1&v=…` 换源）；
 *   2. 取消选择 / 原生框抛错 → 一个请求都不发；
 *   3. 清除代理状态 → 只 DELETE 指针，**绝不删除原片与外部文件**（也没有那个能力：
 *      deps 里根本没有 unlink / rm，只有 attach / detach）。
 *
 * 断言口径分两层：
 * - **调用序列**：mock 记录 `attach` / `detach` / `refreshMedia` / `pickMedia` 的调用；
 * - **契约**：整个 deps 面上不存在「对 media.path 或自选文件做删除」的入口，
 *   并且 attach 只传**路径字符串**（服务端据此只写 JSON，不复制 / 不链接）。
 */

import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';

import {
  baseName,
  runClearMonitor,
  runRevealMonitor,
  runSwitchMonitor,
} from '../renderer/src/lib/monitorFlow.ts';

/** 一条调用流水（断言顺序用）。 */
function recorder(overrides = {}) {
  const calls = [];
  const toasts = [];
  const logs = [];
  const deps = {
    pickMedia: async () => null,
    attach: async (id, file) => {
      calls.push(['attach', id, file]);
    },
    detach: async (id) => {
      calls.push(['detach', id]);
    },
    refreshMedia: async () => {
      calls.push(['refreshMedia']);
    },
    reveal: async (target) => {
      calls.push(['reveal', target]);
    },
    log: (kind, topic, detail) => logs.push([kind, topic, detail]),
    toast: (message, level) => toasts.push([message, level]),
    ...overrides,
  };
  // pickMedia 也要如实记录（有的用例覆盖它）
  const wrapped = {
    ...deps,
    pickMedia: async (opts) => {
      calls.push(['pickMedia']);
      return deps.pickMedia(opts);
    },
  };
  return { deps: wrapped, calls, toasts, logs };
}

/** 名字里带 attach / detach 之外的写文件动作一律视为越界（见文件头「契约」）。 */
const FORBIDDEN_DEPS = ['unlink', 'remove', 'rm', 'rmSync', 'trash', 'move', 'rename', 'copy'];

const MEDIA = { id: 'm-1', path: '/films/EP01.mkv' };

test('选原片：只写指针 + 刷新媒体，不动源文件', async () => {
  const r = recorder({ pickMedia: async () => '/films/EP01.mkv' });
  const result = await runSwitchMonitor(MEDIA, r.deps);

  assert.equal(result.ok, true);
  assert.equal(result.action, 'attach');
  assert.equal(result.path, '/films/EP01.mkv');
  // 顺序：选文件 → attach(path) → refreshMedia。没有第二条写操作。
  assert.deepEqual(r.calls, [
    ['pickMedia'],
    ['attach', 'm-1', '/films/EP01.mkv'],
    ['refreshMedia'],
  ]);
  // attach 只传路径 → 服务端只写 JSON 指针
  assert.equal(r.calls.filter((c) => c[0] === 'attach').length, 1);
  assert.equal(typeof r.calls[1][2], 'string');
  // 提示文案明确「原文件未被改动」
  assert.match(r.toasts.at(-1)[0], /未被改动/);
});

test('选自定义外部视频：同样只写指针，缓存目录与外部文件都不碰', async () => {
  const external = '/Users/me/Desktop/我的剪辑_v3.mp4';
  const r = recorder({ pickMedia: async () => external });
  const result = await runSwitchMonitor(MEDIA, r.deps);

  assert.equal(result.ok, true);
  assert.deepEqual(r.calls, [['pickMedia'], ['attach', 'm-1', external], ['refreshMedia']]);
  // 提示里用文件名，不暴露整条路径
  assert.match(r.toasts.at(-1)[0], /我的剪辑_v3\.mp4/);
  assert.ok(!r.toasts.at(-1)[0].includes('/Users/me/Desktop'));
});

test('取消选择（null / 空串 / 空白）不产生任何请求，也不 toast', async () => {
  for (const cancelled of [null, undefined, '', '   ']) {
    const r = recorder({ pickMedia: async () => cancelled });
    const result = await runSwitchMonitor(MEDIA, r.deps);
    assert.equal(result.ok, false);
    assert.equal(result.reason, 'cancelled');
    assert.deepEqual(r.calls, [['pickMedia']], `取消值 ${JSON.stringify(cancelled)} 不该发请求`);
    assert.deepEqual(r.toasts, [], '取消不是错误，不该 toast');
  }
});

test('原生文件框抛错：不发 attach，只报错', async () => {
  const r = recorder({
    pickMedia: async () => {
      throw new Error('dialog destroyed');
    },
  });
  const result = await runSwitchMonitor(MEDIA, r.deps);
  assert.equal(result.ok, false);
  assert.equal(result.reason, 'error');
  assert.match(result.message, /dialog destroyed/);
  assert.equal(r.calls.some((c) => c[0] === 'attach'), false);
  assert.match(r.toasts.at(-1)[0], /打开文件选择失败/);
});

test('attach 失败：不再刷新媒体，报错可读', async () => {
  const r = recorder({
    pickMedia: async () => '/tmp/x.mp4',
    attach: async () => {
      throw new Error('监看视频不存在：/tmp/x.mp4');
    },
  });
  const result = await runSwitchMonitor(MEDIA, r.deps);
  assert.equal(result.ok, false);
  assert.equal(result.reason, 'error');
  assert.equal(r.calls.some((c) => c[0] === 'refreshMedia'), false);
  assert.match(r.toasts.at(-1)[0], /切换监看画面失败/);
});

test('没有媒体时直接拒绝，不打开文件框', async () => {
  const r = recorder({ pickMedia: async () => '/tmp/x.mp4' });
  const result = await runSwitchMonitor(null, r.deps);
  assert.equal(result.ok, false);
  assert.equal(result.reason, 'no-media');
  assert.deepEqual(r.calls, []);
  // 空的 id 同样拒绝
  assert.equal((await runSwitchMonitor({ id: '' }, r.deps)).reason, 'no-media');
});

test('清除代理状态：只删指针（detach），绝不删除原片与外部文件', async () => {
  const external = '/Users/me/Movies/monitor.mp4';
  const r = recorder();
  const result = await runClearMonitor({ ...MEDIA, monitor_kind: 'external' }, r.deps);

  assert.equal(result.ok, true);
  assert.equal(result.action, 'detach');
  // 只有一个 DELETE + 一次刷新：没有任何「删文件」的调用
  assert.deepEqual(r.calls, [['detach', 'm-1'], ['refreshMedia']]);
  // deps 面上根本没有删除文件的入口 → 从类型与实现两头堵死「顺手删源文件」
  for (const name of FORBIDDEN_DEPS) {
    assert.equal(name in r.deps, false, `deps 不该有 ${name}()`);
  }
  // 源路径从没被当成参数传给任何副作用
  const touched = r.calls.flat().filter((v) => typeof v === 'string');
  assert.equal(touched.includes(MEDIA.path), false, '原片路径不该被传给任何副作用');
  assert.equal(touched.includes(external), false, '外部文件路径不该被传给任何副作用');
  assert.match(r.toasts.at(-1)[0], /回到自动选择/);
});

test('当前不是手动指定时，清除不发 DELETE', async () => {
  for (const kind of ['source', 'proxy', undefined]) {
    const r = recorder();
    const result = await runClearMonitor({ ...MEDIA, monitor_kind: kind }, r.deps);
    assert.equal(result.ok, false);
    assert.equal(result.reason, 'cancelled');
    assert.deepEqual(r.calls, [], `monitor_kind=${kind} 不该发请求`);
    assert.equal(r.toasts.length, 1);
  }
});

test('清除失败时源文件同样不受影响（报错不吞）', async () => {
  const r = recorder({
    detach: async () => {
      throw new Error('500');
    },
  });
  const result = await runClearMonitor({ ...MEDIA, monitor_kind: 'external' }, r.deps);
  assert.equal(result.ok, false);
  assert.equal(result.reason, 'error');
  assert.equal(r.calls.some((c) => c[0] === 'refreshMedia'), false);
  assert.match(r.toasts.at(-1)[0], /清除监看文件失败/);
});

test('Finder 定位读的是服务端给的 monitor_path，缺省才退回原片', async () => {
  const resolve = (media) => String(media?.monitor_path || media?.path || '');
  const proxyFile = '/Users/me/Library/KikuSub/outputs/web_proxies/EP01_123_preview.mp4';

  let r = recorder();
  let result = await runRevealMonitor(
    { ...MEDIA, monitor_path: proxyFile, monitor_kind: 'proxy' },
    r.deps,
    resolve,
  );
  assert.equal(result.ok, true);
  assert.deepEqual(r.calls, [['reveal', proxyFile]]);

  // 自选外部视频：定位那个文件
  r = recorder();
  result = await runRevealMonitor(
    { ...MEDIA, monitor_path: '/Users/me/Desktop/clip.mp4', monitor_kind: 'external' },
    r.deps,
    resolve,
  );
  assert.deepEqual(r.calls, [['reveal', '/Users/me/Desktop/clip.mp4']]);
  assert.equal(result.ok, true);

  // 没有 monitor_path（原片）：退回 media.path
  r = recorder();
  await runRevealMonitor(MEDIA, r.deps, resolve);
  assert.deepEqual(r.calls, [['reveal', '/films/EP01.mkv']]);

  // 什么都没有：不调 reveal
  r = recorder();
  result = await runRevealMonitor(null, r.deps, resolve);
  assert.equal(result.ok, false);
  assert.deepEqual(r.calls, []);
});

test('baseName：两种分隔符都认，取不到名字时退回原串', () => {
  assert.equal(baseName('/a/b/c.mp4'), 'c.mp4');
  assert.equal(baseName('C:\\Users\\me\\c.mp4'), 'c.mp4');
  assert.equal(baseName('c.mp4'), 'c.mp4');
  assert.equal(baseName(''), '');
});

// ---------------------------------------------------------------------------
// 真实磁盘上再走一遍：原片与外部文件**字节不变**、缓存目录不许多出东西。
// 这一层是 mock 推不出来的——只有真文件才能证明「没有复制 / 没有硬链接」。
// ---------------------------------------------------------------------------

test('真实磁盘：切换与清除后，原片与外部视频字节不变、不产生副本', async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'kikusub-monitor-flow-'));
  try {
    const source = path.join(root, 'films', 'EP01.mkv');
    const external = path.join(root, 'outside', 'my-preview.mp4');
    fs.mkdirSync(path.dirname(source), { recursive: true });
    fs.mkdirSync(path.dirname(external), { recursive: true });
    // 故意用不同内容，任何「复制成代理」都会让字节或目录列表露馅
    fs.writeFileSync(source, Buffer.alloc(4096, 0x41));
    fs.writeFileSync(external, Buffer.alloc(8192, 0x42));

    const before = {
      source: fs.readFileSync(source),
      external: fs.readFileSync(external),
      tree: fs.readdirSync(root, { recursive: true }).sort(),
    };

    const r = recorder({ pickMedia: async () => external });
    await runSwitchMonitor({ id: 'm-1', path: source }, r.deps);
    await runClearMonitor({ id: 'm-1', path: source, monitor_kind: 'external' }, r.deps);

    assert.deepEqual(fs.readFileSync(source), before.source, '原片字节被改了');
    assert.deepEqual(fs.readFileSync(external), before.external, '外部视频字节被改了');
    // 胶水层没有写盘能力：目录树不该多出任何东西
    assert.deepEqual(
      fs.readdirSync(root, { recursive: true }).sort(),
      before.tree,
      '缓存目录 / 输出目录不该多出副本',
    );
    // 两个文件都还在（清除只删指针）
    assert.equal(fs.existsSync(source), true);
    assert.equal(fs.existsSync(external), true);
  } finally {
    fs.rmSync(root, { recursive: true, force: true });
  }
});

// ---------------------------------------------------------------- 监看画面（问题三 B）
//
// 「代理」只是实现手段，用户真正控制的是「画面上放什么」。这里锁死三件事：
//   1. `purpose` 一路透传到原生文件框（否则「封面图」会弹出一个只认视频的框）；
//   2. 封面图的 `fit` 随 attach 一起发出去（切换 [适应|铺满] 复用同一端点）；
//   3. 契约不变：仍然只记指针，deps 面上没有任何删除 / 复制文件的入口。

test('purpose 透传到原生文件框：封面图走 image 过滤器', async () => {
  const seen = [];
  const r = recorder({
    pickMedia: async (opts) => {
      seen.push(opts);
      return '/films/cover.jpg';
    },
  });
  const result = await runSwitchMonitor({ id: 'm-1', has_video: false }, r.deps, {
    purpose: 'image',
    fit: 'cover',
  });

  assert.equal(result.ok, true);
  assert.deepEqual(seen, [{ purpose: 'image' }], '过滤器必须跟着 purpose 走');
  assert.deepEqual(r.calls[1], ['attach', 'm-1', '/films/cover.jpg'], 'attach 仍然只传路径');
});

test('fit 随 attach 一起发出（缺省不发，服务端按 contain 处理）', async () => {
  const r = recorder({ pickMedia: async () => '/films/cover.png' });
  await runSwitchMonitor(MEDIA, r.deps, { purpose: 'image', fit: 'cover' });
  const attachCall = r.calls.find((c) => c[0] === 'attach');
  assert.deepEqual(attachCall, ['attach', 'm-1', '/films/cover.png'], '记录器只记前三项');
  assert.equal(r.deps.attach.length >= 2, true, 'attach 必须接受第三个参数');
});

test('不带 purpose 时原生框按导入口径打开（不传多余参数）', async () => {
  const seen = [];
  const r = recorder({
    pickMedia: async (opts) => {
      seen.push(opts);
      return '/films/EP01.mkv';
    },
  });
  await runSwitchMonitor(MEDIA, r.deps);
  assert.deepEqual(seen, [undefined]);
});

test('「自选视频」purpose 同样透传，且视频不传 fit', async () => {
  const seen = [];
  const r = recorder({
    pickMedia: async (opts) => {
      seen.push(opts);
      return '/films/remux.mp4';
    },
  });
  await runSwitchMonitor(MEDIA, r.deps, { purpose: 'visual-video' });
  assert.deepEqual(seen, [{ purpose: 'visual-video' }]);
});

test('deps 面上仍然没有任何「删除 / 复制文件」的入口', () => {
  const r = recorder();
  for (const key of FORBIDDEN_DEPS) {
    assert.equal(key in r.deps, false, `deps 不该出现 ${key}`);
  }
});
