import assert from 'node:assert/strict';
import test from 'node:test';

import {
  DEFAULT_EXTERNAL_COPY_CONTEXT_CUES,
  MAX_EXTERNAL_COPY_CONTEXT_CUES,
  MIN_EXTERNAL_COPY_CONTEXT_CUES,
  buildExternalInferencePrompt,
  clampExternalCopyContext,
} from '../renderer/src/lib/arbitrationExternalCopy.ts';

function makeCues(count) {
  return Array.from({ length: count }, (_, i) => ({
    start: i * 2,
    end: i * 2 + 1.5,
    text: `台詞${i + 1}`,
  }));
}

test('clampExternalCopyContext 覆盖默认值与 [0, 30] 边界', () => {
  assert.equal(DEFAULT_EXTERNAL_COPY_CONTEXT_CUES, 10);
  assert.equal(MIN_EXTERNAL_COPY_CONTEXT_CUES, 0);
  assert.equal(MAX_EXTERNAL_COPY_CONTEXT_CUES, 30);

  assert.equal(clampExternalCopyContext(undefined), 10);
  assert.equal(clampExternalCopyContext(NaN), 10);
  assert.equal(clampExternalCopyContext(-5), 0);
  assert.equal(clampExternalCopyContext(0), 0);
  assert.equal(clampExternalCopyContext(12.6), 13);
  assert.equal(clampExternalCopyContext(99), 30);
});

test('buildExternalInferencePrompt 默认取上下各 10 句并按时间排序跳过空句', () => {
  // 故意打乱数组顺序并混入空句
  const cues = [
    { start: 20, end: 21, text: '后句1' },
    { start: 0, end: 1, text: '前句1' },
    { start: 10, end: 11, text: '当前句A' },
    { start: 22, end: 23, text: '   ' },
    { start: 24, end: 25, text: '后句2' },
    { start: 2, end: 3, text: '前句2' },
  ];
  const prompt = buildExternalInferencePrompt({
    cues,
    index: 2, // 当前句A (start=10)
    textA: '当前句A',
    textB: '当前句B',
    hint: '听起来像 konnani',
    lang: 'ja',
  });

  assert.match(prompt, /【上文（前 2 句原文）】\n前句1\n前句2/);
  assert.match(prompt, />>>【待推测的当前句】<<<\n当前识别（A 版）：当前句A\n另一引擎（B 版）：当前句B/);
  assert.match(prompt, /【下文（后 2 句原文）】\n后句1\n后句2/);
  assert.match(prompt, /【我的线索 \/ 补充说明】\n听起来像 konnani/);
  // 不包含时间码
  assert.equal(prompt.includes('-->'), false);
});

test('buildExternalInferencePrompt 截断到指定半径并处理首尾句与空 A/B', () => {
  const cues = makeCues(25);
  // 首句：无上文，下文最多 10 句；A/B 均为空，无线索
  const firstPrompt = buildExternalInferencePrompt({
    cues,
    index: 0,
    textA: '',
    textB: '',
    hint: '',
  });
  assert.match(firstPrompt, /【上文（前 0 句原文）】\n（无上文）/);
  assert.match(firstPrompt, />>>【待推测的当前句】<<<\n（空 \/ 未识别）/);
  assert.match(firstPrompt, /【下文（后 10 句原文）】\n台詞2[\s\S]*台詞11/);
  assert.equal(firstPrompt.includes('台詞12'), false);
  assert.match(firstPrompt, /（未填线索，请结合上下语境直接推测）/);

  // 尾句且 radius=0：上下均不附带
  const lastZero = buildExternalInferencePrompt({
    cues,
    index: 24,
    contextRadius: 0,
    textA: '台詞25',
  });
  assert.match(lastZero, /【上文（前 0 句原文）】\n（无上文）/);
  assert.match(lastZero, /【下文（后 0 句原文）】\n（无下文）/);
});
