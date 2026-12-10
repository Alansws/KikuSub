import assert from 'node:assert/strict';
import test from 'node:test';

import {
  doneHeadline,
  donePrimaryLabel,
  doneRows,
  doneSheetSubtitle,
  doneVideoRows,
} from '../renderer/src/lib/exportDone.ts';

/**
 * 导出完成态的三条读数（2026-12-10）。
 *
 * 旧实现读 `result.name` / `result.size`，按章拆分时只显示**第一个**文件
 * （result 本身是首段的副本），于是「说 2 个给 1 个」在完成卡里又犯了一次。
 * 这里把「产物是列表不是一行字符串」钉死。
 */

const single = {
  path: '/out/章节一.1080p.1.4M.hevc.mp4',
  name: '章节一.1080p.1.4M.hevc.mp4',
  size: 1409.8 * 1024 * 1024,
  elapsed: 805.8,
  duration: 2221.6,
  container: 'mp4',
  srt_path: '/out/章节一.srt',
};

const batch = {
  ...single,
  path: '/out/01-章节一.mp4',
  name: '01-章节一.mp4',
  size: 1409.8 * 1024 * 1024,
  duration: 2221.6,
  outputs: [
    {
      path: '/out/01-章节一.mp4',
      name: '01-章节一.mp4',
      size: 1409.8 * 1024 * 1024,
      duration: 2221.6,
      container: 'mp4',
      srt_path: '/out/01-章节一.srt',
    },
    {
      path: '/out/02-章节二.mp4',
      name: '02-章节二.mp4',
      size: 1512.2 * 1024 * 1024,
      duration: 2031.4,
      container: 'mp4',
      srt_path: '/out/02-章节二.srt',
    },
  ],
};

test('单文件：一行成片 + 一行字幕', () => {
  const rows = doneRows(single);
  assert.equal(rows.length, 2);
  assert.deepEqual(
    rows.map((r) => r.kind),
    ['MP4', 'SRT'],
  );
  assert.equal(rows[0].name, '章节一.1080p.1.4M.hevc.mp4');
  assert.equal(rows[0].path, '/out/章节一.1080p.1.4M.hevc.mp4');
  assert.equal(rows[1].name, '章节一.srt', '字幕行只显示文件名，不带目录');
  assert.equal(rows[1].sizeText, '');
});

test('多文件：每章一行，字幕各占一行（不是只显示第一个）', () => {
  const rows = doneRows(batch);
  assert.equal(doneVideoRows(batch).length, 2);
  assert.deepEqual(
    rows.map((r) => r.kind),
    ['MP4', 'MP4', 'SRT', 'SRT'],
  );
  assert.deepEqual(
    rows.filter((r) => r.kind === 'SRT').map((r) => r.name),
    ['01-章节一.srt', '02-章节二.srt'],
  );
  // 每一行读自己的体积 / 时长，不是把首段的值复制三遍
  assert.equal(rows[1].sizeText, '1.5 GB');
  assert.equal(rows[0].durationText, '37:02');
});

test('mkv 容器的类型徽标是 MKV', () => {
  const rows = doneRows({ ...single, container: 'mkv', srt_path: undefined });
  assert.equal(rows.length, 1);
  assert.equal(rows[0].kind, 'MKV');
});

test('标题只数成片：多文件报「N 个文件 · 共 X · Ys」', () => {
  const text = doneHeadline(batch);
  assert.match(text, /^2 个文件 · 共 2\.9 GB · 805\.8s$/);
});

test('标题单文件时省掉「1 个文件」', () => {
  const text = doneHeadline(single);
  assert.match(text, /^1\.4 GB · 805\.8s$/);
});

test('定位按钮：单文件「在访达中显示」，多文件「打开输出文件夹」', () => {
  assert.equal(donePrimaryLabel(single), '在访达中显示');
  assert.equal(donePrimaryLabel(batch), '打开输出文件夹');
});

test('弹层副标题把成片与文件分开数（字幕不算片子）', () => {
  assert.equal(doneSheetSubtitle(batch), '2 个成片 · 4 个文件');
  assert.equal(doneSheetSubtitle(single), '1 个成片 · 2 个文件');
});

test('0 输出兜底：不抛错、给可读文案', () => {
  assert.deepEqual(doneRows(null), []);
  assert.equal(doneHeadline(null), '没有产物');
  assert.equal(doneHeadline({ ...single, path: '', name: '' }), '没有产物');
  assert.equal(donePrimaryLabel(null), '在访达中显示');
});

test('缺少 outputs 的旧内核：退回 result 本身', () => {
  const rows = doneRows({ ...single, outputs: undefined });
  assert.equal(rows.length, 2);
  assert.equal(donePrimaryLabel({ ...single, outputs: undefined }), '在访达中显示');
});
