import assert from 'node:assert/strict';
import test from 'node:test';

import {
  compactTrackBadge,
  cueInlineMetrics,
  trackLangLabel,
} from '../renderer/src/lib/cueTimeNudge.ts';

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

test('compactTrackBadge 全同步时返回空串，有待处理时返回紧凑文案', () => {
  assert.equal(compactTrackBadge(0, 0), '');
  assert.equal(compactTrackBadge(3, 0), '3 待译');
  assert.equal(compactTrackBadge(0, 2), '2 已改');
  assert.equal(compactTrackBadge(3, 2), '3 待译 · 2 已改');
});
