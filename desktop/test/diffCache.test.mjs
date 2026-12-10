import assert from 'node:assert/strict';
import test from 'node:test';

import { DiffCache, diffKey } from '../renderer/src/lib/diffCache.ts';

/**
 * 词级 diff 缓存的守卫（2026-12 前端优化 · A6 / P6-1）。
 *
 * 这两条是**性能红线**，写错了用户就会觉得「每次点勾选框都卡一下」：
 *
 * 1. `before === after` 的行**不调 compute**（未改的行算它没意义）；
 * 2. 同一对文本**只算一次**（缓存命中的那次不能再调 compute）。
 *
 * 第三条是缓存作废：提案重新加载后内容变了，旧结果必须不再被读到。
 */

test('未改的行不调用 compute（只对 before !== after 算）', () => {
  const cache = new DiffCache();
  let calls = 0;
  const result = cache.get('同样的字', '同样的字', () => {
    calls += 1;
    return [{ op: 'eq', text: '同样的字' }];
  });
  assert.deepEqual(result, []);
  assert.equal(calls, 0, '内容相同时不该调用 charDiff');
  assert.equal(cache.size, 0, '内容相同时不该占缓存');
});

test('同一对文本只算一次（第二次命中缓存）', () => {
  const cache = new DiffCache();
  let calls = 0;
  const compute = () => {
    calls += 1;
    return [{ op: 'del', text: 'A' }, { op: 'ins', text: 'B' }];
  };
  const first = cache.get('原文', '新文', compute);
  const second = cache.get('原文', '新文', compute);
  assert.equal(calls, 1, '同一对文本第二次必须走缓存');
  assert.deepEqual(first, second);
  assert.equal(cache.size, 1);
});

test('不同的对分开缓存', () => {
  const cache = new DiffCache();
  let calls = 0;
  const compute = () => {
    calls += 1;
    return [];
  };
  cache.get('a', 'b', compute);
  cache.get('a', 'c', compute);
  cache.get('d', 'b', compute);
  assert.equal(calls, 3);
  assert.equal(cache.size, 3);
});

test('clear() 之后重新计算（提案重载要清整表）', () => {
  const cache = new DiffCache();
  let calls = 0;
  const compute = () => {
    calls += 1;
    return [];
  };
  cache.get('a', 'b', compute);
  assert.equal(calls, 1);
  cache.clear();
  assert.equal(cache.size, 0);
  cache.get('a', 'b', compute);
  assert.equal(calls, 2, 'clear 之后必须重新算');
});

test('缓存键把两段文本分开，不会撞', () => {
  // 「ab」+「c」与「a」+「bc」不能撞成同一个键
  assert.notEqual(diffKey('ab', 'c'), diffKey('a', 'bc'));
});

test('一屏 1000 行只算「改过的那几行」，不是每次点击重算整表', () => {
  const cache = new DiffCache();
  let calls = 0;
  // 1000 行里只有 12 行改过 —— 模拟整表首次渲染 + 用户点了一次勾选
  const rows = Array.from({ length: 1000 }, (_, i) => ({
    before: `第 ${i} 句原文`,
    after: i % 83 === 0 ? `第 ${i} 句改过` : `第 ${i} 句原文`,
  }));
  const renderAll = () => {
    for (const row of rows) {
      cache.get(row.before, row.after, () => {
        calls += 1;
        return [];
      });
    }
  };
  renderAll();
  const firstPass = calls;
  assert.ok(firstPass <= 13, `首次渲染最多算 12–13 行，实际 ${firstPass}`);

  // 用户点了一次勾选 → 整表重渲染，但缓存全命中，一次都不该再算
  renderAll();
  assert.equal(calls, firstPass, '点勾选后的重渲染必须零计算量');
});
