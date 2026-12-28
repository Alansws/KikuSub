import assert from 'node:assert/strict';
import test from 'node:test';

import { cueMetaEqual, cuesEqual } from '../renderer/src/lib/workspaceSyncHelpers.ts';

test('cuesEqual 感知 id、起止时间与文本变化', () => {
  const base = [{ id: 'c1', start: 0, end: 1, text: 'hello' }];
  assert.equal(cuesEqual(base, [{ id: 'c1', start: 0, end: 1, text: 'hello' }]), true);
  assert.equal(cuesEqual(base, [{ id: 'c2', start: 0, end: 1, text: 'hello' }]), false);
  assert.equal(cuesEqual(base, [{ id: 'c1', start: 0.1, end: 1, text: 'hello' }]), false);
  assert.equal(cuesEqual(base, [{ id: 'c1', start: 0, end: 1, text: 'world' }]), false);
  assert.equal(cuesEqual([{ start: 0, end: 1, text: 'a' }], [{ id: '', start: 0, end: 1, text: 'a' }]), true);
});

test('cueMetaEqual 比对 uncertain / bookmark / reviewSource 并忽略 reviewSource.at', () => {
  const flag = {
    id: 'c1',
    start: 0,
    end: 1,
    text: 'hi',
    at: 100,
    note: 'n1',
    status: 'open',
    agent_note: 'a1',
    diff: { ja_before: 'x', ja_after: 'y' },
  };
  const bm = { time: 1.5, cue_index: 0, cue_start: 0, cue_end: 2, text: 'hi', at: 50 };
  const src = { kind: 'import', engine: 'whisper', name: 'a.srt', path: '/a.srt', job_id: '', at: 10 };
  const base = { uncertain: [flag], bookmark: bm, reviewSource: src };

  assert.equal(
    cueMetaEqual(base, {
      uncertain: [{ ...flag, diff: { ja_before: 'x', ja_after: 'y' } }],
      bookmark: { ...bm },
      reviewSource: { ...src, at: 999 },
    }),
    true,
  );
  assert.equal(
    cueMetaEqual(base, { ...base, uncertain: [{ ...flag, note: 'changed' }] }),
    false,
  );
  assert.equal(
    cueMetaEqual(base, { ...base, uncertain: [{ ...flag, status: 'resolved' }] }),
    false,
  );
  assert.equal(
    cueMetaEqual(base, { ...base, uncertain: [{ ...flag, agent_note: 'other' }] }),
    false,
  );
  assert.equal(
    cueMetaEqual(base, { ...base, uncertain: [{ ...flag, diff: { ja_before: 'x', ja_after: 'z' } }] }),
    false,
  );
  assert.equal(
    cueMetaEqual(base, { ...base, bookmark: { ...bm, time: 2.0 } }),
    false,
  );
  assert.equal(
    cueMetaEqual(base, { ...base, reviewSource: { ...src, kind: 'draft' } }),
    false,
  );
  assert.equal(
    cueMetaEqual(base, { ...base, reviewSource: { ...src, name: 'b.srt' } }),
    false,
  );
  assert.equal(
    cueMetaEqual(base, { ...base, reviewSource: { ...src, path: '/b.srt' } }),
    false,
  );
});
