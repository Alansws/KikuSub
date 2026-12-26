import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

import {
  compactTrackBadge,
  cueInlineMetrics,
  formatCompactCueRange,
  trackLangLabel,
} from '../renderer/src/lib/cueTimeNudge.ts';

const __dirname = path.dirname(fileURLToPath(import.meta.url));

test('trackLangLabel 把技术语种代号映射为可读中文名', () => {
  assert.equal(trackLangLabel('zh-Hans'), '简体中文');
  assert.equal(trackLangLabel('zh-hans'), '简体中文');
  assert.equal(trackLangLabel('zh-Hant'), '繁體中文');
  assert.equal(trackLangLabel('en'), '英文');
  assert.equal(trackLangLabel('ja'), '日文');
  assert.equal(trackLangLabel('custom-x'), 'custom-x');
  assert.equal(trackLangLabel(''), '译文');
});

test('cueInlineMetrics 实时计算字数、CPS、告警级别与句内换行', () => {
  const normalJa = cueInlineMetrics('脳みそが気持ちいいこと求め出してる', 5.1);
  assert.equal(normalJa.chars, 17);
  assert.equal(normalJa.lang, 'ja');
  assert.equal(normalJa.tone, 'ok');
  assert.equal(normalJa.hasNewline, false);
  assert.ok(normalJa.cps > 3 && normalJa.cps < 4);

  const fastZh = cueInlineMetrics('一二三四五六七八九十十一十二十三', 1.0, 'zh-Hans');
  assert.equal(fastZh.lang, 'zh');
  assert.equal(fastZh.tone, 'warn');

  const veryFastZh = cueInlineMetrics('一二三四五六七八九十十一十二十三十四十五', 1.0, 'zh-Hans');
  assert.equal(veryFastZh.tone, 'error');

  const withNl = cueInlineMetrics('我要让你\n变得更舒服哦', 2.5, 'zh-Hans');
  assert.equal(withNl.hasNewline, true);
  assert.equal(withNl.chars, 10);

  const empty = cueInlineMetrics('   ', 2.0);
  assert.equal(empty.chars, 0);
  assert.equal(empty.hasNewline, false);
});

test('formatCompactCueRange 覆盖 <1h、≥1h 进位、跨小时进位、异常值兜底与 9h 长度上限', () => {
  assert.equal(formatCompactCueRange(0.5, 3.5), '00:00.5 → 00:03.5');
  assert.equal(formatCompactCueRange(4229.98, 4232.03), '1:10:30.0 → 1:10:32.0');
  assert.equal(formatCompactCueRange(3599.96, 3599.98), '1:00:00.0 → 1:00:00.0');
  assert.equal(formatCompactCueRange(-2, Number.NaN), '00:00.0 → 00:00.0');
  const nineH = formatCompactCueRange(32400, 32405.24);
  assert.ok(nineH.length <= 21);
  assert.doesNotMatch(nineH, /\.\.\.|…/);
});

test('compactTrackBadge 全同步时返回空串，有待处理时返回紧凑文案', () => {
  assert.equal(compactTrackBadge(0, 0), '');
  assert.equal(compactTrackBadge(3, 0), '3 待译');
  assert.equal(compactTrackBadge(0, 2), '2 已改');
  assert.equal(compactTrackBadge(3, 2), '3 待译 · 2 已改');
});

test('TrackBar.svelte 保留 .tb-pill 胶囊样式与单行截断，防止退化为原生灰框按钮', () => {
  const src = fs.readFileSync(
    path.join(__dirname, '..', 'renderer', 'src', 'components', 'inspector', 'TrackBar.svelte'),
    'utf8',
  );
  const pillRule = src.match(/\.tb-pill\s*\{([^}]*)\}/);
  assert.ok(pillRule, 'TrackBar.svelte 缺少 .tb-pill 样式规则');
  assert.match(pillRule[1], /appearance:\s*none/);
  assert.match(pillRule[1], /border-radius:\s*var\(--rad-pill\)/);
  assert.match(pillRule[1], /white-space:\s*nowrap/);
  assert.match(pillRule[1], /text-overflow:\s*ellipsis/);
  assert.match(src, /\.tb-pill\.warn\s*\{[^}]*background:\s*var\(--warn-soft\)/);
});
