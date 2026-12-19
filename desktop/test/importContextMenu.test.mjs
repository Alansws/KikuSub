/**
 * 导入页右键菜单的描述符表（2026-12-19：移除假删除，统一为重置进度 + 删除工程）。
 */

import assert from 'node:assert/strict';
import test from 'node:test';

import {
  buildImportContextMenu,
  importMenuHeight,
} from '../renderer/src/lib/recentProjects.ts';

const BASE = { isCurrent: false, missing: false, inRecents: true, isAudioOnly: false };

function actions(opts) {
  return buildImportContextMenu(opts).map((item) => item.action);
}

test('最近打开（文件在）：打开素材 / 访达 / 复制 / 重置进度 / 删除工程', () => {
  assert.deepEqual(actions(BASE), [
    'open-media',
    'reveal',
    'copy-path',
    'reset-project',
    'delete-project',
  ]);
});

test('最近打开（文件已移动）：重新关联 / 禁用访达 / 复制 / 删除工程（无重置）', () => {
  const items = buildImportContextMenu({ ...BASE, missing: true });
  assert.deepEqual(
    items.map((item) => item.action),
    ['relink', 'reveal', 'copy-path', 'delete-project'],
  );
  assert.equal(items[1].disabled, true);
  assert.equal(items[1].hint, '文件已移动');
  const del = items.find((i) => i.action === 'delete-project');
  assert.equal(del.sep, true);
});

test('当前工程：打开素材换成继续核对 + 前往转写', () => {
  assert.deepEqual(actions({ ...BASE, isCurrent: true }), [
    'resume-review',
    'goto-transcribe',
    'reveal',
    'copy-path',
    'reset-project',
    'delete-project',
  ]);
});

test('当前工程 + 纯音频：多出设置封面图与「应用到同目录」', () => {
  assert.deepEqual(actions({ ...BASE, isCurrent: true, isAudioOnly: true }), [
    'resume-review',
    'goto-transcribe',
    'reveal',
    'copy-path',
    'set-cover',
    'apply-cover-siblings',
    'reset-project',
    'delete-project',
  ]);
});

test('P7：最近打开的音频项也能设封面', () => {
  assert.deepEqual(actions({ ...BASE, isAudioOnly: true }), [
    'open-media',
    'reveal',
    'copy-path',
    'set-cover',
    'apply-cover-siblings',
    'reset-project',
    'delete-project',
  ]);
});

test('P7：视频项不给设封面', () => {
  const list = actions({ ...BASE, isAudioOnly: false });
  assert.equal(list.includes('set-cover'), false);
  assert.equal(list.includes('apply-cover-siblings'), false);
});

test('P7：同目录已知兄弟音频数写进文案', () => {
  const items = buildImportContextMenu({ ...BASE, isAudioOnly: true, siblingCount: 3 });
  const item = items.find((i) => i.action === 'apply-cover-siblings');
  assert.ok(item.label.includes('3'), item.label);
  const unknown = buildImportContextMenu({ ...BASE, isAudioOnly: true });
  assert.ok(unknown.some((i) => i.action === 'apply-cover-siblings'));
});

test('P7：文件已移动时不给设封面', () => {
  const list = actions({ ...BASE, isAudioOnly: true, missing: true });
  assert.equal(list.includes('set-cover'), false);
});

test('当前工程文件已移动：不给继续核对，只给重新关联与删除工程', () => {
  const items = buildImportContextMenu({ ...BASE, isCurrent: true, missing: true });
  assert.deepEqual(
    items.map((item) => item.action),
    ['relink', 'reveal', 'copy-path', 'delete-project'],
  );
  assert.equal(items.some((item) => item.action === 'resume-review'), false);
});

test('当前工程即使不在最近打开列表，仍允许重置进度和删除工程', () => {
  assert.deepEqual(actions({ ...BASE, isCurrent: true, inRecents: false }), [
    'resume-review',
    'goto-transcribe',
    'reveal',
    'copy-path',
    'reset-project',
    'delete-project',
  ]);
});

test('重置工程进度与删除工程的视觉语义：前置分隔线 + 删除为危险项', () => {
  const items = buildImportContextMenu(BASE);
  const reset = items.find((item) => item.action === 'reset-project');
  const del = items.find((item) => item.action === 'delete-project');
  assert.equal(reset.sep, true);
  assert.equal(del.danger, true);
  assert.equal(del.hint, '不删原媒体');
});

test('菜单高度按条目数估算，不再硬编码 184', () => {
  const compact = buildImportContextMenu({ ...BASE, isCurrent: false, inRecents: false });
  const rich = buildImportContextMenu({ ...BASE, isCurrent: true, isAudioOnly: true });
  assert.ok(importMenuHeight(rich) > importMenuHeight(compact));
  assert.ok(importMenuHeight(rich) > 200, `7-8 项菜单应高于 200px，实测 ${importMenuHeight(rich)}`);
});
