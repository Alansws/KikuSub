import assert from 'node:assert/strict';
import test from 'node:test';
import { TAG_TONE_COUNT, tagToneIndex } from '../renderer/src/lib/tagTone.ts';

test('tagToneIndex: deterministic and normalized for whitespace/casing', () => {
  const base = tagToneIndex('敬语');
  assert.equal(tagToneIndex('敬语'), base);
  assert.equal(tagToneIndex('  敬语  '), base);

  const ascii = tagToneIndex('SLang');
  assert.equal(tagToneIndex('slang'), ascii);
  assert.equal(tagToneIndex('  slang\t'), ascii);
});

test('tagToneIndex: empty or whitespace-only string returns 0', () => {
  assert.equal(tagToneIndex(''), 0);
  assert.equal(tagToneIndex('   '), 0);
});

test('tagToneIndex: Japanese grammar tags stay in bounds and spread across >= 3 tones', () => {
  const sampleTags = ['敬语', '口语', '呼唤词', '惯用句', '拟声词', '方言', '自称', '感叹'];
  const tones = new Set();
  for (const tag of sampleTags) {
    const idx = tagToneIndex(tag);
    assert.ok(Number.isInteger(idx));
    assert.ok(idx >= 0 && idx < TAG_TONE_COUNT, `tone ${idx} out of [0, ${TAG_TONE_COUNT - 1}]`);
    tones.add(idx);
  }
  assert.ok(tones.size >= 3, `expected >= 3 distinct tones, got ${tones.size}`);
});
