import assert from 'node:assert/strict';
import test from 'node:test';

import {
  SELECT_AFTER_CUE_DRAG_KEY,
  readSelectAfterCueDrag,
  saveSelectAfterCueDrag,
} from '../renderer/src/lib/reviewDragPrefs.ts';

function memoryStorage(initial = {}) {
  const map = new Map(Object.entries(initial));
  return {
    getItem(key) {
      return map.has(key) ? map.get(key) : null;
    },
    setItem(key, value) {
      map.set(key, String(value));
    },
  };
}

test('reviewDragPrefs：默认开启，仅在存储为 "0" 时关闭', () => {
  assert.equal(readSelectAfterCueDrag(memoryStorage()), true);
  assert.equal(readSelectAfterCueDrag(memoryStorage({ [SELECT_AFTER_CUE_DRAG_KEY]: '1' })), true);
  assert.equal(readSelectAfterCueDrag(memoryStorage({ [SELECT_AFTER_CUE_DRAG_KEY]: '0' })), false);
});

test('reviewDragPrefs：保存与读取往返正确，异常存储兜底为 true', () => {
  const storage = memoryStorage();
  saveSelectAfterCueDrag(false, storage);
  assert.equal(readSelectAfterCueDrag(storage), false);
  saveSelectAfterCueDrag(true, storage);
  assert.equal(readSelectAfterCueDrag(storage), true);

  const broken = {
    getItem() {
      throw new Error('denied');
    },
    setItem() {
      throw new Error('quota');
    },
  };
  assert.equal(readSelectAfterCueDrag(broken), true);
  assert.doesNotThrow(() => saveSelectAfterCueDrag(false, broken));
});
