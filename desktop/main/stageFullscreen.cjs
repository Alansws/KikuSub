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

function applyStageFullscreen(win, active, state, opts = {}) {
  const defaultVibrancy = opts.defaultVibrancy !== undefined ? opts.defaultVibrancy : 'sidebar';
  const defaultBg = opts.defaultBg !== undefined ? opts.defaultBg : '#00000000';
  const focusDelayMs = opts.focusDelayMs !== undefined ? opts.focusDelayMs : 60;

  if (!win || (typeof win.isDestroyed === 'function' && win.isDestroyed())) {
    return { ok: false, active: false, simple: false };
  }

  if (active) {
    state.pendingVibrancyRestore = false;
    const isNativeFs = typeof win.isFullScreen === 'function' && win.isFullScreen();
    if (isNativeFs) {
      state.enteredSimpleFullscreen = false;
      restoreWindowFocus(win);
      return { ok: true, active: true, simple: false };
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

  if (opts.finalizeVibrancy) {
    if (state.pendingVibrancyRestore) {
      if (typeof win.setBackgroundColor === 'function') {
        win.setBackgroundColor(defaultBg);
      }
      if (typeof win.setVibrancy === 'function') {
        win.setVibrancy(defaultVibrancy);
      }
      state.pendingVibrancyRestore = false;
      restoreWindowFocus(win);
      scheduleFocusRestore(win, focusDelayMs);
    }
    return { ok: true, active: false, simple: false };
  }

  const isSimpleFs = typeof win.isSimpleFullScreen === 'function' && win.isSimpleFullScreen();
  if (state.enteredSimpleFullscreen || isSimpleFs) {
    if (opts.deferVibrancy) {
      // 退出第一阶段：先保持不透明表面底色再缩窗，避免在渲染层首帧未落盘前透出 vibrancy / 桌面造成闪屏。
      const surfaceBg =
        typeof opts.surfaceBg === 'string' && /^#[0-9a-fA-F]{6,8}$/.test(opts.surfaceBg)
          ? opts.surfaceBg
          : '#f5f5f7';
      if (typeof win.setBackgroundColor === 'function') {
        win.setBackgroundColor(surfaceBg);
      }
      if (typeof win.setSimpleFullScreen === 'function') {
        win.setSimpleFullScreen(false);
      }
      if (typeof win.setWindowButtonVisibility === 'function') {
        win.setWindowButtonVisibility(true);
      }
      state.enteredSimpleFullscreen = false;
      state.pendingVibrancyRestore = true;
      restoreWindowFocus(win);
    } else {
      if (typeof win.setSimpleFullScreen === 'function') {
        win.setSimpleFullScreen(false);
      }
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
      state.pendingVibrancyRestore = false;
      restoreWindowFocus(win);
      scheduleFocusRestore(win, focusDelayMs);
    }
  }

  return { ok: true, active: false, simple: false };
}

function registerStageFullscreenIpc({
  ipcMain,
  getWindow,
  defaultVibrancy = 'sidebar',
  defaultBg = '#00000000',
}) {
  const state = { enteredSimpleFullscreen: false, pendingVibrancyRestore: false };
  ipcMain.handle('window:set-stage-fullscreen', (_e, active, reqOpts) => {
    const win = typeof getWindow === 'function' ? getWindow() : null;
    const extra = reqOpts && typeof reqOpts === 'object' ? reqOpts : {};
    return applyStageFullscreen(win, Boolean(active), state, {
      defaultVibrancy,
      defaultBg,
      deferVibrancy: Boolean(extra.deferVibrancy),
      finalizeVibrancy: Boolean(extra.finalizeVibrancy),
      surfaceBg: typeof extra.surfaceBg === 'string' ? extra.surfaceBg : undefined,
    });
  });
}

module.exports = {
  applyStageFullscreen,
  registerStageFullscreenIpc,
  restoreWindowFocus,
};
