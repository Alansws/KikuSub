/**
 * 条号区间的只读工具（`lib/cueBatch.ts`）。
 *
 * 2026-12-11 起这个模块**不再有状态推进**：`resizeBatch` / `nextBatch` /
 * `previousBatch` 那套「裸条号分批」已整体退场，分批只走 `aiChunkPlan.ts`。
 * 留下的是三条真正无状态的边界：
 * 1. 区间永远夹在处理范围里，用户输错数字不崩、不越界；
 * 2. 条数只由区间算，不缓存；
 * 3. 指纹只看媒体 + 范围 + 区间 + 条数，不含文本 —— 改前面某句的字不会换指纹。
 */

import assert from 'node:assert/strict';
import test from 'node:test';

import {
  EMPTY_RANGE,
  batchKey,
  clampRange,
  rangeCount,
} from '../renderer/src/lib/cueBatch.ts';

const SPAN = { from: 1, to: 291, count: 291 };

test('clampRange 把任意输入夹进处理范围，起止反了也不抛错', () => {
  assert.deepEqual(clampRange({ from: 1, to: 151 }, SPAN), { from: 1, to: 151 });
  assert.deepEqual(clampRange({ from: 152, to: 291 }, SPAN), { from: 152, to: 291 });
  assert.deepEqual(clampRange({ from: 200, to: 100 }, SPAN), { from: 200, to: 200 });
  assert.deepEqual(clampRange({ from: -5, to: 9999 }, SPAN), { from: 1, to: 291 });
  assert.deepEqual(clampRange({ from: 0, to: 0 }, SPAN), { from: 1, to: 1 });
});

test('空范围返回空区间，不产生 from=0 的假区间', () => {
  const empty = { from: 0, to: 0, count: 0 };
  assert.deepEqual(clampRange({ from: 3, to: 5 }, empty), EMPTY_RANGE);
});

test('处理范围变小时区间跟着缩，状态仍可用', () => {
  const small = { from: 10, to: 20, count: 11 };
  assert.deepEqual(clampRange({ from: 152, to: 291 }, small), { from: 20, to: 20 });
  assert.equal(rangeCount({ from: 20, to: 20 }), 1);
});

test('区间指纹不含文本：改一句文字不会换指纹；换范围 / 区间才算另一批', () => {
  const base = batchKey('film-a', SPAN, { from: 1, to: 151 }, 291, 'polish');
  assert.equal(batchKey('film-a', SPAN, { from: 1, to: 151 }, 291, 'polish'), base);
  assert.notEqual(batchKey('film-a', SPAN, { from: 152, to: 291 }, 291, 'polish'), base);
  assert.notEqual(
    batchKey('film-a', { from: 1, to: 200, count: 200 }, { from: 1, to: 151 }, 291, 'polish'),
    base,
  );
  assert.notEqual(batchKey('film-b', SPAN, { from: 1, to: 151 }, 291, 'polish'), base);
});
