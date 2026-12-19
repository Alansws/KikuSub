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

  it('ReviewStage.svelte 包含 .frame-fullscreen、ReviewFullscreenHud、高特异性全屏样式、固定字幕位与切页退出逻辑', () => {
    const stageSrc = read('renderer/src/components/review/ReviewStage.svelte');
    assert.match(stageSrc, /\.frame-fullscreen/);
    assert.match(stageSrc, /<ReviewFullscreenHud\s*\/>/);
    assert.match(stageSrc, /\.stage\s+\.player\s+\.frame:fullscreen,\s*\.stage\s+\.player\s+\.frame\.is-fullscreen/);
    assert.doesNotMatch(stageSrc, /hud-open/, '全屏字幕位置必须固定，不得随控制条显隐上下跳动');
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

  it('stageFullscreen.cjs 按正确顺序切换 Simple Fullscreen、恢复焦点与 Maximize 尺寸', async () => {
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

  it('App.svelte 与 stageFullscreen.svelte.ts 提供退出全屏纯黑溶解幕（.fs-exit-veil）', () => {
    const appSrc = read('renderer/src/App.svelte');
    const fsSrc = read('renderer/src/lib/stageFullscreen.svelte.ts');
    assert.match(appSrc, /class="fs-exit-veil"/);
    assert.match(appSrc, /stageFullscreen\.exitVeil\s*!==\s*'idle'/);
    assert.match(fsSrc, /exitVeil\s*:\s*'idle'/);
    assert.match(fsSrc, /stageFullscreen\.exitVeil\s*=\s*'hold'/);
    assert.match(fsSrc, /stageFullscreen\.exitVeil\s*=\s*'fade'/);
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

  it('App.svelte 全屏键盘白名单守卫排在 ⌘,（openSettings）与 commandPalette 之前', () => {
    const appSrc = read('renderer/src/App.svelte');
    assert.match(appSrc, /\bFULLSCREEN_ALLOWED_ACTIONS\b/);
    const onKeyIdx = appSrc.indexOf('function onKey(');
    assert.ok(onKeyIdx !== -1, 'App.svelte 未找到 function onKey');
    const fsGuardIdx = appSrc.indexOf('if (stageFullscreen.active)', onKeyIdx);
    const settingsIdx = appSrc.indexOf('openSettings()', onKeyIdx);
    const cmdEscapeIdx = appSrc.indexOf("commandPalette.open && e.key === 'Escape'", onKeyIdx);
    assert.ok(fsGuardIdx !== -1, 'App.svelte 缺少 stageFullscreen.active 键盘白名单守卫');
    assert.ok(settingsIdx !== -1, 'App.svelte onKey 内未找到 openSettings()');
    assert.ok(fsGuardIdx < settingsIdx, '全屏键盘白名单守卫必须排在 ⌘, openSettings() 之前');
    assert.ok(fsGuardIdx < cmdEscapeIdx, '全屏键盘白名单守卫必须排在 commandPalette 之前');
  });

  it('ReviewFullscreenHud.svelte 修复了反转布尔值并接入悬停保活与节流擦洗', () => {
    const hudSrc = read('renderer/src/components/review/ReviewFullscreenHud.svelte');
    assert.doesNotMatch(
      hudSrc,
      /pingFullscreenHud\(!play\.playing\)/,
      '不得传反 !play.playing 给 pingFullscreenHud',
    );
    assert.match(hudSrc, /\bholdFullscreenHud\b/);
    assert.match(hudSrc, /\breleaseFullscreenHud\b/);
    assert.match(hudSrc, /\bpausePlayback\b/);
    assert.match(hudSrc, /\bresetCondensedTracking\b/);
    assert.match(hudSrc, /tabindex="-1"/);
  });

  it('ReviewStage.svelte 支持全屏光标隐藏、长字幕折行与关闭画面态保护', () => {
    const stageSrc = read('renderer/src/components/review/ReviewStage.svelte');
    assert.match(stageSrc, /class:cursor-hidden=\{stageFullscreen\.active\s*&&\s*!stageFullscreen\.hudVisible\}/);
    assert.match(stageSrc, /\.cursor-hidden\s*\{[^}]*cursor:\s*none/);
    assert.match(stageSrc, /\.frame\.is-fullscreen\s+\.caption\s+span[\s\S]*?white-space:\s*normal/);
    assert.match(stageSrc, /if\s*\(stageFullscreen\.active\)\s*closed\s*=\s*false/);
    assert.doesNotMatch(stageSrc, /hud-open/);
  });

  it('waveformCanvas.ts 全屏态短路绘制，stageFullscreen.svelte.ts 持有悬停锁并退出补绘', () => {
    const waveSrc = read('renderer/src/lib/waveformCanvas.ts');
    const fsSrc = read('renderer/src/lib/stageFullscreen.svelte.ts');
    assert.match(waveSrc, /dataset\.stageFullscreen\s*===\s*'1'/);
    assert.match(waveSrc, /export function flushDeferredWaveformPaint\b/);
    assert.match(fsSrc, /\bhudHeld\b/);
    assert.match(fsSrc, /\bflushDeferredWaveformPaint\b/);
    assert.match(fsSrc, /\bpendingDesired\b/);
  });
});
