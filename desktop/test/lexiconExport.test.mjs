/**
 * 词库导出范围、HTML 体积估算与进度回导 JSON 校验单测（P5）。
 */
import assert from 'node:assert/strict';
import test from 'node:test';

import {
  HTML_SIZE_WARN_BYTES,
  collectFamilyIds,
  estimateHtmlPackageBytes,
  exportSavePlan,
  parseReviewSyncPayload,
  resolveExportCardIds,
} from '../renderer/src/lib/lexiconExport.ts';

const CARDS = [
  {
    id: 'root',
    term: 'まだ',
    romaji: 'mada',
    meaning: '还',
    reading: '',
    preferred_zh: '',
    wrong_forms: [],
    kind: 'chunk',
    tags: [],
    note: '',
    created_at: 1,
    updated_at: 1,
    hits: 0,
    examples: [{ jp: 'まだまだ', zh: '', source: 'FILM-A 00:01:00', audio_clip: 'lex_11111111_aaaaaa.ogg' }],
    next_review_at: 10,
    related_ids: ['rel'],
  },
  {
    id: 'child',
    term: 'まだまだ',
    romaji: 'madamada',
    meaning: '还早',
    reading: '',
    preferred_zh: '',
    wrong_forms: [],
    kind: 'chunk',
    tags: [],
    note: '',
    created_at: 2,
    updated_at: 2,
    hits: 0,
    parent_id: 'root',
    examples: [{ jp: 'まだまだ', zh: '', source: 'FILM-A 00:01:00', audio_clip: 'lex_11111111_aaaaaa.ogg' }],
    next_review_at: 9999999999,
  },
  {
    id: 'rel',
    term: 'まだかな',
    romaji: 'madakana',
    meaning: '还没好吗',
    reading: '',
    preferred_zh: '',
    wrong_forms: [],
    kind: 'chunk',
    tags: [],
    note: '',
    created_at: 3,
    updated_at: 3,
    hits: 0,
    examples: [{ jp: 'まだかな', zh: '', source: 'FILM-B 00:02:00', audio_clip: 'lex_22222222_bbbbbb.ogg' }],
    next_review_at: 0,
  },
];

test('resolveExportCardIds 覆盖全部 / 筛选 / 已选 / 到期 / 影片 / 词族六种范围', () => {
  assert.equal(
    resolveExportCardIds(CARDS, { scope: 'all', filteredIds: ['root'], selectedIds: ['child'] }),
    null,
  );
  assert.deepEqual(
    resolveExportCardIds(CARDS, { scope: 'filtered', filteredIds: ['root', 'rel'], selectedIds: [] }),
    ['root', 'rel'],
  );
  assert.deepEqual(
    resolveExportCardIds(CARDS, { scope: 'selected', filteredIds: [], selectedIds: ['child'] }),
    ['child'],
  );
  assert.deepEqual(
    resolveExportCardIds(CARDS, { scope: 'due', filteredIds: [], selectedIds: [], now: 500 }),
    ['root', 'rel'],
  );
  assert.deepEqual(
    resolveExportCardIds(CARDS, { scope: 'film', filteredIds: [], selectedIds: [], film: 'FILM-B' }),
    ['rel'],
  );
  assert.deepEqual(
    resolveExportCardIds(CARDS, { scope: 'family', filteredIds: [], selectedIds: [], familyId: 'root' }),
    ['root', 'child', 'rel'],
  );
});

test('collectFamilyIds 防环并去重', () => {
  const cyclic = [
    { ...CARDS[0], parent_id: 'child' },
    { ...CARDS[1], parent_id: 'root' },
  ];
  assert.deepEqual(collectFamilyIds(cyclic, 'root'), ['root', 'child']);
});

test('estimateHtmlPackageBytes 去重原声并在超 20MB 时触发提醒', () => {
  const withAudio = estimateHtmlPackageBytes(CARDS, true);
  const withoutAudio = estimateHtmlPackageBytes(CARDS, false);
  assert.equal(withAudio.audioClips, 2); // 同一 clip 去重
  assert.ok(withAudio.bytes > withoutAudio.bytes);
  assert.equal(withAudio.overWarnLimit, false);

  const huge = Array.from({ length: 950 }, (_, i) => ({
    ...CARDS[0],
    id: `c_${i}`,
    examples: [{ jp: 'x', zh: '', source: 'A', audio_clip: `lex_${String(i).padStart(8, '0')}_aaaaaa.ogg` }],
  }));
  const estHuge = estimateHtmlPackageBytes(huge, true);
  assert.ok(estHuge.bytes > HTML_SIZE_WARN_BYTES);
  assert.equal(estHuge.overWarnLimit, true);
  assert.equal(estimateHtmlPackageBytes(huge, false).overWarnLimit, false);
});

test('exportSavePlan 与 parseReviewSyncPayload 校验', () => {
  assert.equal(exportSavePlan('html').defaultName, 'lexicon-review.html');
  assert.equal(exportSavePlan('anki_tsv').filters[0].extensions[0], 'txt');

  assert.equal(parseReviewSyncPayload('not json').ok, false);
  assert.equal(parseReviewSyncPayload('{"kind":"other","records":[]}').ok, false);
  const ok = parseReviewSyncPayload(
    JSON.stringify({ kind: 'kikusub_review_sync', records: [{ id: 'a', mastery: 2 }] }),
  );
  assert.equal(ok.ok, true);
  if (ok.ok) assert.equal(ok.records.length, 1);
});
