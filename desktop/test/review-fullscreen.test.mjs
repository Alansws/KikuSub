import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(__dirname, '..');

function read(rel) {
  return fs.readFileSync(path.join(root, rel), 'utf8');
}

describe('核对台全屏播放器结构与接线守卫', () => {
  it('Icon.svelte 包含 expand 与 compress 图标路径', () => {
    const iconSrc = read('renderer/src/components/Icon.svelte');
    assert.match(iconSrc, /\bexpand\s*:/);
    assert.match(iconSrc, /\bcompress\s*:/);
  });

  it('stageFullscreen.svelte.ts 提供完整状态机与降级能力', () => {
    const fsSrc = read('renderer/src/lib/stageFullscreen.svelte.ts');
    for (const sym of [
      'stageFullscreen',
      'enterStageFullscreen',
      'exitStageFullscreen',
      'toggleStageFullscreen',
      'pingFullscreenHud',
      'bindFullscreenSync',
    ]) {
      assert.match(fsSrc, new RegExp(`export (?:const|async function|function) ${sym}\\b`));
    }
    assert.match(fsSrc, /requestFullscreen/);
    assert.match(fsSrc, /fallback/);
  });

  it('ReviewStage.svelte 包含 .frame-fullscreen、ReviewFullscreenHud、高特异性全屏样式与切页退出逻辑', () => {
    const stageSrc = read('renderer/src/components/review/ReviewStage.svelte');
    assert.match(stageSrc, /\.frame-fullscreen/);
    assert.match(stageSrc, /<ReviewFullscreenHud\s*\/>/);
    assert.match(stageSrc, /\.stage\s+\.player\s+\.frame:fullscreen,\s*\.stage\s+\.player\s+\.frame\.is-fullscreen/);
    assert.match(stageSrc, /app\.view\s*!==\s*'review'/);
    assert.match(stageSrc, /exitStageFullscreen/);
  });

  it('App.svelte 在 Escape 链顶部优先拦截 stageFullscreen.active', () => {
    const appSrc = read('renderer/src/App.svelte');
    const fsEscapeIdx = appSrc.indexOf("stageFullscreen.active && e.key === 'Escape'");
    const cmdEscapeIdx = appSrc.indexOf("commandPalette.open && e.key === 'Escape'");
    assert.ok(fsEscapeIdx !== -1, 'App.svelte 缺少 stageFullscreen.active Escape 拦截');
    assert.ok(cmdEscapeIdx !== -1, 'App.svelte 缺少 commandPalette.open Escape 拦截');
    assert.ok(fsEscapeIdx < cmdEscapeIdx, 'stageFullscreen.active 必须排在 commandPalette.open 之前');
  });

  it('ReviewFullscreenHud.svelte 使用 setRate 而非不存在的 setPlaybackRate', () => {
    const hudSrc = read('renderer/src/components/review/ReviewFullscreenHud.svelte');
    assert.match(hudSrc, /\bsetRate\b/);
    assert.doesNotMatch(hudSrc, /\bsetPlaybackRate\b/);
  });

  it('ReviewView.svelte 未新增任何全屏相关 props', () => {
    const reviewSrc = read('renderer/src/views/ReviewView.svelte');
    assert.doesNotMatch(reviewSrc, /stageFullscreen|ReviewFullscreenHud|onfullscreen/i);
  });

  it('stageFullscreen.cjs 按正确顺序切换 Simple Fullscreen、恢复焦点与 Maximize 尺寸并支持分阶段退出防闪屏', async () => {
    const { createRequire } = await import('node:module');
    const require = createRequire(import.meta.url);
    const { applyStageFullscreen } = require('../main/stageFullscreen.cjs');

    const calls = [];
    const maximizedBounds = { x: 0, y: 25, width: 1512, height: 957 };
    const mockWin = {
      isDestroyed: () => false,
      isFullScreen: () => false,
      isSimpleFullScreen: () => calls.filter((c) => c[0] === 'simple').at(-1)?.[1] ?? false,
      getBounds: () => ({ ...maximizedBounds }),
      setBounds: (b, animate) => calls.push(['setBounds', b, animate]),
      setWindowButtonVisibility: (v) => calls.push(['buttons', v]),
      setVibrancy: (v) => calls.push(['vibrancy', v]),
      setBackgroundColor: (v) => calls.push(['bg', v]),
      setSimpleFullScreen: (v) => calls.push(['simple', v]),
      focus: () => calls.push(['focus']),
      focusOnWebView: () => calls.push(['focusOnWebView']),
      webContents: { focus: () => calls.push(['webContents.focus']) },
    };
    const state = {
      enteredSimpleFullscreen: false,
      pendingVibrancyRestore: false,
      savedBounds: null,
    };

    const enterRes = applyStageFullscreen(mockWin, true, state, { focusDelayMs: 0 });
    assert.deepEqual(enterRes, { ok: true, active: true, simple: true });
    assert.deepEqual(state.savedBounds, maximizedBounds);
    assert.deepEqual(calls, [
      ['buttons', false],
      ['vibrancy', null],
      ['bg', '#000000'],
      ['simple', true],
      ['focus'],
      ['focusOnWebView'],
      ['webContents.focus'],
    ]);

    // 两阶段退出：先不透明底色缩窗 + 还原 Raycast Maximize bounds + 恢复焦点，待渲染层落帧后再恢复 vibrancy + 焦点
    calls.length = 0;
    const shrinkRes = applyStageFullscreen(mockWin, false, state, {
      deferVibrancy: true,
      surfaceBg: '#f5f5f7',
      focusDelayMs: 0,
    });
    assert.deepEqual(shrinkRes, { ok: true, active: false, simple: false });
    assert.equal(state.pendingVibrancyRestore, true);
    assert.equal(state.savedBounds, null);
    assert.deepEqual(calls, [
      ['bg', '#f5f5f7'],
      ['simple', false],
      ['setBounds', maximizedBounds, false],
      ['buttons', true],
      ['focus'],
      ['focusOnWebView'],
      ['webContents.focus'],
    ]);

    calls.length = 0;
    const finalizeRes = applyStageFullscreen(mockWin, false, state, {
      finalizeVibrancy: true,
      focusDelayMs: 0,
    });
    assert.deepEqual(finalizeRes, { ok: true, active: false, simple: false });
    assert.equal(state.pendingVibrancyRestore, false);
    assert.deepEqual(calls, [
      ['bg', '#00000000'],
      ['vibrancy', 'sidebar'],
      ['focus'],
      ['focusOnWebView'],
      ['webContents.focus'],
    ]);

    // 兼容单步直接退出路径（同样还原 savedBounds）
    calls.length = 0;
    applyStageFullscreen(mockWin, true, state, { focusDelayMs: 0 });
    calls.length = 0;
    const exitRes = applyStageFullscreen(mockWin, false, state, { focusDelayMs: 0 });
    assert.deepEqual(exitRes, { ok: true, active: false, simple: false });
    assert.equal(state.savedBounds, null);
    assert.deepEqual(calls, [
      ['simple', false],
      ['setBounds', maximizedBounds, false],
      ['bg', '#00000000'],
      ['vibrancy', 'sidebar'],
      ['buttons', true],
      ['focus'],
      ['focusOnWebView'],
      ['webContents.focus'],
    ]);

    calls.length = 0;
    const nativeWin = { ...mockWin, isFullScreen: () => true };
    const nativeRes = applyStageFullscreen(nativeWin, true, state, { focusDelayMs: 0 });
    assert.deepEqual(nativeRes, { ok: true, active: true, simple: false });
    assert.equal(state.savedBounds, null);
    assert.deepEqual(calls, [['focus'], ['focusOnWebView'], ['webContents.focus']]);
  });

  it('windowState.cjs 在 isSimpleFullScreen() 为真时不落盘 bounds', async () => {
    const { createRequire } = await import('node:module');
    const os = await import('node:os');
    const require = createRequire(import.meta.url);
    const { attachWindowState } = require('../main/windowState.cjs');

    const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'kikusub-ws-'));
    const handlers = {};
    const mockWin = {
      isDestroyed: () => false,
      isMinimized: () => false,
      isFullScreen: () => false,
      isSimpleFullScreen: () => true,
      getNormalBounds: () => ({ x: 0, y: 0, width: 1280, height: 800 }),
      on: (evt, fn) => {
        handlers[evt] = fn;
      },
    };
    attachWindowState(mockWin, tmpDir);
    handlers.close();
    assert.equal(fs.existsSync(path.join(tmpDir, 'window-state.json')), false);
    fs.rmSync(tmpDir, { recursive: true, force: true });
  });

  it('App.svelte 的 .view-enter.animated 不保留 forwards/both，且全屏时禁用动画包含块', () => {
    const appSrc = read('renderer/src/App.svelte');
    const rule = appSrc.match(/\.view-enter\.animated\s*\{([^}]*)\}/);
    assert.ok(rule, 'App.svelte 中未找到 .view-enter.animated 样式规则');
    assert.doesNotMatch(
      rule[1],
      /\b(?:both|forwards)\b/,
      '.view-enter.animated 不得使用 both/forwards，否则 transform 动画结束态会永久充当 position: fixed 包含块并裁切全屏画面',
    );
    assert.match(
      appSrc,
      /class:animated=\{viewsAnimate\s*&&\s*app\.view\s*===\s*'review'\s*&&\s*!stageFullscreen\.active\}/,
      'App.svelte 的 review .view-enter 必须在 stageFullscreen.active 为真时关闭 .animated',
    );
  });
});
