/**
 * 长任务守卫（`desktop/main/dockProgress.cjs`）的单测。
 *
 * 守四条：**无窗口时一次都不许碰 Dock**、图标绝不残留脏状态、休眠锁成对释放、
 * 通知与弹跳只在窗口不在前台时发生。全部注入假 electron，不需要真的启动应用。
 */

'use strict';

const assert = require('node:assert/strict');
const path = require('node:path');
const test = require('node:test');

const {
  createDockProgress,
  formatDockEta,
  formatDockPercent,
  shouldNotify,
} = require('../main/dockProgress.cjs');

const ICON = path.join(__dirname, '..', 'build', 'icon.png');

function fakeDeps({ focused = false } = {}) {
  const calls = {
    setIcon: 0,
    bounce: 0,
    start: 0,
    stop: 0,
    notifications: [],
    revealed: [],
  };
  let startedId = null;
  const deps = {
    app: {
      dock: {
        setIcon: () => {
          calls.setIcon += 1;
        },
        bounce: () => {
          calls.bounce += 1;
        },
      },
    },
    nativeImage: {
      createFromPath: () => ({ isEmpty: () => false, toDataURL: () => 'data:image/png;base64,AAAA' }),
      createFromDataURL: () => ({ isEmpty: () => false }),
    },
    powerSaveBlocker: {
      start: () => {
        calls.start += 1;
        startedId = calls.start;
        return startedId;
      },
      stop: () => {
        calls.stop += 1;
      },
      isStarted: (id) => id === startedId,
    },
    shell: {
      showItemInFolder: (target) => calls.revealed.push(target),
    },
  };
  class FakeNotification {
    constructor(options) {
      this.options = options;
      this.handlers = {};
      calls.notifications.push(this);
    }
    static isSupported() {
      return true;
    }
    on(event, handler) {
      this.handlers[event] = handler;
    }
    show() {}
  }
  deps.Notification = FakeNotification;
  const windowRef = () => ({ isFocused: () => focused, isMinimized: () => false, show() {}, focus() {} });
  return { deps, calls, windowRef };
}

test('无窗口模式下所有原生调用都是 no-op', () => {
  const { deps, calls, windowRef } = fakeDeps();
  const dock = createDockProgress({ enabled: false, iconPath: ICON, deps, windowRef });
  dock.set({ pngDataUrl: 'data:image/png;base64,BBBB', percentText: '42.0%', etaText: '0:22' });
  dock.begin();
  dock.finish({ status: 'done', title: 't', body: 'b' });
  dock.dispose();
  assert.equal(calls.setIcon, 0, '无窗口时绝不能设置 Dock 图标');
  assert.equal(calls.start, 0, '无窗口时不该持有休眠锁');
  assert.equal(calls.bounce, 0);
  assert.equal(calls.notifications.length, 0);
  assert.equal(dock.isEnabled(), false);
});

test('有窗口时设置双胶囊图标，并对相同文本去重', () => {
  const { deps, calls, windowRef } = fakeDeps();
  const dock = createDockProgress({ enabled: true, iconPath: ICON, deps, windowRef });
  const payload = { pngDataUrl: 'data:image/png;base64,CCCC', percentText: '93.7%', etaText: '0:22' };
  assert.equal(dock.set(payload), true);
  assert.equal(calls.setIcon, 1);
  // 同样的数字不重复 setIcon（文本签名去重）。
  assert.equal(dock.set(payload), false);
  assert.equal(calls.setIcon, 1);
  // 数字变了就更新。
  assert.equal(dock.set({ ...payload, percentText: '94.1%' }), true);
  assert.equal(calls.setIcon, 2);
});

test('终态复位图标并释放休眠锁（成对，不留常驻锁）', () => {
  const { deps, calls, windowRef } = fakeDeps();
  const dock = createDockProgress({ enabled: true, iconPath: ICON, deps, windowRef });
  dock.begin();
  dock.begin(); // 幂等：不重复 start
  assert.equal(calls.start, 1);
  dock.set({ pngDataUrl: 'data:image/png;base64,DDDD', percentText: '50.0%', etaText: '1:00' });
  const before = calls.setIcon;
  dock.finish({ status: 'cancelled' });
  assert.equal(calls.stop, 1, '取消也必须释放休眠锁');
  assert.ok(calls.setIcon > before, '取消要复位成原图标');
  dock.dispose();
  assert.equal(calls.stop, 1, 'dispose 幂等，不会重复 stop');
});

test('窗口在前台时不弹通知也不弹跳', () => {
  const { deps, calls, windowRef } = fakeDeps({ focused: true });
  const dock = createDockProgress({ enabled: true, iconPath: ICON, deps, windowRef });
  dock.finish({ status: 'done', title: '成片导出完成', body: 'x.mp4' });
  assert.equal(calls.notifications.length, 0);
  assert.equal(calls.bounce, 0);
});

test('窗口在后台时完成会弹跳 + 发通知，点击定位产物', () => {
  const { deps, calls, windowRef } = fakeDeps({ focused: false });
  const dock = createDockProgress({ enabled: true, iconPath: ICON, deps, windowRef });
  dock.finish({
    status: 'done',
    title: '成片导出完成',
    body: 'ep01.mp4 · 1.4 GB',
    targetPath: '/tmp/ep01.mp4',
  });
  assert.equal(calls.bounce, 1);
  assert.equal(calls.notifications.length, 1);
  const note = calls.notifications[0];
  assert.equal(note.options.title, '成片导出完成');
  note.handlers.click();
  assert.deepEqual(calls.revealed, ['/tmp/ep01.mp4']);
});

