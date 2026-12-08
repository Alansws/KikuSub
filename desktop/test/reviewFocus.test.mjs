import assert from 'node:assert/strict';
import test from 'node:test';

import {
  isTextEntryElement,
  shouldFlushOnCanvasPointer,
} from '../renderer/src/lib/reviewFocus.ts';

const el = (tagName, extra = {}) => ({ tagName, ...extra });

test('textarea 与内容可编辑区算文本输入', () => {
  assert.equal(isTextEntryElement(el('TEXTAREA')), true);
  assert.equal(isTextEntryElement(el('DIV', { isContentEditable: true })), true);
});

test('文本类 input 算，滑杆 / 复选 / 按钮不算', () => {
  for (const type of ['text', 'search', 'number', 'password', undefined]) {
    assert.equal(isTextEntryElement(el('INPUT', { type })), true, `input[type=${type}]`);
  }
  for (const type of ['range', 'checkbox', 'radio', 'button', 'submit', 'file', 'color']) {
    assert.equal(isTextEntryElement(el('INPUT', { type })), false, `input[type=${type}]`);
  }
});

test('按钮 / 画布 / 空白焦点都不算文本输入', () => {
  assert.equal(isTextEntryElement(el('BUTTON')), false);
  assert.equal(isTextEntryElement(el('CANVAS')), false);
  assert.equal(isTextEntryElement(el('BODY')), false);
  assert.equal(isTextEntryElement(null), false);
  assert.equal(isTextEntryElement(undefined), false);
});

test('只有焦点真的在文本框里时，画布上的指针才触发 flush + blur', () => {
  assert.equal(shouldFlushOnCanvasPointer(el('TEXTAREA')), true);
  assert.equal(shouldFlushOnCanvasPointer(el('INPUT', { type: 'text' })), true);
  assert.equal(shouldFlushOnCanvasPointer(el('INPUT', { type: 'range' })), false);
  assert.equal(shouldFlushOnCanvasPointer(el('BUTTON')), false);
  assert.equal(shouldFlushOnCanvasPointer(null), false);
});
