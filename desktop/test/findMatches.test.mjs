import assert from 'node:assert/strict';
import test from 'node:test';

import {
  collectFindHits,
  filterSkippedHits,
  findHitKey,
  mergeAnchors,
  nextHitIndexAfterReplace,
  replacementHitAnchors,
  replacementHitAnchorsAfterReplaceAll,
  reseatAnchorsAfterReplaceAll,
  shiftAnchorsAfterReplace,
} from '../renderer/src/lib/findMatches.ts';

test('nextHitIndexAfterReplace：普通替换推进到同句后一处', () => {
  const nextHits = [
    { cue: 0, track: 'source', start: 0, end: 3 },
    { cue: 0, track: 'source', start: 6, end: 9 },
  ];
  const res = nextHitIndexAfterReplace(
    nextHits,
    { cue: 0, track: 'source', start: 0 },
    3,
  );
  assert.deepEqual(res, { pos: 1, wrapped: false });
});

test('nextHitIndexAfterReplace：双语同句跨轨 source -> target -> 下一句 source', () => {
  const hits = [
    { cue: 0, track: 'source', start: 0, end: 2 },
    { cue: 0, track: 'target', start: 0, end: 2 },
    { cue: 1, track: 'source', start: 0, end: 2 },
  ];
  assert.deepEqual(
    nextHitIndexAfterReplace(hits.slice(1), { cue: 0, track: 'source', start: 0 }, 2),
    { pos: 0, wrapped: false },
  );
  assert.deepEqual(
    nextHitIndexAfterReplace(hits.slice(2), { cue: 0, track: 'target', start: 0 }, 2),
    { pos: 0, wrapped: false },
  );
});

test('nextHitIndexAfterReplace：末尾回绕与空列表', () => {
  const onlyEarlier = [{ cue: 0, track: 'source', start: 1, end: 3 }];
  assert.deepEqual(
    nextHitIndexAfterReplace(onlyEarlier, { cue: 1, track: 'source', start: 0 }, 2),
    { pos: 0, wrapped: true },
  );
  assert.deepEqual(
    nextHitIndexAfterReplace([], { cue: 0, track: 'source', start: 0 }, 2),
    { pos: 0, wrapped: false },
  );
});

test('核心回归：单命中 棒 → 肉棒 不回绕命中新产生的 棒', () => {
  const query = '棒';
  const replacement = '肉棒';
  const textAfter = '肉棒';
  const rawHits = collectFindHits([{ text: textAfter }], ['source'], query, true, () => '');
  assert.deepEqual(rawHits, [{ cue: 0, track: 'source', start: 1, end: 2 }]);

  const consumed = mergeAnchors(
    [],
    replacementHitAnchors(rawHits, { cue: 0, track: 'source', start: 0 }, replacement.length),
  );
  assert.deepEqual(consumed, [{ cue: 0, track: 'source', start: 1 }]);

  const remaining = filterSkippedHits(rawHits, new Set(consumed.map(findHitKey)));
  assert.deepEqual(remaining, []);
});

test('核心回归：多命中 棒棒棒 → 肉棒肉棒肉棒 连续单处替换不膨胀', () => {
  const query = '棒';
  const replacement = '肉棒';
  let text = '棒棒棒';
  let consumed = [];
  let pos = 0;
  const starts = [];

  for (let i = 0; i < 5; i++) {
    const raw = collectFindHits([{ text }], ['source'], query, true, () => '');
    const excluded = new Set(consumed.map(findHitKey));
    const active = filterSkippedHits(raw, excluded);
    if (!active.length) break;
    const hit = active[pos];
    starts.push(hit.start);
    text = text.slice(0, hit.start) + replacement + text.slice(hit.end);
    consumed = shiftAnchorsAfterReplace(
      consumed,
      hit.cue,
      hit.track,
      hit.start,
      hit.end - hit.start,
      replacement.length,
    );
    const nextRaw = collectFindHits([{ text }], ['source'], query, true, () => '');
    consumed = mergeAnchors(
      consumed,
      replacementHitAnchors(nextRaw, hit, replacement.length),
    );
    const nextActive = filterSkippedHits(nextRaw, new Set(consumed.map(findHitKey)));
    pos = nextHitIndexAfterReplace(nextActive, hit, replacement.length).pos;
  }

  assert.deepEqual(starts, [0, 2, 4]);
  assert.equal(text, '肉棒肉棒肉棒');
  const finalRaw = collectFindHits([{ text }], ['source'], query, true, () => '');
  const finalActive = filterSkippedHits(finalRaw, new Set(consumed.map(findHitKey)));
  assert.equal(finalActive.length, 0);
});

