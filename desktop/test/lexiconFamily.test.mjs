import assert from 'node:assert/strict';
import test from 'node:test';

import {
  buildFamilyTree,
  diffTermParts,
  familyPairKey,
  rangeIds,
} from '../renderer/src/lib/lexiconFamily.ts';

test('diffTermParts 前缀派生：母词淡化、新增片段高亮', () => {
  assert.deepEqual(diffTermParts('我慢できない', 'もう我慢できない'), {
    common: '我慢できない',
    added: 'もう',
    prefix: false,
    suffix: true,
  });
  assert.deepEqual(diffTermParts('耳元で', '耳元で囁く'), {
    common: '耳元で',
    added: '囁く',
    prefix: true,
    suffix: false,
  });
  assert.deepEqual(diffTermParts('快楽', '快楽を感じる'), {
    common: '快楽',
    added: 'を感じる',
    prefix: true,
    suffix: false,
  });
});

test('diffTermParts 后缀包含', () => {
  assert.deepEqual(diffTermParts('できない', '我慢できない'), {
    common: 'できない',
    added: '我慢',
    prefix: false,
    suffix: true,
  });
});

test('buildFamilyTree 母卡在前、子卡挂在后，独立卡归入 ungrouped', () => {
  const cards = [
    { id: 'p', term: 'まだ' },
    { id: 'c1', term: 'まだまだ', parent_id: 'p', updated_at: 2 },
    { id: 'c2', term: 'まだね', parent_id: 'p', updated_at: 3 },
    { id: 'x', term: '独立' },
    { id: 'orphan', term: '孤儿', parent_id: 'missing' },
  ];
  const tree = buildFamilyTree(cards);
  assert.equal(tree.families.length, 1);
  assert.equal(tree.families[0].parent.id, 'p');
  assert.deepEqual(tree.families[0].children.map((c) => c.id), ['c2', 'c1']);
  assert.deepEqual(tree.ungrouped.map((c) => c.id), ['x', 'orphan']);
});

test('buildFamilyTree 跳过自指与横向关联', () => {
  const tree = buildFamilyTree([
    { id: 'a', term: 'A', parent_id: 'a' },
    { id: 'b', term: 'B', related_ids: ['a'] },
    { id: 'c', term: 'C', parent_id: 'a' },
  ]);
  assert.equal(tree.families[0].parent.id, 'a');
  assert.deepEqual(tree.families[0].children.map((c) => c.id), ['c']);
});

test('rangeIds 支持正反方向连选', () => {
  const ids = ['a', 'b', 'c', 'd'];
  assert.deepEqual(rangeIds(ids, 'b', 'd'), ['b', 'c', 'd']);
  assert.deepEqual(rangeIds(ids, 'c', 'a'), ['a', 'b', 'c']);
  assert.deepEqual(rangeIds(ids, 'missing', 'd'), ['d']);
});

test('familyPairKey 与顺序无关', () => {
  assert.equal(familyPairKey('a', 'b'), familyPairKey('b', 'a'));
});
