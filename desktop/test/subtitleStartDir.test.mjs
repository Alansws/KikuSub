/**
 * 「导入字幕」文件对话框的起始目录（2026-12-13 · D5）。
 *
 * 旧实现：`export_dir || output_dir`，两者都为空就 toast 拦截、不弹对话框。
 * 但主进程 `pickSubtitle()` 自带 `baseDir()` 兜底，于是用户「明明能选文件」
 * 却被挡住——这层拦截是纯粹的动线断裂。
 */

import assert from 'node:assert/strict';
import test from 'node:test';

import { mediaParentDir, pickSubtitleStartDir } from '../renderer/src/lib/mediaPath.ts';

test('mediaParentDir: macOS 路径', () => {
  assert.equal(mediaParentDir('/Users/me/Movies/ep01.mkv'), '/Users/me/Movies');
});

test('mediaParentDir: Windows 路径', () => {
  assert.equal(mediaParentDir('D:\\片源\\ep01.mkv'), 'D:\\片源');
});

test('mediaParentDir: 没有分隔符 / 空值返回空串', () => {
  assert.equal(mediaParentDir('ep01.mkv'), '');
  assert.equal(mediaParentDir(''), '');
  assert.equal(mediaParentDir(null), '');
  assert.equal(mediaParentDir(undefined), '');
});

test('pickSubtitleStartDir: 导出目录优先', () => {
  assert.equal(
    pickSubtitleStartDir({ export_dir: '/out', output_dir: '/data' }, '/media/ep01.mkv'),
    '/out',
  );
});

test('pickSubtitleStartDir: 没有导出目录时用当前媒体所在目录', () => {
  assert.equal(
    pickSubtitleStartDir({ output_dir: '/data' }, '/media/sub/ep01.mkv'),
    '/media/sub',
  );
});

test('pickSubtitleStartDir: 都没有才退回运行数据目录', () => {
  assert.equal(pickSubtitleStartDir({ output_dir: '/data' }, ''), '/data');
});

test('pickSubtitleStartDir: 全空也给空串（交给主进程 baseDir 兜底，不再拦截）', () => {
  assert.equal(pickSubtitleStartDir(null, ''), '');
  assert.equal(pickSubtitleStartDir({}, undefined), '');
});
