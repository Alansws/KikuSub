import assert from 'node:assert/strict';
import test from 'node:test';

import {
  isInsideInspector,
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

// --------------------------------------------------------------------------- 2026-12-14 检查器内防误删

test('isInsideInspector：检查器内部元素为真，左侧画布 / body / 空值均假', () => {
  // 用一个最小 Element 模拟 closest：命中 '.inspector' 或 '[data-inspector]'
  class FakeElement {
    constructor(inside) {
      this.inside = inside;
    }
    closest(selector) {
      return this.inside && selector.includes('inspector') ? {} : null;
    }
  }
  const original = globalThis.Element;
  globalThis.Element = FakeElement;
  try {
    const inside = new FakeElement(true);
    const outside = new FakeElement(false);
    assert.equal(isInsideInspector(inside), true);
    assert.equal(isInsideInspector(outside), false);
    assert.equal(isInsideInspector(null), false);
    // 非 Element 的事件目标（window / document）不算在检查器里
    assert.equal(isInsideInspector({ tagName: 'BODY' }), false);
  } finally {
    if (original === undefined) delete globalThis.Element;
    else globalThis.Element = original;
  }
});

test('isInsideInspector：没有 DOM（node 环境）时返回 false 不抛错', () => {
  assert.equal(isInsideInspector({}), false);
  assert.equal(isInsideInspector(undefined), false);
});
