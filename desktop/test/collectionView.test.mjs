import assert from 'node:assert/strict';
import test from 'node:test';

import {
  defaultExpandedCollectionIds,
  filterCollections,
  filterLooseRecents,
  formatCollectionSummary,
  mergeProbePaths,
} from '../renderer/src/lib/collectionView.ts';

const SAMPLE_COLS = [
  {
    collection_id: 'col_1',
    name: 'RJ01589730',
    root_dir: '/tmp/RJ01589730',
    project_ids: ['prj_1', 'prj_2'],
    style_profile_id: 'pf_1',
    style_profile_name: 'RJ01589730',
    notes: '假台本在特典',
    created_at: 1,
    updated_at: 2,
    track_count: 2,
    transcribed_count: 1,
    translated_count: 1,
    total_cues: 42,
    glossary_count: 3,
    cover_media_path: '/tmp/RJ01589730/1.wav',
    members: [
      {
        project_id: 'prj_1',
        media_path: '/tmp/RJ01589730/1.wav',
        name: '1,トラック1.wav',
        exists: true,
        is_audio: true,
        mode: 'standard',
        cue_count: 42,
        translation_langs: ['zh-Hans'],
        translations: { 'zh-Hans': 42 },
        chapter_count: 0,
        saved_at: 2,
        is_current: false,
        running_job_kind: '',
        running_jobs: [],
      },
      {
        project_id: 'prj_2',
        media_path: '/tmp/RJ01589730/2.wav',
        name: '2,トラック2.wav',
        exists: true,
        is_audio: true,
        mode: 'standard',
        cue_count: 0,
        translation_langs: [],
        translations: {},
        chapter_count: 0,
        saved_at: 1,
        is_current: false,
        running_job_kind: '',
        running_jobs: [],
      },
    ],
  },
];

test('filterLooseRecents hides collection members (NFC-aware)', () => {
  const recents = [
    { path: '/tmp/RJ01589730/1.wav'.normalize('NFD'), name: '1.wav' },
    { path: '/tmp/loose.mp4', name: 'loose.mp4' },
  ];
  const loose = filterLooseRecents(recents, SAMPLE_COLS);
  assert.deepEqual(loose.map((x) => x.path), ['/tmp/loose.mp4']);
});

test('mergeProbePaths deduplicates recents and collection members', () => {
  const recents = [
    { path: '/tmp/RJ01589730/1.wav' },
    { path: '/tmp/loose.mp4' },
  ];
  assert.deepEqual(mergeProbePaths(recents, SAMPLE_COLS), [
    '/tmp/RJ01589730/1.wav',
    '/tmp/loose.mp4',
    '/tmp/RJ01589730/2.wav',
  ]);
});

test('filterCollections matches collection metadata and member names', () => {
  assert.equal(filterCollections(SAMPLE_COLS, 'トラック2').length, 1);
  assert.equal(filterCollections(SAMPLE_COLS, '不存在').length, 0);
});

test('defaultExpandedCollectionIds expands collection with current media', () => {
  assert.deepEqual(defaultExpandedCollectionIds(SAMPLE_COLS, '/tmp/RJ01589730/2.wav'), {
    col_1: true,
  });
  assert.deepEqual(defaultExpandedCollectionIds(SAMPLE_COLS, '/tmp/other.mp4'), {});
});

test('formatCollectionSummary formats progress cleanly', () => {
  assert.equal(
    formatCollectionSummary(SAMPLE_COLS[0]),
    '2 轨 · 1/2 已转写 · 1/2 已译',
  );
});
