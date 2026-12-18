/**
 * 核对台全屏控制器（2026-12-18）。
 *
 * 使用 Electron Simple Fullscreen 替代触发 macOS Space 切换动画的 HTML5 Fullscreen，
 * 并在进入前隐藏红绿灯、移除 vibrancy、设置纯黑背景，彻底消除进入/退出全屏的白色闪屏。
 */

function applyStageFullscreen(win, active, state, opts = {}) {
  const defaultVibrancy = opts.defaultVibrancy !== undefined ? opts.defaultVibrancy : 'sidebar';
  const defaultBg = opts.defaultBg !== undefined ? opts.defaultBg : '#00000000';

  if (!win || (typeof win.isDestroyed === 'function' && win.isDestroyed())) {
    return { ok: false, active: false, simple: false };
  }

  if (active) {
    const isNativeFs = typeof win.isFullScreen === 'function' && win.isFullScreen();
    if (isNativeFs) {
      state.enteredSimpleFullscreen = false;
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
    return { ok: true, active: true, simple: true };
  }

  const isSimpleFs = typeof win.isSimpleFullScreen === 'function' && win.isSimpleFullScreen();
  if (state.enteredSimpleFullscreen || isSimpleFs) {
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
  }

  return { ok: true, active: false, simple: false };
}

function registerStageFullscreenIpc({
  ipcMain,
  getWindow,
  defaultVibrancy = 'sidebar',
  defaultBg = '#00000000',
}) {
  const state = { enteredSimpleFullscreen: false };
  ipcMain.handle('window:set-stage-fullscreen', (_e, active) => {
    const win = typeof getWindow === 'function' ? getWindow() : null;
    return applyStageFullscreen(win, Boolean(active), state, { defaultVibrancy, defaultBg });
  });
}

module.exports = {
  applyStageFullscreen,
  registerStageFullscreenIpc,
};
