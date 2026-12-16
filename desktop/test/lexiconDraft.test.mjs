import assert from 'node:assert/strict';
import test from 'node:test';

import {
  addDraftExample,
  draftToCard,
  emptyDraft,
  syncActiveExample,
  toggleCueExample,
} from '../renderer/src/lib/lexiconDraft.ts';

test('P2-2: 清空 exampleJp 并同步后 draftToCard() 不复活旧例句', () => {
  const draft = emptyDraft();
  draft.term = '食べる';
  draft.examples = [{ jp: 'ご飯を食べる', zh: '吃饭', source: 'ep1 00:01:00' }];
  draft.activeExampleIdx = 0;
  draft.exampleJp = '';
  draft.exampleZh = '';
  draft.source = '';

  syncActiveExample(draft);
  const card = draftToCard(draft, 'card_1');
  assert.deepEqual(card.examples, []);
});

test('P2-1: addDraftExample() 保住当前行并追加空白行且切到新行', () => {
  const draft = emptyDraft();
  draft.term = '走る';
  draft.examples = [{ jp: '速く走る', zh: '快跑', source: 'ep2 00:02:00' }];
  draft.activeExampleIdx = 0;
  draft.exampleJp = '速く走る';
  draft.exampleZh = '跑得快';
  draft.source = 'ep2 00:02:00';

  addDraftExample(draft);
  assert.equal(draft.examples.length, 2);
  assert.equal(draft.examples[0].zh, '跑得快');
  assert.deepEqual(draft.examples[1], { jp: '', zh: '', source: '' });
  assert.equal(draft.activeExampleIdx, 1);
  assert.equal(draft.exampleJp, '');
  assert.equal(draft.exampleZh, '');
  assert.equal(draft.source, '');
});

test('P1-4: cue 模式下修改 exampleZh 后 draftToCard() 保存新译文且保留 cue_start/cue_end', () => {
  const draft = emptyDraft();
  draft.term = '飲む';
  toggleCueExample(draft, true, {
    jp: '水を飲む',
    zh: '喝水',
    source: 'ep3 00:03:00',
    cue_start: 180.5,
    cue_end: 183.2,
    seen_at: 1700000000,
  });

  draft.exampleZh = '喝冰水';
  syncActiveExample(draft);
  const card = draftToCard(draft);
  assert.equal(card.examples?.length, 1);
  assert.equal(card.examples?.[0].jp, '水を飲む');
  assert.equal(card.examples?.[0].zh, '喝冰水');
  assert.equal(card.examples?.[0].cue_start, 180.5);
  assert.equal(card.examples?.[0].cue_end, 183.2);
});

test('P1-4: cue 模式下取消勾选参考例句后 draftToCard() 无例句输出', () => {
  const draft = emptyDraft();
  draft.term = '飲む';
  toggleCueExample(draft, true, {
    jp: '水を飲む',
    zh: '喝水',
    source: 'ep3 00:03:00',
    cue_start: 180.5,
    cue_end: 183.2,
  });

  toggleCueExample(draft, false);
  const card = draftToCard(draft);
  assert.deepEqual(card.examples ?? [], []);
});
