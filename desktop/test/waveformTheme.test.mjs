/**
 * 波形画布主题令牌缓存 + 单帧绘制合并（2026-12-13 Q3-S2）。
 *
 * 锁死四件事：
 *   1. 同主题连续 60 帧绘制只解析一次 CSS 令牌（第 2–60 帧 0 次 `getComputedStyle`、0 次 DOM 写入）；
 *   2. 切换明暗（`theme`）或色板（`palette`）立即失效并重新解析新颜色；
 *   3. `oklch(...)` / `color-mix(...)` / `color(srgb ...)` 探测与归一化正确；
 *   4. `createFrameScheduler` 把同帧内多次触发合并成一次 rAF，且 `cancel()` 能彻底取消挂起帧。
 */

import assert from 'node:assert/strict';
import test from 'node:test';

import {
  createFrameScheduler,
  createWaveformThemeCache,
  normalizeResolvedColor,
} from '../renderer/src/lib/waveformTheme.ts';

function fakeEnv(init = { theme: 'light', palette: 'cobalt' }) {
  const dataset = { ...init };
  let computedCalls = 0;
  let probeWrites = 0;
  let probeCreated = 0;

  const palettes = {
    'light|cobalt': {
      '--separator-soft': 'color-mix(in srgb, #000 6%, transparent)',
      '--separator': 'color-mix(in srgb, #000 10%, transparent)',
      '--wave': 'oklch(0.6 0.04 250)',
      '--accent': 'oklch(0.5 0.14 250)',
      '--accent-ui': 'var(--accent)',
      '--wave-played': 'var(--accent)',
      '--ink-3': '#98989d',
      '--cue-lane': 'rgba(0,0,0,.055)',
      '--cue-wash': 'color-mix(in srgb, var(--accent) 4%, transparent)',
      '--cue-block': 'color-mix(in srgb, var(--accent) 28%, transparent)',
      '--cue-block-hover': 'color-mix(in srgb, var(--accent) 46%, transparent)',
      '--cue-block-active': 'color-mix(in srgb, var(--accent) 82%, transparent)',
      '--cue-edge': 'color-mix(in srgb, var(--accent) 90%, transparent)',
    },
    'dark|cobalt': {
      '--separator-soft': 'color-mix(in srgb, #fff 8%, transparent)',
      '--separator': 'color-mix(in srgb, #fff 14%, transparent)',
      '--wave': 'oklch(0.45 0.03 250)',
      '--accent': 'oklch(0.7 0.14 250)',
      '--accent-ui': 'var(--accent)',
      '--wave-played': 'var(--accent)',
      '--ink-3': '#8e8e93',
      '--cue-lane': 'rgba(255,255,255,.06)',
      '--cue-wash': 'color-mix(in srgb, var(--accent) 6%, transparent)',
      '--cue-block': 'color-mix(in srgb, var(--accent) 32%, transparent)',
      '--cue-block-hover': 'color-mix(in srgb, var(--accent) 52%, transparent)',
      '--cue-block-active': 'color-mix(in srgb, var(--accent) 88%, transparent)',
      '--cue-edge': 'color-mix(in srgb, var(--accent) 95%, transparent)',
    },
    'dark|rose-pine': {
      '--accent': 'oklch(0.72 0.12 10)',
    },
  };

  let probe = null;
  const doc = {
    documentElement: { dataset },
    body: { appendChild() {} },
    createElement() {
      probeCreated += 1;
      let colorVal = '';
      probe = {
        style: {
          display: '',
          get color() {
            return colorVal;
          },
          set color(v) {
            colorVal = v;
            probeWrites += 1;
          },
        },
        setAttribute() {},
      };
      return probe;
    },
  };

  const getStyle = (el) => {
    computedCalls += 1;
    if (el === probe) {
      return {
        getPropertyValue: () => '',
        color: `resolved(${probe.style.color})`,
      };
    }
    const key = `${dataset.theme}|${dataset.palette}`;
    const map = palettes[key] ?? {};
    return {
      getPropertyValue: (name) => map[name] ?? '',
    };
  };

  return {
    doc,
    dataset,
    getStyle,
    stats: () => ({ computedCalls, probeWrites, probeCreated }),
  };
}

test('连续 60 帧同主题：只在第 1 帧解析 CSS 令牌，第 2–60 帧零 getComputedStyle / 零 DOM 写入', () => {
  const env = fakeEnv({ theme: 'light', palette: 'cobalt' });
  const cache = createWaveformThemeCache({ doc: env.doc, getStyle: env.getStyle });

  const first = cache.get();
  const afterFrame1 = env.stats();
  assert.ok(afterFrame1.computedCalls > 0, '首帧必须读一次主题令牌');
  assert.equal(afterFrame1.probeCreated, 1, '探测节点只建一次');

  for (let i = 1; i < 60; i += 1) {
    const next = cache.get();
    assert.strictEqual(next, first, '同主题命中应返回同一缓存对象');
  }
  const afterFrame60 = env.stats();
  assert.equal(
    afterFrame60.computedCalls,
    afterFrame1.computedCalls,
    '第 2–60 帧不许再调一次 getComputedStyle',
  );
  assert.equal(
    afterFrame60.probeWrites,
    afterFrame1.probeWrites,
    '第 2–60 帧不许再写探测节点样式',
  );
});

test('切换 theme 或 palette 立即重新解析，之后再次缓存', () => {
  const env = fakeEnv({ theme: 'light', palette: 'cobalt' });
  const cache = createWaveformThemeCache({ doc: env.doc, getStyle: env.getStyle });

  const light = cache.get();
  const s1 = env.stats().computedCalls;

  env.dataset.theme = 'dark';
  const dark = cache.get();
  const s2 = env.stats().computedCalls;
  assert.notStrictEqual(dark, light);
  assert.notEqual(dark.accent, light.accent);
  assert.ok(s2 > s1, '切换明暗必须重新读取');

  cache.get();
  assert.equal(env.stats().computedCalls, s2, '暗色二次读取命中缓存');

  env.dataset.palette = 'rose-pine';
  const rose = cache.get();
  assert.notEqual(rose.accent, dark.accent);
});

test('normalizeResolvedColor：将 color(srgb r g b / a) 转成 Canvas 2d 兼容的 rgba()', () => {
  assert.equal(normalizeResolvedColor('color(srgb 1 0.5 0 / 0.25)'), 'rgba(255, 128, 0, 0.25)');
  assert.equal(normalizeResolvedColor('color(srgb 0 0 1)'), 'rgba(0, 0, 255, 1)');
  assert.equal(normalizeResolvedColor('rgb(10, 20, 30)'), 'rgb(10, 20, 30)');
});

test('createFrameScheduler：同帧多次 schedule 合并成 1 次执行，cancel 彻底取消', () => {
  const queue = new Map();
  let nextId = 1;
  let runs = 0;
  const sched = createFrameScheduler(
    () => {
      runs += 1;
    },
    {
      request: (cb) => {
        const id = nextId++;
        queue.set(id, cb);
        return id;
      },
      cancel: (id) => {
        queue.delete(id);
      },
    },
  );

  sched.schedule();
  sched.schedule();
  sched.schedule();
  assert.equal(queue.size, 1, '同帧只排一次 rAF');
  assert.equal(sched.pending, true);

  for (const [id, cb] of [...queue.entries()]) {
    queue.delete(id);
    cb(0);
  }
  assert.equal(runs, 1);
  assert.equal(sched.pending, false);

  sched.schedule();
  sched.cancel();
  assert.equal(queue.size, 0);
  assert.equal(sched.pending, false);
});
