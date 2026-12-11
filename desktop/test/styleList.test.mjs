/**
 * 风格校准库列表口径（`lib/styleList.ts`）单测。
 *
 * 锁的都是「看起来对、点下去才发现错」的行为：
 *   - 刚加的样本必须落在第一行（旧实现按磁盘顺序，新条目在最后）；
 *   - 搜索多词是 AND、全角/半角空格等价；
 *   - 近重复只提示「同原文 + 不同译法」，同一条自身不算。
 */

import assert from 'node:assert/strict';
import test from 'node:test';

import {
  filterStyleExamples,
  nearDuplicates,
  normalizeForMatch,
  segmentStyleExamples,
  siblingCount,
  sortStyleExamples,
  styleListRows,
} from '../renderer/src/lib/styleList.ts';

const row = (id, over = {}) => ({
  id,
  profile: 'default',
  jp: '原文',
  bad_zh: '',
  good_zh: '理想',
  reason: '',
  terms: [],
  pinned: false,
  source: '',
  used_count: 0,
  created_at: 0,
  updated_at: 0,
  ...over,
});

test('normalizeForMatch 折叠空白与全角', () => {
  const canonical = normalizeForMatch('やばい やばやばやば');
  assert.equal(normalizeForMatch('やばい  やばやばやば'), canonical);
  assert.equal(normalizeForMatch('やばい\tやばやばやば'), canonical);
  assert.equal(normalizeForMatch('やばい\nやばやばやば'), canonical);
  assert.equal(normalizeForMatch('やばい　やばやばやば'), canonical);
  assert.equal(normalizeForMatch('  AbC  '), 'abc');
});

test('默认排序：最近更新的在最上面', () => {
  const rows = [
    row('old', { updated_at: 100 }),
    row('new', { updated_at: 300 }),
    row('mid', { updated_at: 200 }),
  ];
  assert.deepEqual(
    sortStyleExamples(rows, 'updated').map((r) => r.id),
    ['new', 'mid', 'old'],
  );
});

test('黄金优先：置顶在前，同组内仍按最近更新', () => {
  const rows = [
    row('a', { updated_at: 300 }),
    row('b', { pinned: true, updated_at: 100 }),
    row('c', { pinned: true, updated_at: 200 }),
  ];
  assert.deepEqual(
    sortStyleExamples(rows, 'pinned').map((r) => r.id),
    ['c', 'b', 'a'],
  );
});

test('使用最多：按命中次数，同分回落最近更新', () => {
  const rows = [
    row('a', { used_count: 1, updated_at: 100 }),
    row('b', { used_count: 9, updated_at: 100 }),
    row('c', { used_count: 1, updated_at: 200 }),
  ];
  assert.deepEqual(
    sortStyleExamples(rows, 'used').map((r) => r.id),
    ['b', 'c', 'a'],
  );
});

test('排序不改原数组（$derived 反复调用要稳定）', () => {
  const rows = [row('a', { updated_at: 1 }), row('b', { updated_at: 2 })];
  sortStyleExamples(rows, 'updated');
  assert.deepEqual(rows.map((r) => r.id), ['a', 'b']);
});

test('搜索：多词 AND，覆盖反例/理想/备注/词锚', () => {
  const rows = [
    row('a', { jp: 'やばい  やばやばやば', bad_zh: '糟糕，真的要射出来了', good_zh: '不行，真的要射了' }),
    row('b', { jp: 'すっごい立ってるわ', good_zh: '勃起得好厉害' }),
    row('c', { jp: '焦らされて', reason: '短句节奏', terms: ['焦らす'] }),
  ];
  assert.deepEqual(filterStyleExamples(rows, 'やばい 射了').map((r) => r.id), ['a']);
  assert.deepEqual(filterStyleExamples(rows, '短句').map((r) => r.id), ['c']);
  assert.deepEqual(filterStyleExamples(rows, '焦らす').map((r) => r.id), ['c']);
  // 空查询不过滤
  assert.equal(filterStyleExamples(rows, '   ').length, 3);
});

test('分段：黄金置顶 / 带反例', () => {
  const rows = [row('a', { pinned: true }), row('b', { bad_zh: '机翻' }), row('c')];
  assert.deepEqual(segmentStyleExamples(rows, 'pinned').map((r) => r.id), ['a']);
  assert.deepEqual(segmentStyleExamples(rows, 'with_bad').map((r) => r.id), ['b']);
  assert.equal(segmentStyleExamples(rows, 'all').length, 3);
});

test('近重复：同原文不同译法才算，自己不算', () => {
  const rows = [
    row('a', { jp: 'やばい やばやばやば', good_zh: '不行' }),
    row('b', { jp: 'やばい  やばやばやば', good_zh: '糟了' }),
    row('c', { jp: '別の文', good_zh: '不行' }),
  ];
  // 双空格与单空格算同一句（与后端 fold 同口径）
  assert.deepEqual(nearDuplicates(rows, { jp: 'やばい やばやばやば', good_zh: '不行' }).map((r) => r.id), ['b']);
  // 编辑自己时不能提示自己
  assert.deepEqual(
    nearDuplicates(rows, { id: 'a', jp: 'やばい やばやばやば', good_zh: '不行' }).map((r) => r.id),
    ['b'],
  );
  // 空原文没有提示
  assert.deepEqual(nearDuplicates(rows, { jp: '  ', good_zh: 'x' }), []);
});

test('siblingCount 统计同原文的其它译法条数', () => {
  const rows = [
    row('a', { jp: 'やばい', good_zh: '不行' }),
    row('b', { jp: 'やばい', good_zh: '糟了' }),
    row('c', { jp: '別', good_zh: '不行' }),
  ];
  assert.equal(siblingCount(rows, rows[0]), 1);
  assert.equal(siblingCount(rows, rows[2]), 0);
});

test('管线顺序：分段 → 搜索 → 排序', () => {
  const rows = [
    row('a', { jp: 'あ', pinned: true, updated_at: 100 }),
    row('b', { jp: 'あ い', updated_at: 300 }),
    row('c', { jp: 'あ', updated_at: 200 }),
  ];
  assert.deepEqual(
    styleListRows(rows, { filter: 'pinned', sort: 'updated' }).map((r) => r.id),
    ['a'],
  );
  assert.deepEqual(
    styleListRows(rows, { query: 'あ', sort: 'updated' }).map((r) => r.id),
    ['b', 'c', 'a'],
  );
});
