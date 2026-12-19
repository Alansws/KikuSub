/**
 * 核对台全屏控制器（2026-12-18）。
 *
 * 使用 Electron Simple Fullscreen 替代触发 macOS Space 切换动画的 HTML5 Fullscreen，
 * 并在进入前隐藏红绿灯、移除 vibrancy、设置纯黑背景，彻底消除进入/退出全屏的白色闪屏。
 */

function restoreWindowFocus(win) {
  if (!win || (typeof win.isDestroyed === 'function' && win.isDestroyed())) return;
  if (typeof win.focus === 'function') {
    win.focus();
  }
  if (typeof win.focusOnWebView === 'function') {
    win.focusOnWebView();
  }
  if (win.webContents && typeof win.webContents.focus === 'function') {
    win.webContents.focus();
  }
}

function scheduleFocusRestore(win, delayMs = 60) {
  if (delayMs <= 0) return;
  const timer = setTimeout(() => restoreWindowFocus(win), delayMs);
  if (timer && typeof timer.unref === 'function') {
    timer.unref();
  }
}

function isValidBounds(bounds) {
  return Boolean(
    bounds &&
      typeof bounds === 'object' &&
      [bounds.x, bounds.y, bounds.width, bounds.height].every(Number.isFinite) &&
      bounds.width > 0 &&
      bounds.height > 0,
  );
}

function captureWindowBounds(win) {
  if (!win || typeof win.getBounds !== 'function') return null;
  const cur = win.getBounds();
  if (!isValidBounds(cur)) return null;
  return { x: cur.x, y: cur.y, width: cur.width, height: cur.height };
}

function restoreSavedBounds(win, state) {
  if (!state.savedBounds) return;
  if (win && typeof win.setBounds === 'function') {
    win.setBounds(state.savedBounds, false);
  }
  state.savedBounds = null;
}

const DEFAULT_CURSOR_POLL_MS = 32;

function getWindowContentBounds(win) {
  if (!win) return null;
  const bounds =
    typeof win.getContentBounds === 'function'
      ? win.getContentBounds()
      : typeof win.getBounds === 'function'
        ? win.getBounds()
        : null;
  return isValidBounds(bounds) ? bounds : null;
}

