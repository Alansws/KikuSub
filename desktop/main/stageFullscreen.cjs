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

function applyStageFullscreen(win, active, state, opts = {}) {
  const defaultVibrancy = opts.defaultVibrancy !== undefined ? opts.defaultVibrancy : 'sidebar';
  const defaultBg = opts.defaultBg !== undefined ? opts.defaultBg : '#00000000';
  const focusDelayMs = opts.focusDelayMs !== undefined ? opts.focusDelayMs : 60;

  if (!win || (typeof win.isDestroyed === 'function' && win.isDestroyed())) {
    return { ok: false, active: false, simple: false };
  }

  if (active) {
    const isNativeFs = typeof win.isFullScreen === 'function' && win.isFullScreen();
    if (isNativeFs) {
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
    return { ok: true, active: true, simple: true };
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
  }

  return { ok: true, active: false, simple: false };
}

function registerStageFullscreenIpc({
  ipcMain,
  getWindow,
  defaultVibrancy = 'sidebar',
  defaultBg = '#00000000',
}) {
  const state = {
    enteredSimpleFullscreen: false,
    savedBounds: null,
  };
  ipcMain.handle('window:set-stage-fullscreen', (_e, active) => {
    const win = typeof getWindow === 'function' ? getWindow() : null;
    return applyStageFullscreen(win, Boolean(active), state, {
      defaultVibrancy,
      defaultBg,
    });
  });
}

module.exports = {
  applyStageFullscreen,
  registerStageFullscreenIpc,
  restoreWindowFocus,
};
