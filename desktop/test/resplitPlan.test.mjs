import assert from 'node:assert/strict';
import test from 'node:test';

import {
  buildResplitTexts,
  defaultChunkSplitIndex,
  joinCueTexts,
  planResplit,
  segmentJaWords,
  segmentTranslationTokens,
} from '../renderer/src/lib/resplitPlan.ts';

function cue(start, end, text) {
  return { start, end, text };
}

test('joinCueTexts：中日文直连，西文单词间补空格', () => {
  assert.equal(joinCueTexts(['今日', 'は']), '今日は');
  assert.equal(joinCueTexts(['hello', 'world']), 'hello world');
  assert.equal(joinCueTexts(['', '  ', 'テスト']), 'テスト');
});

test('segmentJaWords & segmentTranslationTokens：切分日文与译文', () => {
  const ja = segmentJaWords('今日は晴れです');
  assert.ok(ja.length >= 3);
  assert.equal(ja.join(''), '今日は晴れです');

  const tr = segmentTranslationTokens('今天是晴天，一起出门吧');
  assert.ok(tr.length >= 2);
  assert.equal(tr.join(''), '今天是晴天，一起出门吧');
});

test('defaultChunkSplitIndex：处理 0 / 1 / 多块边界', () => {
  assert.equal(defaultChunkSplitIndex([], 0.5), 0);
  assert.equal(defaultChunkSplitIndex(['一'], 0.2), 0);
  assert.equal(defaultChunkSplitIndex(['一'], 0.8), 1);
  const idx = defaultChunkSplitIndex(['今日', 'は', '晴れ', 'です'], 0.5);
  assert.ok(idx >= 1 && idx < 4);
});

test('planResplit：gap 快路径、mid-cue、边界拒绝、4-5 句与不连续拒绝', () => {
  const cues = [
    cue(0, 1, 'あ'),
    cue(1, 2, 'い'),
    cue(2.2, 3.2, 'う'),
    cue(3.2, 4.2, 'え'),
    cue(4.2, 5.2, 'お'),
  ];

  // gap 快路径
  const gap = planResplit(cues, [0, 1, 2], 2.1);
  assert.equal(gap.ok, true);
  if (gap.ok) {
    assert.equal(gap.kind, 'gap');
    assert.deepEqual(gap.beforeIndices, [0, 1]);
    assert.deepEqual(gap.afterIndices, [2]);
  }

  // mid-cue 命中
  const mid = planResplit(cues, [0, 1, 2, 3, 4], 2.7);
  assert.equal(mid.ok, true);
  if (mid.ok && mid.kind === 'mid-cue') {
    assert.equal(mid.splitIndex, 2);
    assert.deepEqual(mid.beforeIndices, [0, 1]);
    assert.deepEqual(mid.afterIndices, [3, 4]);
    assert.ok(Math.abs(mid.ratio - 0.5) < 0.01);
  }

  // 贴边 < 50ms 拒绝
  assert.equal(planResplit(cues, [0, 1], 0.02).ok, false);
  assert.equal(planResplit(cues, [0, 1], 1.98).ok, false);

  // 不连续拒绝
  assert.equal(planResplit(cues, [0, 2], 1.5).ok, false);
  assert.equal(planResplit(cues, [0], 0.5).ok, false);
});

test('buildResplitTexts：含译文、无译文及 splitPos=0 / chunks.length 端点', () => {
  const cues = [cue(0, 1, '前'), cue(1, 3, '今日は晴れ'), cue(3, 4, '後')];
  const plan = planResplit(cues, [0, 1, 2], 2.0);
  assert.equal(plan.ok && plan.kind === 'mid-cue', true);
  if (!plan.ok || plan.kind !== 'mid-cue') return;

  const chunks = ['今日', 'は', '晴れ'];
  const trTexts = ['前译', '今天是晴天', '后译'];
  const trChunks = ['今天', '是', '晴天'];

  const midRes = buildResplitTexts(cues, plan, chunks, 2, trTexts, trChunks, 2);
  assert.equal(midRes.leftText, '前今日は');
  assert.equal(midRes.rightText, '晴れ後');
  assert.equal(midRes.leftTr, '前译今天是');
  assert.equal(midRes.rightTr, '晴天后译');

  // splitPos = 0：被切句整句归右
  const leftZero = buildResplitTexts(cues, plan, chunks, 0);
  assert.equal(leftZero.leftText, '前');
  assert.equal(leftZero.rightText, '今日は晴れ後');

  // splitPos = chunks.length：被切句整句归左
  const rightAll = buildResplitTexts(cues, plan, chunks, chunks.length);
  assert.equal(rightAll.leftText, '前今日は晴れ');
  assert.equal(rightAll.rightText, '後');
});