function createFullscreenCursorBridge(win, screenApi, opts = {}) {
  const intervalMs =
    opts.intervalMs !== undefined ? opts.intervalMs : DEFAULT_CURSOR_POLL_MS;
  let timer = null;
  let lastScreenX = null;
  let lastScreenY = null;
  let wasInside = false;

  function readCursorPoint() {
    if (!screenApi || typeof screenApi.getCursorScreenPoint !== 'function') return null;
    try {
      const pt = screenApi.getCursorScreenPoint();
      if (!pt || !Number.isFinite(pt.x) || !Number.isFinite(pt.y)) return null;
      return pt;
    } catch {
      return null;
    }
  }

  function safeSendInputEvent(evt) {
    if (!win || (typeof win.isDestroyed === 'function' && win.isDestroyed())) return;
    if (!win.webContents || typeof win.webContents.sendInputEvent !== 'function') return;
    try {
      win.webContents.sendInputEvent(evt);
    } catch {
      // 忽略窗口关闭竞态
    }
  }

  function safeSendIpc(channel, payload) {
    if (!win || (typeof win.isDestroyed === 'function' && win.isDestroyed())) return;
    if (!win.webContents || typeof win.webContents.send !== 'function') return;
    try {
      win.webContents.send(channel, payload);
    } catch {
      // 忽略窗口关闭竞态
    }
  }

  function stop() {
    if (timer !== null) {
      clearInterval(timer);
      timer = null;
    }
    lastScreenX = null;
    lastScreenY = null;
    wasInside = false;
  }

  function syncCurrentCursorOnce() {
    if (!win || (typeof win.isDestroyed === 'function' && win.isDestroyed())) return false;
    const pt = readCursorPoint();
    if (!pt) return false;
    const bounds = getWindowContentBounds(win);
    if (!bounds) return false;
    const x = Math.round(pt.x - bounds.x);
    const y = Math.round(pt.y - bounds.y);
    const inside = x >= 0 && x < bounds.width && y >= 0 && y < bounds.height;
    if (!inside) return false;
    safeSendInputEvent({ type: 'mouseMove', x, y });
    return true;
  }

  function poll() {
    if (!win || (typeof win.isDestroyed === 'function' && win.isDestroyed())) {
      stop();
      return;
    }
    if (
      (typeof win.isFocused === 'function' && !win.isFocused()) ||
      (typeof win.isMinimized === 'function' && win.isMinimized())
    ) {
      lastScreenX = null;
      lastScreenY = null;
      wasInside = false;
      return;
    }
    const pt = readCursorPoint();
    if (!pt) return;
    if (pt.x === lastScreenX && pt.y === lastScreenY) return;

    const dx = lastScreenX === null ? 0 : pt.x - lastScreenX;
    const dy = lastScreenY === null ? 0 : pt.y - lastScreenY;
    lastScreenX = pt.x;
    lastScreenY = pt.y;

    const bounds = getWindowContentBounds(win);
    if (!bounds) return;
    const x = Math.round(pt.x - bounds.x);
    const y = Math.round(pt.y - bounds.y);
    const inside = x >= 0 && x < bounds.width && y >= 0 && y < bounds.height;

    if (inside) {
      wasInside = true;
      safeSendInputEvent({ type: 'mouseMove', x, y });
      safeSendIpc('stage-fullscreen:cursor-move', { x, y, dx, dy });
    } else if (wasInside) {
      wasInside = false;
      safeSendInputEvent({ type: 'mouseLeave', x, y });
    }
  }

  function start() {
    if (timer !== null) return;
    if (!screenApi || typeof screenApi.getCursorScreenPoint !== 'function') return;
    if (!Number.isFinite(intervalMs) || intervalMs <= 0) return;

    const pt = readCursorPoint();
    if (pt) {
      lastScreenX = pt.x;
      lastScreenY = pt.y;
      const bounds = getWindowContentBounds(win);
      if (bounds) {
        const x = Math.round(pt.x - bounds.x);
        const y = Math.round(pt.y - bounds.y);
        wasInside = x >= 0 && x < bounds.width && y >= 0 && y < bounds.height;
      }
    }
    timer = setInterval(poll, intervalMs);
    if (timer && typeof timer.unref === 'function') {
      timer.unref();
    }
  }

  return {
    start,
    stop,
    poll,
    syncCurrentCursorOnce,
    isRunning: () => timer !== null,
  };
}

