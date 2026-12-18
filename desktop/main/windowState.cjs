/**
 * 窗口位置与尺寸持久化（2026-12-17）。
 *
 * 读写 `<userData>/window-state.json`，并在恢复前校验窗口至少部分落在
 * 当前连接的显示器可见区域内；多屏拔掉外接屏后自动回退默认居中尺寸。
 */

const fs = require('node:fs');
const path = require('node:path');

const STATE_FILE = 'window-state.json';
const DEFAULT_BOUNDS = { width: 1360, height: 838 };
const MIN_VISIBLE_PX = 80;

function statePath(userDataDir) {
  return path.join(userDataDir, STATE_FILE);
}

function isBoundsVisible(bounds, displays) {
  if (!bounds || !Number.isFinite(bounds.x) || !Number.isFinite(bounds.y)) return false;
  if (!Number.isFinite(bounds.width) || !Number.isFinite(bounds.height)) return false;
  if (bounds.width < 600 || bounds.height < 400) return false;
  if (!Array.isArray(displays) || displays.length === 0) return true;

  const bx1 = bounds.x;
  const by1 = bounds.y;
  const bx2 = bx1 + bounds.width;
  const by2 = by1 + bounds.height;

  return displays.some((d) => {
    const area = d && (d.workArea || d.bounds);
    if (!area) return false;
    const ox = Math.min(bx2, area.x + area.width) - Math.max(bx1, area.x);
    const oy = Math.min(by2, area.y + area.height) - Math.max(by1, area.y);
    return ox >= MIN_VISIBLE_PX && oy >= MIN_VISIBLE_PX;
  });
}

function loadWindowBounds(userDataDir, displays, defaults = DEFAULT_BOUNDS) {
  try {
    const raw = fs.readFileSync(statePath(userDataDir), 'utf8');
    const parsed = JSON.parse(raw);
    const width = Math.max(600, Number(parsed?.width) || defaults.width);
    const height = Math.max(400, Number(parsed?.height) || defaults.height);
    const x = Number(parsed?.x);
    const y = Number(parsed?.y);
    const candidate = { x, y, width, height };
    if (isBoundsVisible(candidate, displays)) return candidate;
    return null;
  } catch {
    return null;
  }
}

function saveWindowBounds(userDataDir, bounds) {
  if (!userDataDir || !bounds) return false;
  const { x, y, width, height } = bounds;
  if (![x, y, width, height].every(Number.isFinite)) return false;
  if (width < 600 || height < 400) return false;
  try {
    fs.mkdirSync(userDataDir, { recursive: true });
    fs.writeFileSync(statePath(userDataDir), JSON.stringify({ x, y, width, height }), 'utf8');
    return true;
  } catch {
    return false;
  }
}

function attachWindowState(win, userDataDir) {
  let timer = null;
  const persist = () => {
    if (!win || win.isDestroyed()) return;
    if (win.isMinimized() || win.isFullScreen() || (typeof win.isSimpleFullScreen === 'function' && win.isSimpleFullScreen())) return;
    const bounds = typeof win.getNormalBounds === 'function' ? win.getNormalBounds() : win.getBounds();
    saveWindowBounds(userDataDir, bounds);
  };
  const schedule = () => {
    if (timer) clearTimeout(timer);
    timer = setTimeout(persist, 250);
    if (typeof timer.unref === 'function') timer.unref();
  };
  win.on('resize', schedule);
  win.on('move', schedule);
  win.on('close', () => {
    if (timer) clearTimeout(timer);
    persist();
  });
}

module.exports = {
  DEFAULT_BOUNDS,
  attachWindowState,
  isBoundsVisible,
  loadWindowBounds,
  saveWindowBounds,
};
