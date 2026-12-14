/**
 * 导入页右键菜单的描述符表（2026-12-13 · D1）。
 *
 * 「当前工程」与「最近打开」共用一份菜单，但「打开素材」的语义不同：前者已经在
 * 打开着，只能是「继续核对 / 前往转写」。四种状态（当前/最近 × 在/已移动）
 * 加「纯音频才有设置封面」，组合比模板里的 `{#if}` 好读得多。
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

test('最近打开（文件在）：打开素材 / 访达 / 复制 / 移除', () => {
  assert.deepEqual(actions(BASE), ['open-media', 'reveal', 'copy-path', 'remove-recent']);
});

test('最近打开（文件已移动）：只给重新关联 + 禁用的访达定位', () => {
  const items = buildImportContextMenu({ ...BASE, missing: true });
  assert.deepEqual(
    items.map((item) => item.action),
    ['relink', 'reveal', 'copy-path', 'remove-recent'],
  );
  assert.equal(items[1].disabled, true);
  assert.equal(items[1].hint, '文件已移动');
});

test('当前工程：打开素材换成继续核对 + 前往转写', () => {
  assert.deepEqual(actions({ ...BASE, isCurrent: true }), [
    'resume-review',
    'goto-transcribe',
    'reveal',
    'copy-path',
    'remove-recent',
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
    'remove-recent',
  ]);
});

test('P7：最近打开的音频项也能设封面（旧实现硬编码 isAudioOnly=false）', () => {
  assert.deepEqual(actions({ ...BASE, isAudioOnly: true }), [
    'open-media',
    'reveal',
    'copy-path',
    'set-cover',
    'apply-cover-siblings',
    'remove-recent',
  ]);
});

test('P7：视频项不给设封面（避免把视频工程画面换成一张图）', () => {
  const list = actions({ ...BASE, isAudioOnly: false });
  assert.equal(list.includes('set-cover'), false);
  assert.equal(list.includes('apply-cover-siblings'), false);
});

test('P7：同目录已知兄弟音频数写进文案', () => {
  const items = buildImportContextMenu({ ...BASE, isAudioOnly: true, siblingCount: 3 });
  const item = items.find((i) => i.action === 'apply-cover-siblings');
  assert.ok(item.label.includes('3'), item.label);
  // 数量未知时也给入口（真实兄弟集合由后端 include_siblings 扫描目录）
  const unknown = buildImportContextMenu({ ...BASE, isAudioOnly: true });
  assert.ok(unknown.some((i) => i.action === 'apply-cover-siblings'));
});

test('P7：文件已移动时不给设封面（指针指向不存在的文件没意义）', () => {
  const list = actions({ ...BASE, isAudioOnly: true, missing: true });
  assert.equal(list.includes('set-cover'), false);
});

test('当前工程文件已移动：不给继续核对，只给重新关联', () => {
  const items = buildImportContextMenu({ ...BASE, isCurrent: true, missing: true });
  assert.deepEqual(
    items.map((item) => item.action),
    ['relink', 'reveal', 'copy-path', 'remove-recent'],
  );
  assert.equal(items.some((item) => item.action === 'resume-review'), false);
});

test('当前工程被移出最近打开后不再显示「移除记录」', () => {
  assert.deepEqual(actions({ ...BASE, isCurrent: true, inRecents: false }), [
    'resume-review',
    'goto-transcribe',
    'reveal',
    'copy-path',
  ]);
});

test('移除记录是危险项，且带一条前置分隔线', () => {
  const items = buildImportContextMenu(BASE);
  const remove = items.find((item) => item.action === 'remove-recent');
  assert.equal(remove.danger, true);
  assert.equal(remove.sep, true);
  // 当前工程移除记录只是「不显示在历史里」，文案必须说清不关工程。
  const current = buildImportContextMenu({ ...BASE, isCurrent: true }).find(
    (item) => item.action === 'remove-recent',
  );
  assert.equal(current.hint, '保留当前打开');
});

test('菜单高度按条目数估算，不再硬编码 184', () => {
  const short = importMenuHeight(buildImportContextMenu(BASE));
  const long = importMenuHeight(
    buildImportContextMenu({ ...BASE, isCurrent: true, isAudioOnly: true }),
  );
  assert.ok(long > short, `${long} 应大于 ${short}`);
  // 7 项（含设置封面 + 应用到同目录）+ 1 分隔线的实际高度
  // （旧硬编码 184 会把最后一项顶出窗口）
  assert.equal(long, 8 + 30 + 7 * 28 + 9);
});
