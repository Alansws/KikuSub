import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { get } from 'svelte/store';
import { createVirtualizer } from '@tanstack/svelte-virtual';

const VLIST_PATH = path.resolve(
  import.meta.dirname,
  '../renderer/src/components/ui/VirtualList.svelte',
);

test('VirtualList.svelte: 严禁在 $effect 或命令式回调中读取响应式 $virtualizer（防 Svelte 5 死循环）', () => {
  const src = fs.readFileSync(VLIST_PATH, 'utf8');
  const scriptMatch = src.match(/<script[\s\S]*?>([\s\S]*?)<\/script>/);
  assert.ok(scriptMatch, 'VirtualList.svelte 应包含 <script>');
  const script = scriptMatch[1];

  assert.equal(
    script.includes('$virtualizer'),
    false,
    'script 块内禁止读取 $virtualizer，必须全部使用 get(virtualizer) 避免 setOptions() 触发无限递归',
  );
  assert.ok(script.includes('untrack('), 'setOptions 必须包裹在 untrack() 中');
  assert.ok(script.includes('get(virtualizer)'), '命令式调用必须使用 get(virtualizer)');
});

test('VirtualList 底层 virtualizer: 200 行滚动到 scrollTop=4000 正常渲染中后段行且无递归', () => {
  let scrollTop = 0;
  /** @type {Set<() => void>} */
  const listeners = new Set();
  const fakeEl = /** @type {HTMLDivElement} */ (
    /** @type {unknown} */ ({
      clientHeight: 400,
      scrollHeight: 8000,
      get scrollTop() {
        return scrollTop;
      },
      set scrollTop(v) {
        scrollTop = v;
        for (const fn of listeners) fn();
      },
      getBoundingClientRect() {
        return { width: 800, height: 400, top: 0, left: 0, right: 800, bottom: 400 };
      },
      addEventListener(type, fn) {
        if (type === 'scroll') listeners.add(fn);
      },
      removeEventListener(type, fn) {
        if (type === 'scroll') listeners.delete(fn);
      },
    })
  );

  const vStore = createVirtualizer({
    count: 200,
    getScrollElement: () => fakeEl,
    estimateSize: () => 40,
    overscan: 8,
    initialRect: { width: 800, height: 400 },
    observeElementRect: (_inst, cb) => {
      cb({ width: 800, height: 400 });
      return () => {};
    },
    observeElementOffset: (_inst, cb) => {
      const onScroll = () => cb(scrollTop, false);
      listeners.add(onScroll);
      cb(scrollTop, false);
      return () => listeners.delete(onScroll);
    },
  });

  const cleanup = get(vStore)._didMount();
  get(vStore)._willUpdate();

  // 模拟滚动到中后段 4000px
  scrollTop = 4000;
  for (const fn of listeners) fn();

  const vItems = get(vStore).getVirtualItems();
  assert.ok(vItems.length > 0, '滚动到 4000px 后应有可见行');
  const indices = vItems.map((it) => it.index);
  assert.ok(
    indices.some((idx) => idx >= 95 && idx <= 115),
    `应渲染第 100 行附近，实际区间: ${indices[0]}..${indices[indices.length - 1]}`,
  );
  cleanup?.();
});
