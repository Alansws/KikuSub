'use strict';

/**
 * macOS 原生上下文菜单（`Menu.popup()`）。
 *
 * - 仅接受经过白名单清洗的可序列化菜单项数组（`label`、`enabled`、`type`、
 *   `accelerator`、`submenu`、`id`），点击后通过 `actionId` 回传渲染进程执行；
 * - 无窗口取证模式（`isHeadless() === true`）下直接返回 `null` 拒绝弹窗，
 *   由渲染进程自动降级为原 DOM `.ctx-menu`。
 */

const MAX_ITEMS = 100;
const MAX_DEPTH = 3;

function sanitizeMenuTemplate(items, onSelect, depth = 0) {
  if (!Array.isArray(items) || depth > MAX_DEPTH) return [];
  const out = [];
  for (const raw of items.slice(0, MAX_ITEMS)) {
    if (!raw || typeof raw !== 'object') continue;
    if (raw.type === 'separator') {
      out.push({ type: 'separator' });
      continue;
    }
    const label = typeof raw.label === 'string' ? raw.label : '';
    if (!label) continue;
    const entry = {
      label,
      enabled: raw.enabled !== false,
    };
    if (typeof raw.accelerator === 'string' && raw.accelerator) {
      entry.accelerator = raw.accelerator;
    }
    if (Array.isArray(raw.submenu) && raw.submenu.length > 0 && depth < MAX_DEPTH) {
      entry.submenu = sanitizeMenuTemplate(raw.submenu, onSelect, depth + 1);
    } else if (typeof raw.id === 'string' && raw.id) {
      const actionId = raw.id;
      entry.click = () => onSelect(actionId);
    }
    out.push(entry);
  }
  return out;
}

function registerContextMenuIpc({ ipcMain, Menu, BrowserWindow, isHeadless }) {
  ipcMain.handle('context-menu:popup', async (event, items) => {
    if (typeof isHeadless === 'function' && isHeadless()) return null;
    if (!Array.isArray(items) || items.length === 0) return null;
    const win = BrowserWindow.fromWebContents(event.sender);
    if (!win || win.isDestroyed()) return null;

    let selectedId = null;
    const template = sanitizeMenuTemplate(items, (id) => {
      selectedId = id;
    });
    if (template.length === 0) return null;

    const menu = Menu.buildFromTemplate(template);
    await new Promise((resolve) => {
      menu.popup({
        window: win,
        callback: () => setImmediate(() => resolve()),
      });
    });
    return { actionId: selectedId };
  });
}

module.exports = {
  registerContextMenuIpc,
  sanitizeMenuTemplate,
};
