import assert from 'node:assert/strict';
import test from 'node:test';

const {
  CAPTION_PREFS_STORAGE_KEY,
  DEFAULT_CAPTION_PREFS,
  loadCaptionPrefs,
  saveCaptionPrefs,
} = await import('../renderer/src/lib/captionStylePrefs.ts');

function memStorage(initial = {}) {
  const map = new Map(Object.entries(initial));
  return {
    getItem: (k) => (map.has(k) ? map.get(k) : null),
    setItem: (k, v) => map.set(k, String(v)),
  };
}

test('loadCaptionPrefs：缺失存储或空键回退默认值', () => {
  assert.deepEqual(loadCaptionPrefs(null), DEFAULT_CAPTION_PREFS);
  assert.deepEqual(loadCaptionPrefs(memStorage()), DEFAULT_CAPTION_PREFS);
});

test('loadCaptionPrefs：非法 JSON 与未知 preset 静默回退', () => {
  assert.deepEqual(
    loadCaptionPrefs(memStorage({ [CAPTION_PREFS_STORAGE_KEY]: '{broken' })),
    DEFAULT_CAPTION_PREFS,
  );
  assert.deepEqual(
    loadCaptionPrefs(
      memStorage({
        [CAPTION_PREFS_STORAGE_KEY]: JSON.stringify({
          preset: 'unknown',
          wrap: true,
          lexiconHighlight: false,
        }),
      }),
    ),
    { preset: 'classic', wrap: true, lexiconHighlight: false },
  );
});

test('saveCaptionPrefs / loadCaptionPrefs：三档样式与开关往返一致', () => {
  const storage = memStorage();
  const next = { preset: 'outline', wrap: true, lexiconHighlight: false };
  saveCaptionPrefs(next, storage);
  assert.deepEqual(loadCaptionPrefs(storage), next);
});
