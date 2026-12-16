/**
 * 双端契约：`desktop/main/files.cjs` 与 `core/storage.py` 读同一份黄金夹具。
 *
 * 夹具：`tests/fixtures/fragment_cleanup_cases.json`
 */

'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const test = require('node:test');

const {
  isFragmentSubtitle,
  mediaStemOf,
  isSupersededFragment,
} = require('../main/files.cjs');

const FIXTURES = path.join(__dirname, '..', '..', 'tests', 'fixtures', 'fragment_cleanup_cases.json');
const CASES = JSON.parse(fs.readFileSync(FIXTURES, 'utf8'));

for (const item of CASES.fragment_names) {
  test(`isFragmentSubtitle(${item.name}) === ${item.expected}`, () => {
    assert.equal(isFragmentSubtitle(item.name), item.expected);
  });
}

for (const item of CASES.media_stems) {
  test(`mediaStemOf(${item.name}, ${item.kind}) === ${JSON.stringify(item.expected)}`, () => {
    assert.equal(mediaStemOf(item.name, item.kind), item.expected);
  });
}

for (const sc of CASES.superseded_scenarios) {
  test(`isSupersededFragment(${sc.id}) === ${sc.expected}`, () => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'kikusub-frag-parity-'));
    try {
      fs.writeFileSync(path.join(dir, sc.fragment), '1\n00:00:00,000 --> 00:00:01,000\nfrag\n', 'utf8');
      const bomSet = new Set(sc.bom_files || []);
      for (const [fname, content] of Object.entries(sc.files)) {
        const raw = bomSet.has(fname) ? `\uFEFF${content}` : content;
        fs.writeFileSync(path.join(dir, fname), raw, 'utf8');
      }
      assert.equal(isSupersededFragment(dir, sc.stem), sc.expected);
    } finally {
      fs.rmSync(dir, { recursive: true, force: true });
    }
  });
}

test('超大(>10MB) workspace.json 保守处理且不阻塞', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'kikusub-frag-big-'));
  try {
    const bigWs = path.join(dir, 'ep99.big.workspace.json');
    const pad = ' '.repeat(10 * 1024 * 1024 + 1024);
    fs.writeFileSync(bigWs, `{"cues":[{"start":0,"end":1,"text":"ok"}],${pad}"v":1}`, 'utf8');
    assert.equal(isSupersededFragment(dir, 'ep99'), true);

    const bigEmpty = path.join(dir, 'ep98.big.workspace.json');
    fs.writeFileSync(bigEmpty, `{"cues":[],${pad}"v":1}`, 'utf8');
    assert.equal(isSupersededFragment(dir, 'ep98'), false);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('夹具样本数不能悄悄变少', () => {
  assert.ok(CASES.fragment_names.length >= 15);
  assert.ok(CASES.media_stems.length >= 8);
  assert.ok(CASES.superseded_scenarios.length >= 6);
});
