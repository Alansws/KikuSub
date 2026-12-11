/**
 * S4 行为锁定：进导出页时的默认值回填，结果不变、且**绝不进历史**。
 *
 * 两个部分：
 * 1. `exportDefaults.ts` 的纯函数——锁定「进页时该填什么」（4 组场景）；
 * 2. 结构断言——`exportDefaults.svelte.ts` 里不许出现 `editExportUi` / `checkpoint`，
 *    这是「不污染撤销栈」唯一能自动化的证据（跑真机要看 50 步栈，代价太高）。
 */

import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

import {
  reconcileExportLang,
  resolveExportDefaults,
  translatedLangs,
} from '../renderer/src/lib/exportDefaults.ts';

const HERE = path.dirname(fileURLToPath(import.meta.url));

const pickOutDir = (config) => config.outputDir ?? '/default/out';

const base = {
  outDir: '',
  exportTrack: 'source',
  appTrack: 'source',
  lang: 'zh-Hans',
  trackLang: 'ja',
  translationCounts: {},
  config: { outputDir: '/default/out' },
  pickOutDir,
};

test('空导出目录 → 用配置推导的默认目录', () => {
  const r = resolveExportDefaults(base);
  assert.equal(r.outDir, '/default/out');
});

test('已有导出目录 → 一律不动（用户上次选的位置要留着）', () => {
  const r = resolveExportDefaults({ ...base, outDir: '/Volumes/片库/导出' });
  assert.equal(r.outDir, '/Volumes/片库/导出');
});

test('核对台语种没有译文 → 退到译文列表里的第一个语种', () => {
  // 注意：列表是「所有存在的译文轨」，按字母序，不看条数——这是重构前的口径，
  // 这里只锁定它，不在等价重构里顺手改产品行为。
  const r = resolveExportDefaults({
    ...base,
    translationCounts: { 'zh-Hant': 120, 'zh-Hans': 0 },
  });
  assert.equal(r.lang, 'zh-Hans');
});

test('核对台语种有译文 → 就用它', () => {
  const r = resolveExportDefaults({
    ...base,
    translationCounts: { 'zh-Hant': 120, 'zh-Hans': 300 },
  });
  assert.equal(r.lang, 'zh-Hans');
});

test('一个译文都没有 → 仍是核对台语种（不是空串）', () => {
  const r = resolveExportDefaults({ ...base, translationCounts: {} });
  assert.equal(r.lang, 'ja');
});

test('核对台看译文轨且有译文 → 导出字幕轨跟着走', () => {
  const r = resolveExportDefaults({
    ...base,
    appTrack: 'target',
    trackLang: 'zh-Hans',
    translationCounts: { 'zh-Hans': 300 },
  });
  assert.equal(r.track, 'target');
  assert.equal(r.trackSynced, true);
});

test('核对台看原文轨 → 导出字幕轨不动', () => {
  const r = resolveExportDefaults({
    ...base,
    exportTrack: 'both',
    appTrack: 'source',
    translationCounts: { 'zh-Hans': 300 },
  });
  assert.equal(r.track, 'both');
  assert.equal(r.trackSynced, false);
});

test('核对台看译文轨但该语种没译文 → 不跟着走', () => {
  const r = resolveExportDefaults({
    ...base,
    appTrack: 'target',
    trackLang: 'zh-Hans',
    translationCounts: { 'zh-Hans': 0 },
  });
  assert.equal(r.track, 'source');
  assert.equal(r.trackSynced, false);
});

test('语种列表按字母序（与视图的 translationLangs 同口径）', () => {
  assert.deepEqual(translatedLangs({ 'zh-Hans': 1, en: 1, 'zh-Hant': 1 }), ['en', 'zh-Hans', 'zh-Hant']);
});

test('语种列表变化：当前语种还在就不动', () => {
  assert.equal(reconcileExportLang(['zh-Hans', 'en'], 'en'), 'en');
});

test('语种列表变化：当前语种没了才切第一个', () => {
  assert.equal(reconcileExportLang(['zh-Hans', 'en'], 'zh-Hant'), 'zh-Hans');
});

test('语种列表为空 → 保持原样（不要在没译文时把语种清空）', () => {
  assert.equal(reconcileExportLang([], 'zh-Hans'), 'zh-Hans');
});

test('exportDefaults.svelte.ts 不碰历史（不调 editExportUi / checkpoint）', () => {
  const source = fs.readFileSync(
    path.join(HERE, '..', 'renderer', 'src', 'lib', 'exportDefaults.svelte.ts'),
    'utf8',
  );
  const code = source.replace(/\/\*[\s\S]*?\*\//g, ' ').replace(/\/\/[^\n]*/g, ' ');
  for (const forbidden of ['editExportUi', 'checkpoint', 'setExportOutDir', 'setExportLang', 'setExportTrack']) {
    assert.equal(code.includes(forbidden), false, `exportDefaults 里出现了 ${forbidden}——会把默认回填写进撤销栈`);
  }
});

test('ExportView 不再直接写 exporter.*', () => {
  const source = fs.readFileSync(
    path.join(HERE, '..', 'renderer', 'src', 'views', 'ExportView.svelte'),
    'utf8',
  );
  const code = source.replace(/\/\*[\s\S]*?\*\//g, ' ').replace(/\/\/[^\n]*/g, ' ');
  const hits = [...code.matchAll(/\bexporter\.([A-Za-z_$][\w$]*)\s*=(?!=)/g)].map((m) => m[1]);
  assert.deepEqual(hits, [], `视图里还在直写 exporter：${hits.join(', ')}`);
});