function applyStageFullscreen(win, active, state, opts = {}) {
  const defaultVibrancy = opts.defaultVibrancy !== undefined ? opts.defaultVibrancy : 'sidebar';
  const defaultBg = opts.defaultBg !== undefined ? opts.defaultBg : '#00000000';
  const focusDelayMs = opts.focusDelayMs !== undefined ? opts.focusDelayMs : 60;
  const screenApi = opts.screen || null;
  const cursorPollMs =
    opts.cursorPollMs !== undefined ? opts.cursorPollMs : DEFAULT_CURSOR_POLL_MS;

  if (!win || (typeof win.isDestroyed === 'function' && win.isDestroyed())) {
    if (state && state.cursorBridge) {
      state.cursorBridge.stop();
      state.cursorBridge = null;
    }
    return { ok: false, active: false, simple: false };
  }

  if (active) {
    const isNativeFs = typeof win.isFullScreen === 'function' && win.isFullScreen();
    if (isNativeFs) {
      if (state.cursorBridge) {
        state.cursorBridge.stop();
        state.cursorBridge = null;
      }
      state.enteredSimpleFullscreen = false;
      state.savedBounds = null;
      restoreWindowFocus(win);
      return { ok: true, active: true, simple: false };
    }
    const alreadySimpleFs = typeof win.isSimpleFullScreen === 'function' && win.isSimpleFullScreen();
    // 进入前显式快照当前窗口 bounds：Raycast Maximize 等通过 Accessibility API 改写的尺寸
    // 不会被 Electron setSimpleFullScreen(false) 的内部缓存正确还原。
    if (!state.enteredSimpleFullscreen && !alreadySimpleFs) {
      state.savedBounds = captureWindowBounds(win);
    }
    if (typeof win.setWindowButtonVisibility === 'function') {
      win.setWindowButtonVisibility(false);
    }
    if (typeof win.setVibrancy === 'function') {
      win.setVibrancy(null);
    }
    if (typeof win.setBackgroundColor === 'function') {
      win.setBackgroundColor('#000000');
    }
    if (typeof win.setSimpleFullScreen === 'function') {
      win.setSimpleFullScreen(true);
    }
    state.enteredSimpleFullscreen = true;
    // setSimpleFullScreen / setVibrancy 会切换 NSWindow styleMask 并重建 NSVisualEffectView，
    // AppKit 会将 firstResponder 从 RenderWidgetHostViewCocoa 弹回 NSWindow（按键报 NSBeep）。
    restoreWindowFocus(win);
    scheduleFocusRestore(win, focusDelayMs);

    if (screenApi && cursorPollMs > 0) {
      if (state.cursorBridge) {
        state.cursorBridge.stop();
      }
      state.cursorBridge = createFullscreenCursorBridge(win, screenApi, {
        intervalMs: cursorPollMs,
      });
      state.cursorBridge.start();
      if (state.closedBoundWin !== win && typeof win.once === 'function') {
        state.closedBoundWin = win;
        win.once('closed', () => {
          if (state.cursorBridge) {
            state.cursorBridge.stop();
            state.cursorBridge = null;
          }
          if (state.closedBoundWin === win) {
            state.closedBoundWin = null;
          }
        });
      }
    }

    return { ok: true, active: true, simple: true };
  }

  const activeBridge = state.cursorBridge || null;
  if (activeBridge) {
    activeBridge.stop();
  }

  const isSimpleFs = typeof win.isSimpleFullScreen === 'function' && win.isSimpleFullScreen();
  if (state.enteredSimpleFullscreen || isSimpleFs) {
    // 退出时由渲染层 .fs-exit-veil 纯黑溶解幕遮住整个缩窗、bounds 还原与 vibrancy 重建，
    // 主进程一次原子收口即可，无需两阶段 IPC。
    if (typeof win.setSimpleFullScreen === 'function') {
      win.setSimpleFullScreen(false);
    }
    restoreSavedBounds(win, state);
    if (typeof win.setBackgroundColor === 'function') {
      win.setBackgroundColor(defaultBg);
    }
    if (typeof win.setVibrancy === 'function') {
      win.setVibrancy(defaultVibrancy);
    }
    if (typeof win.setWindowButtonVisibility === 'function') {
      win.setWindowButtonVisibility(true);
    }
    state.enteredSimpleFullscreen = false;
    restoreWindowFocus(win);
    scheduleFocusRestore(win, focusDelayMs);
    if (activeBridge) {
      activeBridge.syncCurrentCursorOnce();
    } else if (screenApi) {
      createFullscreenCursorBridge(win, screenApi, { intervalMs: 0 }).syncCurrentCursorOnce();
    }
  }
  state.cursorBridge = null;

  return { ok: true, active: false, simple: false };
}

function registerStageFullscreenIpc({
  ipcMain,
  screen,
  getWindow,
  defaultVibrancy = 'sidebar',
  defaultBg = '#00000000',
}) {
  const state = {
    enteredSimpleFullscreen: false,
    savedBounds: null,
    cursorBridge: null,
    closedBoundWin: null,
  };
  ipcMain.handle('window:set-stage-fullscreen', (_e, active) => {
    const win = typeof getWindow === 'function' ? getWindow() : null;
    return applyStageFullscreen(win, Boolean(active), state, {
      screen,
      defaultVibrancy,
      defaultBg,
    });
  });
  if (typeof ipcMain.on === 'function') {
    ipcMain.on('stage-fullscreen:sync-cursor', () => {
      if (state.cursorBridge) {
        state.cursorBridge.syncCurrentCursorOnce();
      }
    });
  }
}

module.exports = {
  applyStageFullscreen,
  createFullscreenCursorBridge,
  registerStageFullscreenIpc,
  restoreWindowFocus,
};
