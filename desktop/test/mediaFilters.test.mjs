/**
 * 导入页 / ⌘O 的扩展名清单（问题三 A 回归，2026-12-12）。
 *
 * 用户报「导入页选不了 MP3 / WAV」：macOS 原生框**默认选中第一组过滤器**，不在里面的
 * 扩展名是灰的。后端 `server/media.py::MEDIA_SUFFIXES` 早就支持纯音频，是入口把人挡在门外。
 *
 * 清单现在在 `desktop/main/mediaFilters.cjs`（纯数据 + 一个函数），所以能被单测直接锁住——
 * 以前它内联在 `main.cjs` 的 `dialog.showOpenDialog` 里，只能靠截图人工确认。
 */

import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

import {
  AUDIO_EXTENSIONS,
  IMAGE_EXTENSIONS,
  SUBTITLE_EXTENSIONS,
  VIDEO_EXTENSIONS,
  filtersForPurpose,
  importFilters,
} from '../main/mediaFilters.cjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const MAIN_CJS = path.join(HERE, '..', 'main', 'main.cjs');

const AUDIO_EXPECTED = [
  'wav', 'mp3', 'flac', 'm4a', 'aac', 'ogg', 'opus', 'wma', 'aiff', 'aif',
];

test('音频扩展名齐全（含 aif / aiff 两种写法）', () => {
  for (const ext of AUDIO_EXPECTED) {
    assert.ok(AUDIO_EXTENSIONS.includes(ext), `音频清单缺 ${ext}`);
  }
});

test('第一组过滤器「音视频」同时含视频与音频', () => {
  const [first] = importFilters();
  assert.equal(first.name, '音视频');
  for (const ext of [...VIDEO_EXTENSIONS, ...AUDIO_EXTENSIONS]) {
    assert.ok(first.extensions.includes(ext), `「音视频」缺 ${ext}`);
  }
  // 音频必须落在第一组：用户按默认选中项找文件，单独分一组等于看不见
  assert.ok(first.extensions.includes('mp3'));
  assert.ok(first.extensions.includes('wav'));
});

test('字幕与「全部文件」仍在，且全部文件是最后一组兜底', () => {
  const filters = importFilters();
  const names = filters.map((item) => item.name);
  assert.deepEqual(names, ['音视频', '视频', '音频', '字幕', '全部文件']);
  assert.deepEqual(filters[3].extensions, SUBTITLE_EXTENSIONS);
  assert.deepEqual(filters.at(-1), { name: '全部文件', extensions: ['*'] });
});

test('每组内部不重复（重复只会让原生框列表变长）', () => {
  for (const filter of importFilters()) {
    assert.equal(
      new Set(filter.extensions).size,
      filter.extensions.length,
      `${filter.name} 里有重复扩展名`,
    );
  }
});

test('扩展名都是不带点的小写（Electron 的口径）', () => {
  for (const filter of importFilters()) {
    for (const ext of filter.extensions) {
      if (ext === '*') continue;
      assert.equal(ext, ext.toLowerCase(), `${ext} 必须小写`);
      assert.ok(!ext.startsWith('.'), `${ext} 不要带前导点`);
    }
  }
});

test('main.cjs 仍然接线到清单真源（防止接线被回退）', () => {
  const source = fs.readFileSync(MAIN_CJS, 'utf-8');
  assert.match(source, /require\('\.\/mediaFilters\.cjs'\)/);
  // 2026-12-12（问题三 B）：`pickMedia({ purpose })` 按用途挑过滤器，
  // 导入页仍走 `importFilters()`，监看画面走 `filtersForPurpose(purpose)`。
  assert.match(source, /filters:\s*filtersForPurpose\(purpose\)/);
  // 缺省分支仍回导入口径（`filtersForPurpose` 自己保证，见下面的用例）
  assert.match(source, /ipcMain\.handle\('dialog:pick-media', \(_e, opts\) => pickMedia\(false, opts\)\)/);
});

// ---------------------------------------------------------------- 监看画面的三种用途
// 2026-12-12（问题三 B）：「封面图」必须能选图片，「自选视频」必须选不到图片。

test('purpose=image 只列图片扩展名', () => {
  const [first, ...rest] = filtersForPurpose('image');
  assert.equal(first.name, '图片');
  for (const ext of IMAGE_EXTENSIONS) assert.ok(first.extensions.includes(ext), `缺 ${ext}`);
  for (const ext of VIDEO_EXTENSIONS) {
    assert.ok(!first.extensions.includes(ext), `图片组不该有 ${ext}`);
  }
  assert.deepEqual(rest.at(-1), { name: '全部文件', extensions: ['*'] });
});

test('purpose=visual-video 只列视频扩展名', () => {
  const [first] = filtersForPurpose('visual-video');
  assert.equal(first.name, '视频');
  assert.deepEqual(first.extensions, VIDEO_EXTENSIONS);
});

test('purpose=visual 第一组同时含视频与图片', () => {
  const [first] = filtersForPurpose('visual');
  assert.equal(first.name, '视频或图片');
  for (const ext of [...VIDEO_EXTENSIONS, ...IMAGE_EXTENSIONS]) {
    assert.ok(first.extensions.includes(ext), `缺 ${ext}`);
  }
});

test('未知 purpose / 缺省一律退回导入口径（不会给一个空过滤器）', () => {
  assert.deepEqual(filtersForPurpose(undefined), importFilters());
  assert.deepEqual(filtersForPurpose('nope'), importFilters());
});

test('图片扩展名与后端 IMAGE_SUFFIXES 同口径', () => {
  // core/proxy.py::IMAGE_SUFFIXES（服务端只校验存在与可读，不解码）
  const expected = ['jpg', 'jpeg', 'png', 'webp', 'bmp', 'avif', 'gif'];
  assert.deepEqual([...IMAGE_EXTENSIONS].sort(), [...expected].sort());
});
