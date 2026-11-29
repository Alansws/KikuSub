import assert from 'node:assert/strict';
import test from 'node:test';
import {
  moveMediaTrackPref,
  readMediaTrackPref,
  resolveRestoredTrack,
  writeMediaTrackPref,
} from '../renderer/src/lib/mediaTrackPrefs.ts';
import {
  MAX_RECENTS,
  formatRecentProgress,
  migrateLocalMediaState,
  recentAssetSpecs,
  recentBookmarkSummary,
  relinkRecentEntries,
} from '../renderer/src/lib/recentProjects.ts';

function mockStorage() {
  const store = new Map();
  globalThis.localStorage = {
    getItem: (k) => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => {
      store.set(k, String(v));
    },
    removeItem: (k) => {
      store.delete(k);
    },
    clear: () => store.clear(),
  };
  return store;
}

test('resolveRestoredTrack defaults to bilingual when translations exist and no explicit pref saved', () => {
  const res = resolveRestoredTrack(null, ['zh-Hans', 'en'], 'zh-Hans');
  assert.deepEqual(res, { track: 'both', lang: 'zh-Hans' });
});

test('resolveRestoredTrack respects explicit source-only preference per media', () => {
  mockStorage();
  writeMediaTrackPref('/tmp/a.mp4', { track: 'source', lang: 'zh-Hans' });
  const saved = readMediaTrackPref('/tmp/a.mp4');
  const res = resolveRestoredTrack(saved, ['zh-Hans'], 'zh-Hans');
  assert.deepEqual(res, { track: 'source', lang: 'zh-Hans' });
});

test('moveMediaTrackPref and migrateLocalMediaState move all keyed prefs on relink', () => {
  mockStorage();
  writeMediaTrackPref('/tmp/old.mp4', { track: 'both', lang: 'zh-Hans' });
  localStorage.setItem('kikusub.reviewViewports', JSON.stringify({ '/tmp/old.mp4': { zoom: 4 } }));
  localStorage.setItem('kikusub.lastMedia', '/tmp/old.mp4');

  migrateLocalMediaState('/tmp/old.mp4', '/tmp/new.mp4');
  assert.equal(readMediaTrackPref('/tmp/old.mp4'), null);
  assert.deepEqual(readMediaTrackPref('/tmp/new.mp4'), { track: 'both', lang: 'zh-Hans' });
  assert.equal(localStorage.getItem('kikusub.lastMedia'), '/tmp/new.mp4');
  assert.deepEqual(JSON.parse(localStorage.getItem('kikusub.reviewViewports') || '{}'), {
    '/tmp/new.mp4': { zoom: 4 },
  });

  writeMediaTrackPref('/tmp/x.mp4', { track: 'target', lang: 'en' });
  moveMediaTrackPref('/tmp/x.mp4', '/tmp/y.mp4');
  assert.deepEqual(readMediaTrackPref('/tmp/y.mp4'), { track: 'target', lang: 'en' });
});

test('formatRecentProgress formats counts, translation, alt, chapters and missing state', () => {
  const label = formatRecentProgress(
    {
      exists: true,
      draft_count: 120,
      draft_saved_at: 1000,
      translation_langs: ['zh-Hans'],
      alt_exists: true,
      chapter_count: 3,
    },
    '断点 #42',
  );
  assert.equal(label, '120 条 · 含译文 · 双引擎 · 3 章节 · 断点 #42');

  const missing = formatRecentProgress({
    exists: false,
    draft_count: 8,
    draft_saved_at: 1000,
    translation_langs: [],
    alt_exists: false,
    chapter_count: 0,
  });
  assert.equal(missing, '文件已移动 · 8 条');
});

test('relinkRecentEntries replaces old path and respects MAX_RECENTS=20', () => {
  const list = [
    { path: '/tmp/old.mp4', name: 'old.mp4', size: 100, duration: 10, at: 1 },
    { path: '/tmp/other.mp4', name: 'other.mp4', size: 200, duration: 20, at: 2 },
  ];
  const updated = relinkRecentEntries(list, '/tmp/old.mp4', '/tmp/moved/new.mp4');
  assert.equal(updated.length, 2);
  assert.equal(updated[0].path, '/tmp/moved/new.mp4');
  assert.equal(updated[0].name, 'new.mp4');
  assert.equal(MAX_RECENTS, 20);
});

test('recentAssetSpecs and recentBookmarkSummary separate neutral metadata from resume badge', () => {
  const specs = recentAssetSpecs({
    exists: false,
    draft_count: 1954,
    draft_saved_at: 1000,
    translation_langs: ['zh-Hans'],
    alt_exists: true,
    chapter_count: 8,
  });
  assert.deepEqual(specs, ['1954 条', '译文', '双引擎', '8 章节']);

  const bm = recentBookmarkSummary({ cue_index: 1654, time: 9796.91 }, 1954);
  assert.equal(bm?.label, '第 1655 句');
  assert.equal(bm?.time, '2:43:16');
  assert.ok(bm && bm.progress !== null && Math.abs(bm.progress - 1655 / 1954) < 1e-4);
  assert.equal(bm?.title, '上次校对到第 1655 / 1954 句 · 2:43:16');

  assert.equal(recentBookmarkSummary(null, 100), null);
});