test('失败只发通知不弹跳（弹跳是「好了」的语义）', () => {
  const { deps, calls, windowRef } = fakeDeps({ focused: false });
  const dock = createDockProgress({ enabled: true, iconPath: ICON, deps, windowRef });
  dock.finish({ status: 'error', title: '成片导出失败', body: 'ffmpeg 退出码 1' });
  assert.equal(calls.bounce, 0);
  assert.equal(calls.notifications.length, 1);
});

test('formatDockEta / formatDockPercent / shouldNotify 的边界', () => {
  assert.equal(formatDockEta(22), '0:22');
  assert.equal(formatDockEta(725), '12:05');
  assert.equal(formatDockEta(5100), '1:25');
  assert.equal(formatDockEta(null), '--:--');
  assert.equal(formatDockEta(-1), '--:--');
  assert.equal(formatDockPercent(93.72), '93.7%');
  assert.equal(formatDockPercent(120), '100.0%');
  assert.equal(formatDockPercent('bad'), '0.0%');
  assert.equal(shouldNotify({ focused: false, status: 'done' }), true);
  assert.equal(shouldNotify({ focused: true, status: 'done' }), false);
  assert.equal(shouldNotify({ focused: false, status: 'cancelled' }), false);
});

// ---------------------------------------------------------------------------
// P2（2026-12-14）：底图候选、渲染层底图兜底、终态绝不静默跳过
// ---------------------------------------------------------------------------

/** 底图候选里第一个不存在、第二个存在（用本测试文件冒充一张真图）。 */
const MISSING = path.join(__dirname, 'no-such-dir', 'icon.png');

test('iconPaths 依次尝试：第一个缺失时用第二个', () => {
  const { deps, calls, windowRef } = fakeDeps();
  const seen = [];
  deps.nativeImage.createFromPath = (p) => {
    seen.push(p);
    return { isEmpty: () => false, toDataURL: () => 'data:image/png;base64,EEEE' };
  };
  const dock = createDockProgress({
    enabled: true,
    iconPaths: [MISSING, __filename],
    deps,
    windowRef,
  });
  dock.reset();
  assert.deepEqual(seen, [__filename], '缺失的候选不该送去解码');
  assert.equal(calls.setIcon, 1);
});

test('底图候选全缺时用空图清掉覆盖图标（绝不静默跳过）', () => {
  const { deps, calls, windowRef } = fakeDeps();
  let cleared = 0;
  const icons = [];
  deps.app.dock.setIcon = (image) => {
    icons.push(image);
    calls.setIcon += 1;
  };
  deps.nativeImage.createEmpty = () => {
    cleared += 1;
    return { isEmpty: () => true };
  };
  const dock = createDockProgress({
    enabled: true,
    iconPaths: [MISSING],
    deps,
    windowRef,
  });
  dock.set({ pngDataUrl: 'data:image/png;base64,FFFF', percentText: '98.1%', etaText: '0:00' });
  dock.reset();
  assert.equal(cleared, 1, '底图缺失时必须走 createEmpty 兜底');
  assert.equal(calls.setIcon, 2, '复位必须真的调用 setIcon（旧实现静默跳过）');
  assert.ok(icons.at(-1) && icons.at(-1).isEmpty(), '最后一张必须是空图而不是进度图');
});

test('渲染层随 begin 送来的底图可当二道兜底', () => {
  const { deps, calls, windowRef } = fakeDeps();
  const urls = [];
  deps.nativeImage.createFromDataURL = (url) => {
    urls.push(url);
    return { isEmpty: () => false, toDataURL: () => url };
  };
  const dock = createDockProgress({ enabled: true, iconPaths: [MISSING], deps, windowRef });
  dock.begin({ basePngDataUrl: 'data:image/png;base64,R0lGOD' });
  dock.set({ pngDataUrl: 'data:image/png;base64,GGGG', percentText: '42.0%', etaText: '1:00' });
  dock.reset();
  assert.equal(urls.filter((u) => u === 'data:image/png;base64,R0lGOD').length, 1, '底图只解析一次');
  assert.equal(dock._debug().hasBase, true, '复位时有底图可用，不必退到空图');
  assert.equal(calls.setIcon, 2);
});

test('silent 收尾：复位图标与释放休眠锁，但不弹通知/不弹跳', () => {
  const { deps, calls, windowRef } = fakeDeps({ focused: false });
  const dock = createDockProgress({ enabled: true, iconPaths: [__filename], deps, windowRef });
  dock.begin();
  dock.set({ pngDataUrl: 'data:image/png;base64,HHHH', percentText: '100.0%', etaText: '0:00' });
  const before = calls.setIcon;
  dock.finish({ status: 'done', title: '成片导出完成', body: 'x.mp4', silent: true });
  assert.equal(calls.stop, 1, 'silent 也必须释放休眠锁');
  assert.ok(calls.setIcon > before, 'silent 也必须复位图标');
  assert.equal(calls.bounce, 0);
  assert.equal(calls.notifications.length, 0);
});
