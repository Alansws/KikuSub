/**
 * 风格样本的「按原文找」与「批量迁移选择」纯逻辑。
 *
 * 用户实测：`ごくごく` 被 ASR 听错后收进风格库，后来在核对台改成 `ガクガク`，
 * 风格库里那条仍留着错听文本——它会继续当 Few-Shot 喂模型，等于教模型照着
 * 错听文本翻。所以「改原文后找到同句旧样本」这个能力要锁死。
 */

import assert from 'node:assert/strict';
import test from 'node:test';

import { normalizeForMatch } from '../renderer/src/lib/styleList.ts';

function row(id, jp, profile = 'default') {
  return {
    id,
    profile,
    jp,
    bad_zh: '',
    good_zh: '译法',
    reason: '',
    terms: [],
    pinned: false,
    source: '',
    used_count: 0,
    created_at: 0,
    updated_at: 0,
  };
}

test('normalizeForMatch：NFKC + 空白折叠 + 小写', () => {
  assert.equal(normalizeForMatch('  ＤＭＯＷ  '), 'dmow');
  assert.equal(normalizeForMatch('A  B'), 'a b');
});

test('同一句原文（折叠后相同）能被找到', () => {
  const rows = [row('a', 'ごくごく'), row('b', 'ガクガク')];
  const needle = normalizeForMatch('ごくごく');
  const hit = rows.filter((item) => normalizeForMatch(item.jp) === needle);
  assert.deepEqual(hit.map((item) => item.id), ['a']);
});

test('改词之后旧文本不再命中（不会误伤别的样本）', () => {
  const rows = [row('a', 'ごくごく')];
  const needle = normalizeForMatch('ガクガク');
  assert.equal(rows.filter((item) => normalizeForMatch(item.jp) === needle).length, 0);
});
