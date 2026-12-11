/**
 * C-2 行为锁定：AI 分块参数的空输入兜底。
 *
 * 背景：设置页三个数字框清空后是空串，`Number('')` = 0。原来写的是
 * `Number(x) || fallback`，同时犯两个错：
 *   - 空输入 → 0（`context_cues` 的 0 表示「不带上下文」，后端默认却是 5）；
 *   - 显式 `0` → 被 `||` 吞成 fallback，用户填 0 反而变成 200/120/5。
 *
 * 这里锁「只有空串 / 非数字才回退，显式 0 必须保留」。
 */

import assert from 'node:assert/strict';
import test from 'node:test';

import { AI_DEFAULTS, numberOrFallback } from '../renderer/src/lib/settings/aiNumbers.ts';

test('空串回退到后端默认值', () => {
  assert.equal(numberOrFallback('', AI_DEFAULTS.contextCues), 5);
  assert.equal(numberOrFallback('', AI_DEFAULTS.maxChunkCues), 200);
});

test('显式 0 必须保留（context_cues = 0 是合法值：不带上下文）', () => {
  assert.equal(numberOrFallback(0, AI_DEFAULTS.contextCues), 0);
  assert.equal(numberOrFallback('0', AI_DEFAULTS.contextCues), 0);
});

test('数字字符串按数字解析', () => {
  assert.equal(numberOrFallback('12', AI_DEFAULTS.contextCues), 12);
  assert.equal(numberOrFallback(30, AI_DEFAULTS.contextCues), 30);
});

test('null / undefined 回退', () => {
  assert.equal(numberOrFallback(null, AI_DEFAULTS.contextCues), 5);
  assert.equal(numberOrFallback(undefined, AI_DEFAULTS.translateChunkCues), 120);
});

test('纯空格也算空输入（Number("   ") === 0，不 trim 就会被当成显式 0）', () => {
  assert.equal(numberOrFallback('   ', AI_DEFAULTS.contextCues), 5);
  assert.equal(numberOrFallback('\t\n', AI_DEFAULTS.maxChunkCues), 200);
});

test('非数字回退（不产生 NaN 发给后端）', () => {
  assert.equal(numberOrFallback('abc', AI_DEFAULTS.maxChunkCues), 200);
  assert.equal(numberOrFallback(Number.NaN, AI_DEFAULTS.maxChunkCues), 200);
  assert.equal(numberOrFallback(Number.POSITIVE_INFINITY, AI_DEFAULTS.maxChunkCues), 200);
});

test('默认值与 core/settings.py 的 DEFAULTS 一致', () => {
  // 这三个数字在后端是 ai_max_chunk_cues / ai_translate_chunk_cues / ai_context_cues
  assert.deepEqual(AI_DEFAULTS, { maxChunkCues: 200, translateChunkCues: 120, contextCues: 5 });
});
