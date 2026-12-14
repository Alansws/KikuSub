/**
 * 专名巡检队列的纯逻辑（`lib/glossaryQueue.ts`，2026-12-13 Q1-S3）。
 *
 * 三件事必须钉死，它们各自对应一次真实踩坑：
 *
 * 1. **同句多命中按句折叠**——否则同一行字幕在队列里刷三四遍，用户以为有三条问题；
 * 2. **勾选键带 `entity_id`**——只按句号勾选会把「勾了这一句」变成「两个角色一起改」；
 * 3. **提交目标去重**——同句多命中只提交一次，否则历史标签里的计数虚高。
 */
import assert from 'node:assert/strict';
import test from 'node:test';

import {
  applyTargets,
  groupHitsByCue,
  hitCountsByEntity,
  hitKey,
  scanSummaryText,
} from '../renderer/src/lib/glossaryQueue.ts';

const hit = (over) => ({
  entity_id: 'ent_kanna',
  canonical: 'カンナ',
  target: '环奈',
  cue_index: 3,
  start: 2.2,
  text: '私の名前は甘夏',
  span: '甘夏',
  tier: 'exact',
  reason: '命中别名「甘夏」',
  similarity: 0,
  alt_text: '',
  ...over,
});

test('hitKey 带上 entity_id：两个角色挤在一句里时能分别勾选', () => {
  const a = hit({ entity_id: 'ent_kanna', cue_index: 7 });
  const b = hit({ entity_id: 'ent_eri', cue_index: 7, span: 'エリー' });
  assert.notEqual(hitKey(a), hitKey(b));
  assert.equal(hitKey(a), 'ent_kanna|7');
});

test('groupHitsByCue 把同句的多个命中折成一行，并按句号升序', () => {
  const rows = groupHitsByCue([
    hit({ cue_index: 9 }),
    hit({ cue_index: 3 }),
    hit({ cue_index: 3, entity_id: 'ent_eri', span: 'エリー' }),
  ]);
  assert.deepEqual(rows.map((row) => row.index), [3, 9]);
  assert.equal(rows[0].hits.length, 2);
  assert.equal(rows[1].hits.length, 1);
  // 折叠出来的行必须保留原句文本：队列里要让人一眼读出来。
  assert.equal(rows[0].text, '私の名前は甘夏');
});

test('groupHitsByCue 对空输入返回空数组（不是 undefined）', () => {
  assert.deepEqual(groupHitsByCue([]), []);
});

test('applyTargets(exact) 提交全部命中，但句号 / 实体号各自去重', () => {
  const hits = [
    hit({ cue_index: 3 }),
    hit({ cue_index: 3, entity_id: 'ent_eri' }),
    hit({ cue_index: 8 }),
  ];
  const { cueIndices, entityIds } = applyTargets(hits, {}, 'exact');
  assert.deepEqual(cueIndices, [3, 8]);
  assert.deepEqual(entityIds, ['ent_kanna', 'ent_eri']);
});

test('applyTargets(picked) 只提交勾过的那几条', () => {
  const hits = [
    hit({ cue_index: 3 }),
    hit({ cue_index: 8 }),
    hit({ cue_index: 12, entity_id: 'ent_eri', tier: 'phonetic' }),
  ];
  const picked = { [hitKey(hits[1])]: true, [hitKey(hits[2])]: true };
  const { cueIndices, entityIds } = applyTargets(hits, picked, 'picked');
  assert.deepEqual(cueIndices, [8, 12]);
  assert.deepEqual(entityIds, ['ent_kanna', 'ent_eri']);
});

test('applyTargets 在什么都没勾时返回两个空数组（调用方据此给提示）', () => {
  const { cueIndices, entityIds } = applyTargets([hit({})], {}, 'picked');
  assert.deepEqual(cueIndices, []);
  assert.deepEqual(entityIds, []);
});

test('hitCountsByEntity 按实体 id 归集精确 / 疑似，不按 canonical', () => {
  const map = hitCountsByEntity({
    exact: [hit({}), hit({ cue_index: 5 })],
    phonetic: [hit({ cue_index: 8, tier: 'phonetic' })],
  });
  assert.deepEqual(map.get('ent_kanna'), { exact: 2, suspect: 1 });
});

test('hitCountsByEntity 对 null 扫描结果返回空 Map（不是抛错）', () => {
  assert.equal(hitCountsByEntity(null).size, 0);
  assert.equal(hitCountsByEntity(undefined).size, 0);
});

test('scanSummaryText 报「还剩多少活」，而不是命中条数', () => {
  assert.equal(scanSummaryText(null), '还没有巡检结果');
  assert.equal(
    scanSummaryText({ cues: 212, exact: 3, phonetic: 13, candidates: 16, ratio: 0.0755 }),
    '16 / 212 条可疑（7.6%）· 确定 3 · 疑似 13',
  );
  assert.equal(
    scanSummaryText({ cues: 212, exact: 0, phonetic: 0, candidates: 0, ratio: 0 }),
    '全片没有可疑命中',
  );
});