test('核心回归：单处替换 + 全部替换混合流程不二次膨胀', () => {
  const query = '棒';
  const replacement = '肉棒';
  let text = '棒棒棒';
  let consumed = [];

  // 1) 单处替换第 1 处
  const hit0 = collectFindHits([{ text }], ['source'], query, true, () => '')[0];
  text = text.slice(0, hit0.start) + replacement + text.slice(hit0.end);
  assert.equal(text, '肉棒棒棒');
  const rawAfterOne = collectFindHits([{ text }], ['source'], query, true, () => '');
  consumed = mergeAnchors(
    consumed,
    replacementHitAnchors(rawAfterOne, hit0, replacement.length),
  );
  assert.deepEqual(consumed, [{ cue: 0, track: 'source', start: 1 }]);

  // 2) 剩余执行全部替换（传入 excludedKeys）
  const excluded = new Set(consumed.map(findHitKey));
  const targets = filterSkippedHits(rawAfterOne, excluded);
  assert.deepEqual(
    targets.map((h) => h.start),
    [2, 3],
  );
  let replaced = '';
  let last = 0;
  for (const h of targets) {
    replaced += text.slice(last, h.start) + replacement;
    last = h.end;
  }
  text = replaced + text.slice(last);
  assert.equal(text, '肉棒肉棒肉棒');

  const rawAfterAll = collectFindHits([{ text }], ['source'], query, true, () => '');
  consumed = mergeAnchors(
    reseatAnchorsAfterReplaceAll(consumed, targets, replacement.length),
    replacementHitAnchorsAfterReplaceAll(targets, rawAfterAll, replacement.length),
  );
  assert.deepEqual(
    consumed.map((a) => a.start),
    [1, 3, 5],
  );
  assert.equal(filterSkippedHits(rawAfterAll, new Set(consumed.map(findHitKey))).length, 0);
});

test('replacementHitAnchors：半开区间相交覆盖左跨界、不误伤紧邻旧命中', () => {
  // aab 中 ab -> bb 得 abb，新 ab 在 [0,2) 与写入区间 [1,3) 重叠
  const rawLeftOverlap = collectFindHits([{ text: 'abb' }], ['source'], 'ab', true, () => '');
  assert.deepEqual(
    replacementHitAnchors(rawLeftOverlap, { cue: 0, track: 'source', start: 1 }, 2),
    [{ cue: 0, track: 'source', start: 0 }],
  );

  // insertedLength = 0 返回空
  assert.deepEqual(
    replacementHitAnchors(rawLeftOverlap, { cue: 0, track: 'source', start: 1 }, 0),
    [],
  );

  // 紧邻未重叠：[0,2) 和 [4,6) 不与 [2,4) 重叠
  const adjacent = [
    { cue: 0, track: 'source', start: 0, end: 2 },
    { cue: 0, track: 'source', start: 4, end: 6 },
  ];
  assert.deepEqual(
    replacementHitAnchors(adjacent, { cue: 0, track: 'source', start: 2 }, 2),
    [],
  );
});

test('replacementHitAnchorsAfterReplaceAll：同句多处与跨轨互不串位', () => {
  const prev = [
    { cue: 0, track: 'source', start: 0, end: 1 },
    { cue: 0, track: 'source', start: 1, end: 2 },
  ];
  const next = [
    { cue: 0, track: 'source', start: 1, end: 2 },
    { cue: 0, track: 'source', start: 3, end: 4 },
    { cue: 0, track: 'target', start: 0, end: 1 },
  ];
  assert.deepEqual(replacementHitAnchorsAfterReplaceAll(prev, next, 2), [
    { cue: 0, track: 'source', start: 1 },
    { cue: 0, track: 'source', start: 3 },
  ]);
  assert.deepEqual(replacementHitAnchorsAfterReplaceAll(prev, next, 0), []);
});

test('shiftAnchorsAfterReplace：只平移同 cue/track 且 start > at 的锚点', () => {
  const anchors = [
    { cue: 0, track: 'source', start: 1 },
    { cue: 0, track: 'source', start: 5 },
    { cue: 0, track: 'target', start: 5 },
    { cue: 1, track: 'source', start: 5 },
  ];
  assert.equal(shiftAnchorsAfterReplace(anchors, 0, 'source', 1, 2, 2), anchors);
  const shifted = shiftAnchorsAfterReplace(anchors, 0, 'source', 1, 1, 3);
  assert.deepEqual(shifted, [
    { cue: 0, track: 'source', start: 1 },
    { cue: 0, track: 'source', start: 7 },
    { cue: 0, track: 'target', start: 5 },
    { cue: 1, track: 'source', start: 5 },
  ]);
});

test('reseatAnchorsAfterReplaceAll：按前面命中的累计位移重定位', () => {
  const anchors = [
    { cue: 0, track: 'source', start: 0 },
    { cue: 0, track: 'source', start: 4 },
  ];
  assert.equal(reseatAnchorsAfterReplaceAll([], [], 2).length, 0);
  const hits = [
    { cue: 0, track: 'source', start: 1, end: 2 },
    { cue: 0, track: 'source', start: 2, end: 3 },
    { cue: 0, track: 'source', start: 5, end: 6 },
  ];
  assert.deepEqual(reseatAnchorsAfterReplaceAll(anchors, hits, 2), [
    { cue: 0, track: 'source', start: 0 },
    { cue: 0, track: 'source', start: 6 },
  ]);
});

test('mergeAnchors：按 findHitKey 去重并保持顺序', () => {
  const a = [
    { cue: 0, track: 'source', start: 1 },
    { cue: 0, track: 'source', start: 3 },
  ];
  const b = [
    { cue: 0, track: 'source', start: 3 },
    { cue: 0, track: 'target', start: 1 },
  ];
  assert.deepEqual(mergeAnchors(a, b), [
    { cue: 0, track: 'source', start: 1 },
    { cue: 0, track: 'source', start: 3 },
    { cue: 0, track: 'target', start: 1 },
  ]);
});
