'use strict';

/**
 * 无窗口铁律的单元测试（AGENTS.md §0.5）。
 *
 * 这组用例守的是「默认行为」而不是某次截图的结果：判定一旦退回「开发模式直接 show」，
 * 智能体改功能的每一条命令都会在用户桌面上弹窗，而单看某次改动是察觉不到的。
 */

const test = require('node:test');
const assert = require('node:assert/strict');
const {
  REASON,
  NO_WINDOW_REFUSAL,
  resolveWindowMode,
  resolveShotOptions,
  shouldMuteShotAudio,
} = require('../main/windowmode.cjs');

test('截图取证永远不显示窗口（打包版也一样）', () => {
  for (const isPackaged of [false, true]) {
    const mode = resolveWindowMode({ isPackaged, shotPath: '/tmp/kikusub.png', env: {} });
    assert.deepEqual(mode, { visible: false, reason: REASON.SCREENSHOT });
  }
});

test('KIKUSUB_NO_WINDOW=1 是压过一切的总开关', () => {
  for (const isPackaged of [false, true]) {
    const mode = resolveWindowMode({
      isPackaged,
      env: { KIKUSUB_NO_WINDOW: '1', KIKUSUB_ALLOW_WINDOW: '1' },
    });
    assert.deepEqual(mode, { visible: false, reason: REASON.NO_WINDOW_ENV });
  }
});

test('开发模式默认拒绝：智能体的 `npx electron .` 走这条', () => {
  assert.deepEqual(resolveWindowMode({ isPackaged: false, env: {} }), {
    visible: false,
    reason: REASON.DEV_GUARD,
  });
  // 只认显式的 1：环境里随手一个 true 不该把窗口放出来
  for (const value of ['true', 'yes', '0', '']) {
    const mode = resolveWindowMode({ isPackaged: false, env: { KIKUSUB_ALLOW_WINDOW: value } });
    assert.equal(mode.reason, REASON.DEV_GUARD);
  }
});

test('显式许可 / 打包版才显示', () => {
  assert.deepEqual(
    resolveWindowMode({ isPackaged: false, env: { KIKUSUB_ALLOW_WINDOW: '1' } }),
    { visible: true, reason: REASON.ALLOWED },
  );
  assert.deepEqual(resolveWindowMode({ isPackaged: true, env: {} }), {
    visible: true,
    reason: REASON.PACKAGED,
  });
});

test('拒绝信息必须指路（截图怎么做、人类入口是什么）', () => {
  assert.match(NO_WINDOW_REFUSAL, /--screenshot/);
  assert.match(NO_WINDOW_REFUSAL, /KIKUSUB_ALLOW_WINDOW=1/);
  assert.match(NO_WINDOW_REFUSAL, /npm start/);
  assert.match(NO_WINDOW_REFUSAL, /AGENTS\.md/);
});

test('取证参数：命令行与环境变量两条路都能取到路径，坏参数不炸', () => {
  assert.equal(resolveShotOptions(['--screenshot=/tmp/a.png'], {}).shotPath, '/tmp/a.png');
  assert.equal(resolveShotOptions([], { KIKUSUB_SHOT: '/tmp/b.png' }).shotPath, '/tmp/b.png');
  // 环境变量优先（打包版带 `--screenshot=` 会被 Chromium 拒掉）
  assert.equal(
    resolveShotOptions(['--screenshot=/tmp/a.png'], { KIKUSUB_SHOT: '/tmp/b.png' }).shotPath,
    '/tmp/b.png',
  );
  // `--screenshot` 不带值时给默认落点，而不是 null
  assert.equal(resolveShotOptions(['--screenshot'], {}).shotPath, '/tmp/kikusub-app.png');
  assert.equal(resolveShotOptions([], {}).shotPath, null, '没有截图参数就不该有落点');
});

test('取证参数：等待时长与窗口尺寸', () => {
  assert.equal(resolveShotOptions([], {}).delayMs, 5500);
  assert.equal(resolveShotOptions([], { KIKUSUB_SHOT_DELAY: '3000' }).delayMs, 3000);
  assert.equal(resolveShotOptions([], {}).size, null);
  assert.deepEqual(resolveShotOptions([], { KIKUSUB_WIN_SIZE: '880x700' }).size, {
    width: 880,
    height: 700,
  });
  assert.equal(resolveShotOptions([], { KIKUSUB_WIN_SIZE: '880' }).size, null, '格式不对就当没设');
});

test('取证全程静音：只在截图路径，且可显式要求保留声音', () => {
  assert.equal(shouldMuteShotAudio({ shotPath: '/tmp/a.png', env: {} }), true);
  assert.equal(shouldMuteShotAudio({ shotPath: null, env: {} }), false, '正常启动不许静音');
  assert.equal(
    shouldMuteShotAudio({ shotPath: '/tmp/a.png', env: { KIKUSUB_KEEP_AUDIO: '1' } }),
    false,
    '要听声音时设 KIKUSUB_KEEP_AUDIO=1',
  );
});
