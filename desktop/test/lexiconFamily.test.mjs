import assert from 'node:assert/strict';
import test from 'node:test';

import {
  autoRelatedForCard,
  buildFamilyTree,
  diffTermParts,
  familyPairKey,
  groupCardsByFilm,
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

test('autoRelatedForCard 合并手动关联、历史母子卡与高置信度同根词并过滤噪音', () => {
  const cards = [
    { id: 'c1', term: '我慢できない', parent_id: 'p1', related_ids: ['r1'] },
    { id: 'r1', term: '落ち着く' },
    { id: 'p1', term: '我慢' },
    { id: 'kid', term: 'もう我慢できない', parent_id: 'c1' },
    { id: 'auto1', term: '我慢できなくなる' },
    { id: 'noise1', term: 'それじゃ' },
    { id: 'noise2', term: 'それとも' },
    { id: 'noise3', term: 'されて' },
  ];
  const related = autoRelatedForCard(cards[0], cards).map((c) => c.id);
  assert.deepEqual(related, ['r1', 'p1', 'kid', 'auto1']);

  // 短假名虚词不互相误推
  const noiseRel = autoRelatedForCard(cards[5], cards).map((c) => c.id);
  assert.deepEqual(noiseRel, []);
});

test('groupCardsByFilm 按第一条例句影片聚类，无出处归入未关联影片并保持组内排序', () => {
  const cards = [
    { id: '1', examples: [{ source: 'MovieA_2026-01-01.srt' }] },
    { id: '2', examples: [] },
    { id: '3', examples: [{ source: 'MovieA_2026-02-02.srt' }] },
    { id: '4', examples: [{ source: 'MovieB.srt' }] },
  ];
  const extract = (s = '') => s.replace(/_\d{4}-\d{2}-\d{2}\.srt$/, '').replace(/\.srt$/, '');
  const groups = groupCardsByFilm(cards, extract);
  assert.deepEqual(
    groups.map((g) => ({ film: g.film, ids: g.cards.map((c) => c.id) })),
    [
      { film: 'MovieA', ids: ['1', '3'] },
      { film: '未关联影片', ids: ['2'] },
      { film: 'MovieB', ids: ['4'] },
    ],
  );
});
