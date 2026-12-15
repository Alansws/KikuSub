import assert from 'node:assert/strict';
import test from 'node:test';

import {
  clozeParts,
  highlightTermParts,
  resolveQuestionType,
} from '../renderer/src/lib/lexiconQuestion.ts';

test('highlightTermParts 切出目标词并保留原文', () => {
  const parts = highlightTermParts('もう我慢できない、本当に', '我慢できない');
  assert.equal(parts.map((part) => part.text).join(''), 'もう我慢できない、本当に');
  assert.deepEqual(parts.filter((part) => part.hit).map((part) => part.text), ['我慢できない']);
});

test('highlightTermParts 折叠假名与空白差异', () => {
  const parts = highlightTermParts('キンキンしてる', 'きんきん');
  assert.ok(parts.some((part) => part.hit));
});

test('clozeParts 把目标词换成空白', () => {
  const parts = clozeParts('耳元で囁く', '耳元で');
  assert.equal(parts[0].text, '____');
  assert.equal(parts.map((part) => part.text).join(''), '____囁く');
});

test('resolveQuestionType 无例句 / 无释义时回落认读', () => {
  assert.equal(resolveQuestionType('cloze', { term: 'a', examples: [] }), 'recognize');
  assert.equal(resolveQuestionType('recall', { term: 'a', meaning: '' }), 'recognize');
  assert.equal(resolveQuestionType('listening', { term: 'a' }, false), 'recognize');
  assert.equal(resolveQuestionType('cloze', { term: 'まだ', examples: [{ jp: 'まだね' }] }), 'cloze');
});
