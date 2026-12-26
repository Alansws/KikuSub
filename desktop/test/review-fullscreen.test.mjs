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

  it('appShortcuts.svelte.ts 在 Escape 链顶部优先拦截 stageFullscreen.active', () => {
    const appSrc = read('renderer/src/lib/appShortcuts.svelte.ts');
    const fsEscapeIdx = appSrc.indexOf("stageFullscreen.active && e.key === 'Escape'");
    const cmdEscapeIdx = appSrc.indexOf("commandPalette.open && e.key === 'Escape'");
    assert.ok(fsEscapeIdx !== -1, 'appShortcuts.svelte.ts 缺少 stageFullscreen.active Escape 拦截');
    assert.ok(cmdEscapeIdx !== -1, 'appShortcuts.svelte.ts 缺少 commandPalette.open Escape 拦截');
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

  it('appShortcuts.svelte.ts 全屏键盘白名单守卫排在 ⌘,（openSettings）与 commandPalette 之前', () => {
    const appSrc = read('renderer/src/lib/appShortcuts.svelte.ts');
    assert.match(appSrc, /\bFULLSCREEN_ALLOWED_ACTIONS\b/);
    const onKeyIdx = appSrc.indexOf('function onKey(');
    assert.ok(onKeyIdx !== -1, 'appShortcuts.svelte.ts 未找到 function onKey');
    const fsGuardIdx = appSrc.indexOf('if (stageFullscreen.active)', onKeyIdx);
    const settingsIdx = appSrc.indexOf('openSettings()', onKeyIdx);
    const cmdEscapeIdx = appSrc.indexOf("commandPalette.open && e.key === 'Escape'", onKeyIdx);
    assert.ok(fsGuardIdx !== -1, 'appShortcuts.svelte.ts 缺少 stageFullscreen.active 键盘白名单守卫');
    assert.ok(settingsIdx !== -1, 'appShortcuts.svelte.ts onKey 内未找到 openSettings()');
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
    assert.match(
      stageSrc,
      /\.cursor-hidden\s*,[\s\S]*?\.cursor-hidden\s+\*\s*\{[^}]*cursor:\s*none\s*!important/,
    );
    assert.match(
      stageSrc,
      /\.frame\.is-fullscreen\s+\.caption\s+(?:>\s*)?(?:span|\.cap-line)[\s\S]*?white-space:\s*normal/,
    );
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

  it('createFullscreenCursorBridge 在静止零开销、窗口内注入 mouseMove+IPC、移出补 mouseLeave、失焦跳过', async () => {
    const { createRequire } = await import('node:module');
    const require = createRequire(import.meta.url);
    const { createFullscreenCursorBridge } = require('../main/stageFullscreen.cjs');

    let cursor = { x: 200, y: 150 };
    let focused = true;
    const inputEvents = [];
    const ipcEvents = [];
    const mockScreen = { getCursorScreenPoint: () => ({ ...cursor }) };
    const mockWin = {
      isDestroyed: () => false,
      isFocused: () => focused,
      isMinimized: () => false,
      getContentBounds: () => ({ x: 100, y: 50, width: 1000, height: 600 }),
      webContents: {
        sendInputEvent: (evt) => inputEvents.push(evt),
        send: (ch, payload) => ipcEvents.push([ch, payload]),
      },
    };

    const bridge = createFullscreenCursorBridge(mockWin, mockScreen, { intervalMs: 5000 });
    bridge.start();
    assert.equal(bridge.isRunning(), true);

    // 静止时不发送任何事件
    bridge.poll();
    assert.equal(inputEvents.length, 0);
    assert.equal(ipcEvents.length, 0);

    // 窗口内移动：局部坐标 (240-100=140, 180-50=130)，dx=40, dy=30
    cursor = { x: 240, y: 180 };
    bridge.poll();
    assert.deepEqual(inputEvents, [{ type: 'mouseMove', x: 140, y: 130 }]);
    assert.deepEqual(ipcEvents, [['stage-fullscreen:cursor-move', { x: 140, y: 130, dx: 40, dy: 30 }]]);

    // 再次静止：不重复发送
    bridge.poll();
    assert.equal(inputEvents.length, 1);
    assert.equal(ipcEvents.length, 1);

    // 移出窗口：仅补发一次 mouseLeave
    cursor = { x: 1200, y: 180 };
    bridge.poll();
    assert.deepEqual(inputEvents.at(-1), { type: 'mouseLeave', x: 1100, y: 130 });
    assert.equal(ipcEvents.length, 1);

    // 持续在窗口外移动：不再重复发 mouseLeave
    cursor = { x: 1250, y: 180 };
    bridge.poll();
    assert.equal(inputEvents.length, 2);

    // 窗口失焦时跳过
    focused = false;
    cursor = { x: 300, y: 200 };
    bridge.poll();
    assert.equal(inputEvents.length, 2);
    assert.equal(ipcEvents.length, 1);

    // stop 后彻底停止
    bridge.stop();
    assert.equal(bridge.isRunning(), false);
  });

  it('applyStageFullscreen 集成光标桥接生命周期、防 closed 监听器泄漏与 sync-cursor IPC', async () => {
    const { createRequire } = await import('node:module');
    const require = createRequire(import.meta.url);
    const { applyStageFullscreen, registerStageFullscreenIpc } = require('../main/stageFullscreen.cjs');

    const calls = [];
    const inputEvents = [];
    let closedListeners = 0;
    const mockScreen = { getCursorScreenPoint: () => ({ x: 320, y: 240 }) };
    const mockWin = {
      isDestroyed: () => false,
      isFocused: () => true,
      isMinimized: () => false,
      isFullScreen: () => false,
      isSimpleFullScreen: () => calls.filter((c) => c[0] === 'simple').at(-1)?.[1] ?? false,
      getBounds: () => ({ x: 0, y: 25, width: 1440, height: 900 }),
      getContentBounds: () => ({ x: 0, y: 25, width: 1440, height: 900 }),
      setBounds: (b, animate) => calls.push(['setBounds', b, animate]),
      setWindowButtonVisibility: (v) => calls.push(['buttons', v]),
      setVibrancy: (v) => calls.push(['vibrancy', v]),
      setBackgroundColor: (v) => calls.push(['bg', v]),
      setSimpleFullScreen: (v) => calls.push(['simple', v]),
      focus: () => calls.push(['focus']),
      focusOnWebView: () => calls.push(['focusOnWebView']),
      once: (evt) => {
        if (evt === 'closed') closedListeners += 1;
      },
      webContents: {
        focus: () => calls.push(['webContents.focus']),
        sendInputEvent: (evt) => inputEvents.push(evt),
        send: () => {},
      },
    };
    const state = { enteredSimpleFullscreen: false, savedBounds: null };

    applyStageFullscreen(mockWin, true, state, { focusDelayMs: 0, screen: mockScreen, cursorPollMs: 5000 });
    assert.ok(state.cursorBridge && state.cursorBridge.isRunning(), '进入 Simple Fullscreen 后应启动光标桥接');
    assert.equal(closedListeners, 1);

    // 退出时停止桥接并补发一次 mouseMove 同步常规工作台悬停
    applyStageFullscreen(mockWin, false, state, { focusDelayMs: 0, screen: mockScreen, cursorPollMs: 5000 });
    assert.equal(state.cursorBridge, null);
    assert.deepEqual(inputEvents, [{ type: 'mouseMove', x: 320, y: 215 }]);

    // 再次进入不重复绑定 closed 监听器
    applyStageFullscreen(mockWin, true, state, { focusDelayMs: 0, screen: mockScreen, cursorPollMs: 5000 });
    assert.equal(closedListeners, 1, '同一窗口反复进出全屏不得重复绑定 closed 监听器');
    applyStageFullscreen(mockWin, false, state, { focusDelayMs: 0, screen: mockScreen, cursorPollMs: 5000 });

    // 验证 registerStageFullscreenIpc 注册了 stage-fullscreen:sync-cursor
    const registeredHandlers = new Set();
    const registeredOn = new Map();
    registerStageFullscreenIpc({
      ipcMain: {
        handle: (ch) => registeredHandlers.add(ch),
        on: (ch, fn) => registeredOn.set(ch, fn),
      },
      screen: mockScreen,
      getWindow: () => mockWin,
    });
    assert.ok(registeredHandlers.has('window:set-stage-fullscreen'));
    assert.ok(registeredOn.has('stage-fullscreen:sync-cursor'));
  });

  it('stageFullscreen.svelte.ts 提供 IINA 状态机微抖动阈值、位移计算与光标同步', () => {
    const fsSrc = read('renderer/src/lib/stageFullscreen.svelte.ts');
    assert.match(fsSrc, /export function notifyFullscreenPointerMove\b/);
    assert.match(fsSrc, /export function syncFullscreenPlayingState\b/);
    assert.match(fsSrc, /\bHUD_WAKE_DISTANCE_PX\b/);
    assert.match(fsSrc, /Math\.hypot\(/);
    assert.match(fsSrc, /syncFullscreenCursor/);
  });

  it('防 Dock 遮挡高度、光标显式复位与全屏单/双击防冲突守卫', () => {
    const hudSrc = read('renderer/src/components/review/ReviewFullscreenHud.svelte');
    const stageSrc = read('renderer/src/components/review/ReviewStage.svelte');

    assert.match(hudSrc, /bottom:\s*clamp\(44px,\s*5\.5vh,\s*64px\)/);
    assert.doesNotMatch(hudSrc, /bottom:\s*var\(--sp-5\)/);
    assert.match(hudSrc, /class:scrubbing/);
    assert.match(hudSrc, /\bsyncFullscreenPlayingState\b/);
    assert.match(hudSrc, /pointerInsideHud\s*=\s*false/);

    assert.match(stageSrc, /\bonFullscreenCursorMove\b/);
    assert.match(stageSrc, /\.frame\.is-fullscreen\s*\{[\s\S]*?cursor:\s*default;/);
    assert.match(
      stageSrc,
      /\.frame\.is-fullscreen\.cursor-hidden,\s*[\s\S]*?\.frame\.is-fullscreen\.cursor-hidden\s+\*\s*\{[^}]*cursor:\s*none\s*!important/,
    );
    assert.match(stageSrc, /bottom:\s*clamp\(102px,\s*12vh,\s*124px\)/);
    assert.match(stageSrc, /function onFrameDblClick[\s\S]*?clearSingleClickTimer\(\)/);
    assert.match(stageSrc, /\bpointerDownOnBlank\b/);
    assert.match(stageSrc, /e\.detail\s*>=\s*2/);
  });

  it('防止全屏「双语 → 译文 → 原文」切回原文时被默认双语 $effect 强行翻回双语', () => {
    const reviewSrc = read('renderer/src/views/ReviewView.svelte');
    const transSrc = read('renderer/src/lib/translations.svelte.ts');

    const effectMatch = reviewSrc.match(/\$effect\(\(\)\s*=>\s*\{[^}]*claimTranslationDefault\(\)[^}]*\}\);/);
    assert.ok(effectMatch, 'ReviewView.svelte 未找到默认双语 $effect');
    assert.doesNotMatch(
      effectMatch[0],
      /if\s*\([^)]*app\.track\s*!==\s*'source'[^)]*\)\s*return\b/,
      '默认双语 $effect 不得在提前 return 中跳过非 source 态，否则从未消耗名额',
    );
    assert.match(
      effectMatch[0],
      /claimTranslationDefault\(\)\s*&&\s*app\.track\s*===\s*'source'/,
      '必须先调用 claimTranslationDefault() 消耗名额，再判断 app.track === \'source\'',
    );

    const setTrackMatch = transSrc.match(/export function setTrackMode\([\s\S]*?\n\}/);
    assert.ok(setTrackMatch, 'translations.svelte.ts 未找到 setTrackMode');
    assert.match(
      setTrackMatch[0],
      /markTranslationDefaultClaimed\(\)/,
      'setTrackMode 必须调用 markTranslationDefaultClaimed() 封死启动自动翻双语名额',
    );
  });
});
