import assert from 'node:assert/strict';
import test from 'node:test';

import {
  DEFAULT_EXPORT_STYLE,
  readSavedExportStyle,
  resolveDefaultStyle,
  saveExportStyleLocal,
} from '../renderer/src/lib/exportStorage.ts';

/** 最小的 localStorage 替身（node 环境没有，自己造一份）。 */
function withLocalStorage(fn) {
  const store = new Map();
  const prev = globalThis.localStorage;
  globalThis.localStorage = {
    getItem: (key) => (store.has(key) ? store.get(key) : null),
    setItem: (key, value) => store.set(key, String(value)),
    removeItem: (key) => store.delete(key),
  };
  try {
    return fn(store);
  } finally {
    if (prev === undefined) delete globalThis.localStorage;
    else globalThis.localStorage = prev;
  }
}

test('没有本地样式时回默认并标记未保存', () => {
  withLocalStorage(() => {
    const { style, saved } = readSavedExportStyle();
    assert.equal(saved, false);
    assert.deepEqual(style, DEFAULT_EXPORT_STYLE);
  });
});

test('本地样式与默认值合并：旧版本缺字段也能读，不炸', () => {
  withLocalStorage((store) => {
    store.set('kikusub.exportStyle', JSON.stringify({ font: 'songti' }));
    const { style, saved } = readSavedExportStyle();
    assert.equal(saved, true);
    assert.equal(style.font, 'songti');
    // 其余字段补默认
    assert.equal(style.weight, DEFAULT_EXPORT_STYLE.weight);
    assert.equal(style.margin, DEFAULT_EXPORT_STYLE.margin);
  });
});

test('坏 JSON 一律回默认，不让导出页打不开', () => {
  withLocalStorage((store) => {
    store.set('kikusub.exportStyle', '{not json');
    const { style, saved } = readSavedExportStyle();
    assert.equal(saved, false);
    assert.deepEqual(style, DEFAULT_EXPORT_STYLE);
  });
});

test('保存样式时顺手清掉已废弃的预览文案键', () => {
  withLocalStorage((store) => {
    store.set('kikusub.exportPreviewText', '旧文案');
    saveExportStyleLocal({ ...DEFAULT_EXPORT_STYLE, size: 1.2 });
    const raw = JSON.parse(store.get('kikusub.exportStyle'));
    assert.equal(raw.size, 1.2);
    assert.equal(store.has('kikusub.exportPreviewText'), false);
  });
});

test('resolveDefaultStyle 优先取 default.preset 命名的预设', () => {
  const styles = {
    presets: [
      { key: 'fansub', style: { ...DEFAULT_EXPORT_STYLE, font: 'pingfang' } },
      { key: 'movie', style: { ...DEFAULT_EXPORT_STYLE, font: 'songti' } },
    ],
    default: { ...DEFAULT_EXPORT_STYLE, preset: 'movie' },
  };
  assert.equal(resolveDefaultStyle(styles).font, 'songti');
});

test('resolveDefaultStyle 没有匹配预设时退回 default', () => {
  const styles = {
    presets: [{ key: 'fansub', style: { ...DEFAULT_EXPORT_STYLE, font: 'pingfang' } }],
    default: { ...DEFAULT_EXPORT_STYLE, preset: 'missing', font: 'heiti' },
  };
  assert.equal(resolveDefaultStyle(styles).font, 'heiti');
});

test('resolveDefaultStyle 两者都缺时返回 null（调用方据此不变更样式）', () => {
  assert.equal(resolveDefaultStyle(null), null);
  assert.equal(resolveDefaultStyle({}), null);
  assert.equal(resolveDefaultStyle({ presets: [] }), null);
});

test('resolveDefaultStyle 返回副本：改它不会污染预设表', () => {
  const styles = {
    presets: [{ key: 'fansub', style: { ...DEFAULT_EXPORT_STYLE } }],
    default: { ...DEFAULT_EXPORT_STYLE, preset: 'fansub' },
  };
  const resolved = resolveDefaultStyle(styles);
  resolved.size = 1.6;
  assert.equal(styles.presets[0].style.size, DEFAULT_EXPORT_STYLE.size);
});
