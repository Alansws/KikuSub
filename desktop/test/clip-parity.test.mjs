/**
 * S8 双端契约：`lib/clipRange.ts` 与 `core/clip_range.py` 读同一份夹具。
 *
 * 为什么值得一条测试：片段的常量（`MIN_EDGE_OVERLAP_S` / `MIN_CLIP_S`）与文件名
 * 清洗规则两侧各写一份。漂移不会抛异常，只会让界面预览的「导出为 xxx.mp4」
 * 和真正落盘的文件名 / 选中条数不一致——用户以为导的是 12 条，实际 11 条。
 *
 * 夹具：`tests/fixtures/clip_cases.json`（Python 侧 `tests/test_clip_parity.py` 读同一份）。
 */

import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

import {
  MIN_CLIP_S,
  MIN_EDGE_OVERLAP_S,
  clockLabel,
  clipFileTag,
  clipSpan,
  safeClipLabel,
} from '../renderer/src/lib/clipRange.ts';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const CASES = JSON.parse(
  fs.readFileSync(path.join(HERE, '..', '..', 'tests', 'fixtures', 'clip_cases.json'), 'utf8'),
);

const cuesOf = (name) => (CASES.cue_sets[name] ?? []).map((c) => ({ ...c }));

test('常量与 core 一致', () => {
  assert.equal(MIN_EDGE_OVERLAP_S, 0.1);
  assert.equal(MIN_CLIP_S, 0.2);
});

for (const item of CASES.clock) {
  test(`clockLabel(${item.seconds}) === ${item.label}`, () => {
    assert.equal(clockLabel(item.seconds), item.label);
  });
}

for (const item of CASES.labels) {
  test(`safeClipLabel(${JSON.stringify(item.title)}) === ${JSON.stringify(item.safe)}`, () => {
    assert.equal(safeClipLabel(item.title), item.safe);
  });
}

for (const item of CASES.tags) {
  test(`clipFileTag(${item.start}-${item.end}, ${JSON.stringify(item.title)}) === ${item.tag}`, () => {
    const tag = clipFileTag({ start: item.start, end: item.end, label: item.title });
    assert.equal(tag, item.tag);
  });
}

for (const item of CASES.ranges) {
  test(`clipSpan(${item.cues}@${item.start}-${item.end}) 与 core 选中同一批`, () => {
    const span = clipSpan(cuesOf(item.cues), { start: item.start, end: item.end, label: '' });
    assert.equal(span.count, item.count, '选中条数');
    if (item.count) {
      assert.equal(span.from, item.indices[0] + 1, '首条（1 基）');
      assert.equal(span.to, item.indices[item.indices.length - 1] + 1, '末条（1 基）');
    } else {
      assert.equal(span.from, 0);
      assert.equal(span.to, 0);
    }
  });
}

test('夹具样本数不能悄悄变少', () => {
  assert.ok(CASES.clock.length >= 12);
  assert.ok(CASES.labels.length >= 10);
  assert.ok(CASES.tags.length >= 4);
  assert.ok(CASES.ranges.length >= 5);
});
