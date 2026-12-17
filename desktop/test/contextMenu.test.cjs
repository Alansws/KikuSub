'use strict';

const assert = require('node:assert/strict');
const test = require('node:test');

const { registerContextMenuIpc, sanitizeMenuTemplate } = require('../main/contextMenu.cjs');

test('sanitizeMenuTemplate 清洗菜单项并绑定 actionId 回调', () => {
  let clicked = null;
  const tpl = sanitizeMenuTemplate(
    [
      { id: 'split', label: '切割字幕', accelerator: 'CmdOrCtrl+B' },
      { type: 'separator' },
      { id: 'disabled-item', label: '不可用', enabled: false },
      { label: '' },
      {
        label: '更多',
        submenu: [{ id: 'sub-1', label: '子项' }],
      },
    ],
    (id) => {
      clicked = id;
    },
  );

  assert.equal(tpl.length, 4);
  assert.equal(tpl[0].label, '切割字幕');
  assert.equal(tpl[0].enabled, true);
  assert.equal(tpl[0].accelerator, 'CmdOrCtrl+B');
  tpl[0].click();
  assert.equal(clicked, 'split');

  assert.equal(tpl[1].type, 'separator');
  assert.equal(tpl[2].enabled, false);
  assert.equal(tpl[3].submenu.length, 1);
  tpl[3].submenu[0].click();
  assert.equal(clicked, 'sub-1');
});

test('registerContextMenuIpc 在无窗口模式下直接返回 null 不弹窗', async () => {
  let handler = null;
  let popupCalled = false;
  registerContextMenuIpc({
    ipcMain: {
      handle(ch, fn) {
        if (ch === 'context-menu:popup') handler = fn;
      },
    },
    Menu: {
      buildFromTemplate() {
        popupCalled = true;
        return { popup() {} };
      },
    },
    BrowserWindow: { fromWebContents: () => ({ isDestroyed: () => false }) },
    isHeadless: () => true,
  });

  const res = await handler({ sender: {} }, [{ id: 'a', label: 'A' }]);
  assert.equal(res, null);
  assert.equal(popupCalled, false);
});
