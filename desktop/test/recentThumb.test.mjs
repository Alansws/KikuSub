/**
 * 缩略图 URL 的版本号（2026-12-13 · D2 断点②）。
 *
 * 纯音频工程挂封面图时，媒体文件本身一个字节都没变，旧实现只把 `media.size`
 * 拼进缩略图 URL，于是换封面后 URL 一字不变，被 `Cache-Control: max-age=86400`
 * 锁在旧结果（首次是 404）上。这两个函数就是「URL 何时该变」的唯一判据。
 */

import assert from 'node:assert/strict';
import test from 'node:test';

import { activeThumbVersion, thumbVersion } from '../renderer/src/lib/recentProjects.ts';

test('thumbVersion: 没有封面时退回媒体大小', () => {
  assert.equal(thumbVersion(1024), '1024');
  assert.equal(thumbVersion(1024, undefined), '1024');
  assert.equal(thumbVersion(1024, null), '1024');
  assert.equal(
    thumbVersion(1024, { exists: true, draft_count: 0, draft_saved_at: 0, translation_langs: [], alt_exists: false, chapter_count: 0 }),
    '1024',
  );
});

test('thumbVersion: 有封面时拼上 cover_version', () => {
  const status = {
    exists: true,
    draft_count: 0,
    draft_saved_at: 0,
    translation_langs: [],
    alt_exists: false,
    chapter_count: 0,
    has_cover: true,
    cover_version: '204800-1734000000000000',
  };
  assert.equal(thumbVersion(1024, status), '1024-204800-1734000000000000');
});

test('thumbVersion: 换一张封面图 URL 必须变', () => {
  const base = {
    exists: true,
    draft_count: 0,
    draft_saved_at: 0,
    translation_langs: [],
    alt_exists: false,
    chapter_count: 0,
  };
  const first = thumbVersion(1024, { ...base, cover_version: '100-1' });
  const second = thumbVersion(1024, { ...base, cover_version: '200-2' });
  assert.notEqual(first, second);
});

test('thumbVersion: 空白 cover_version 视为没有封面', () => {
  const base = {
    exists: true,
    draft_count: 0,
    draft_saved_at: 0,
    translation_langs: [],
    alt_exists: false,
    chapter_count: 0,
  };
  assert.equal(thumbVersion(7, { ...base, cover_version: '   ' }), '7');
});

test('activeThumbVersion: 视频工程只看媒体大小', () => {
  assert.equal(activeThumbVersion(null), '');
  assert.equal(activeThumbVersion(undefined), '');
  assert.equal(activeThumbVersion({ size: 99 }), '99');
  assert.equal(activeThumbVersion({ size: 99, monitor_visual: 'video', proxy_version: '1-2' }), '99');
});

test('activeThumbVersion: 封面图工程拼上 proxy_version', () => {
  assert.equal(
    activeThumbVersion({ size: 99, monitor_visual: 'image', proxy_version: '512-42' }),
    '99-512-42',
  );
  // 挂的是封面图但版本号还没就绪：退回媒体大小，等下一次 describe 再来。
  assert.equal(
    activeThumbVersion({ size: 99, monitor_visual: 'image', proxy_version: '' }),
    '99',
  );
});
