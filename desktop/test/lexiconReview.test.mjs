/**
 * 闪卡复习的调度与朗读纯逻辑（`lib/lexiconReview.ts`）单测。
 *
 * 锁的是「背诵手感」本身：哪张先出来、点了「记住了」下次隔多久、
 * 「没记住」是不是立刻再出现。用户能靠这套节奏建立记忆，规则一改就伤。
 */

import assert from 'node:assert/strict';
import test from 'node:test';

import {
  QUICK_TAGS,
  REVIEW_INTERVALS,
  extractBracketTags,
  hasJapaneseVoice,
  nextIntervalDays,
  nextMastery,
  nextReviewAt,
  formatNextReviewLabel,
  reviewOrder,
  speakJapanese,
  stripBracketTags,
} from '../renderer/src/lib/lexiconReview.ts';

function card(id, extra = {}) {
  return {
    id,
    term: `語${id}`,
    meaning: '',
    romaji: '',
    encounters: 1,
    mastery: 0,
    review_count: 0,
    ...extra,
  };
}

/* ------------------------------------------------------------------ 顺序 */

test('高频遇见且没掌握的排最前', () => {
  const rows = [
    card('low', { encounters: 1, mastery: 3 }),
    card('hot', { encounters: 5, mastery: 0 }),
    card('warm', { encounters: 3, mastery: 1 }),
  ];
  const order = reviewOrder(rows).map((row) => row.id);
  assert.equal(order[0], 'hot');
  assert.ok(order.indexOf('warm') < order.indexOf('low'));
});

test('同分时顺序稳定（同一批卡每次打开顺序一样）', () => {
  const rows = [card('b'), card('a'), card('c')];
  const first = reviewOrder(rows).map((row) => row.id);
  const second = reviewOrder([...rows].reverse()).map((row) => row.id);
  assert.deepEqual(first, second);
});

/* ------------------------------------------------------------------ 调度 */

test('「没记住」间隔为 0 且掌握度清零', () => {
  assert.equal(nextIntervalDays(3, 1), 0);
  assert.equal(nextMastery(3, 1), 0);
});

test('「熟了」掌握度 +1、间隔按 1/2/4/7 递增', () => {
  assert.equal(nextMastery(0, 3), 1);
  assert.equal(nextIntervalDays(0, 3), REVIEW_INTERVALS[1]);
  assert.equal(nextIntervalDays(1, 3), REVIEW_INTERVALS[2]);
  assert.equal(nextIntervalDays(2, 3), REVIEW_INTERVALS[3]);
  assert.equal(nextMastery(2, 3), 3);
  assert.equal(nextIntervalDays(3, 3), REVIEW_INTERVALS[3], '已熟练的不再无限往后推');
});

test('「模糊」间隔减半、掌握度不涨', () => {
  assert.equal(nextIntervalDays(2, 2), 1);
  assert.equal(nextIntervalDays(3, 2), 2);
  assert.equal(nextMastery(2, 2), 1);
});

test('nextReviewAt 按间隔推算到将来', () => {
  const now = 1_700_000_000;
  assert.equal(nextReviewAt(0, 3, now), now + 86400);
  assert.equal(nextReviewAt(0, 1, now), now);
});

test('formatNextReviewLabel：无排期 / epoch 0 显示未安排，有效日期显示日期', () => {
  assert.equal(formatNextReviewLabel(0), '未安排');
  assert.equal(formatNextReviewLabel(null), '未安排');
  assert.equal(formatNextReviewLabel(undefined), '未安排');
  assert.equal(formatNextReviewLabel(1), '未安排', '1970/1/1 这类 epoch 残值也按未安排');
  const label = formatNextReviewLabel(1_700_000_000);
  assert.notEqual(label, '未安排');
  assert.match(label, /^\d{4}\//);
});

/* ------------------------------------------------------------------ 朗读 */

test('没有日语音色时静默失败（不抛错、不打断背诵）', () => {
  const fake = { getVoices: () => [], speak: () => {} };
  assert.equal(hasJapaneseVoice(fake), false);
  assert.equal(speakJapanese('耳元で', fake), true);
});

test('环境没有 speechSynthesis 时返回 false', () => {
  assert.equal(speakJapanese('耳元で', null), false);
  assert.equal(speakJapanese('', null), false);
});

test('挑得到日语音色时用它', () => {
  let used = null;
  const fake = {
    getVoices: () => [{ lang: 'ja-JP', name: 'Kyoko' }],
    speak: (utterance) => {
      used = utterance;
    },
  };
  assert.equal(hasJapaneseVoice(fake), true);
  assert.equal(speakJapanese('耳元で', fake), true);
  assert.equal(used.lang, 'ja-JP');
});

/* ------------------------------------------------------------------ 标签 */

test('从释义里抠出手写标签并清掉括号', () => {
  assert.deepEqual(extractBracketTags('【拟态词】硬邦邦的'), ['拟态词']);
  assert.deepEqual(extractBracketTags('【语法】固定句式【拟声】'), ['语法', '拟声']);
  assert.equal(stripBracketTags('【拟态词】硬邦邦的'), '硬邦邦的');
});

test('预置标签是四个轻量胶囊', () => {
  assert.equal(QUICK_TAGS.length, 4);
  assert.ok(QUICK_TAGS.includes('拟声拟态'));
});
