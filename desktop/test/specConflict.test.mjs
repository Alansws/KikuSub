import assert from 'node:assert/strict';
import test from 'node:test';
import { conflictBadgeText, findGlossaryConflict } from '../renderer/src/lib/specConflict.ts';

const ENTRIES = [
  { canonical: '雪野百香里', target: '雪野百香里', aliases: ['雪野さん', 'Yukino'] },
  { canonical: '新宿御苑', target: '', aliases: ['御苑'] },
];

test('命中 canonical（忽略首尾空白与大小写）', () => {
  const hit = findGlossaryConflict('  雪野百香里 ', ENTRIES);
  assert.deepEqual(hit, {
    canonical: '雪野百香里',
    target: '雪野百香里',
    matchedBy: 'canonical',
  });
  assert.equal(conflictBadgeText(hit), '本片专名已规定 → 雪野百香里，以专名为准');
});

test('命中 alias（含大小写折叠）', () => {
  const hit = findGlossaryConflict('yukino', ENTRIES);
  assert.deepEqual(hit, {
    canonical: '雪野百香里',
    target: '雪野百香里',
    matchedBy: 'alias',
  });
});

test('命中无译名专名 → 返回「已规定正名」文案', () => {
  const hit = findGlossaryConflict('御苑', ENTRIES);
  assert.deepEqual(hit, {
    canonical: '新宿御苑',
    target: '',
    matchedBy: 'alias',
  });
  assert.equal(conflictBadgeText(hit), '本片专名已规定正名，以专名为准');
});

test('未命中 / 空输入 / 空表 → 返回 null', () => {
  assert.equal(findGlossaryConflict('おはよう', ENTRIES), null);
  assert.equal(findGlossaryConflict('   ', ENTRIES), null);
  assert.equal(findGlossaryConflict('雪野百香里', []), null);
});
