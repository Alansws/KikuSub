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
