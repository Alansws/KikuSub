/**
 * Wave 1 · W1-1/W1-3/W1-4：导出字幕面板的纯逻辑锁定。
 *
 * 这些都是「编译通过看不出、点下去才知道」的状态 Bug：
 *   - 默认值跟随 vs 用户手动切换的回弹；
 *   - `keepAbsolute` 时 clipStart/clipEnd 恒传（否则服务端导出全片）；
 *   - 按章拆分时逐章请求体的形状。
 */

import assert from 'node:assert/strict';
import test from 'node:test';

import {
  initSubtitleDefaults,
  reconcileSubtitleDefaults,
  subtitleDefaultsPatch,
  subtitleClipRequest,
  subtitleSplitRequests,
  trackLabel,
} from '../renderer/src/lib/exportSubtitleState.ts';

test('默认值联动：外部 track 真正变化时跟随一次', () => {
  const seen = initSubtitleDefaults({ track: 'source', lang: 'zh-Hans' });
  const next = reconcileSubtitleDefaults(
    { track: 'source', lang: 'zh-Hans' },
    { track: 'target', lang: 'zh-Hans' },
    seen,
  );
  assert.equal(next.track, 'target');
  assert.equal(next.lang, 'zh-Hans');
  assert.deepEqual(next.seen, { track: 'target', lang: 'zh-Hans' });
});

test('默认值联动：用户点击切到 source 后不被弹回（旧 $effect 根因）', () => {
  const seen = { track: 'target', lang: 'zh-Hans' }; // 默认值仍是 target
  const next = reconcileSubtitleDefaults(
    { track: 'source', lang: 'zh-Hans' }, // 用户手动点了「原文」
    { track: 'target', lang: 'zh-Hans' },
    seen,
  );
  assert.equal(next.track, 'source', '用户选择不能被默认值弹回');
  assert.deepEqual(next.seen, { track: 'target', lang: 'zh-Hans' });
});

test('默认值联动：用户点双语 / 译文都不被弹回；再切默认值才跟随', () => {
  let seen = initSubtitleDefaults({ track: 'source', lang: '' });
  const user = { track: 'both', lang: 'zh-Hans' };
  const first = reconcileSubtitleDefaults(user, { track: 'source', lang: '' }, seen);
  assert.equal(first.track, 'both');
  assert.equal(first.lang, 'zh-Hans');
  seen = first.seen;
  // 默认值从 source 变成 target（成片轨切换）→ 跟随一次
  const second = reconcileSubtitleDefaults(
    { track: first.track, lang: first.lang },
    { track: 'target', lang: 'zh-Hans' },
    seen,
  );
  assert.equal(second.track, 'target');
});

test('默认值联动：空 lang 不覆盖用户选择；非空变化才跟随', () => {
  const seen = initSubtitleDefaults({ track: 'source', lang: '' });
  const keep = reconcileSubtitleDefaults(
    { track: 'source', lang: 'zh-Hans' },
    { track: 'source', lang: '' },
    seen,
  );
  assert.equal(keep.lang, 'zh-Hans');
  const follow = reconcileSubtitleDefaults(
    { track: 'source', lang: 'zh-Hans' },
    { track: 'source', lang: 'en' },
    seen,
  );
  assert.equal(follow.lang, 'en');
});

test('区间请求：scoped + 归零必须传 clipStart/clipEnd（否则导出全片）', () => {
  const req = subtitleClipRequest({
    scoped: true,
    start: 10,
    end: 20,
    label: '章节二',
    keepAbsolute: false,
  });
  assert.deepEqual(req, {
    clipStart: 10,
    clipEnd: 20,
    clipLabel: '章节二',
    keepAbsolute: false,
  });
});

test('区间请求：保持原片时间轴时仍传区间，只是 keepAbsolute=true', () => {
  const req = subtitleClipRequest({
    scoped: true,
    start: 10,
    end: 20,
    label: '章节二',
    keepAbsolute: true,
  });
  assert.deepEqual(req, {
    clipStart: 10,
    clipEnd: 20,
    clipLabel: '章节二',
    keepAbsolute: true,
  });
});

test('区间请求：非 scoped 时归零为 0/0、丢掉 label 与 segments', () => {
  const req = subtitleClipRequest({
    scoped: false,
    start: 10,
    end: 20,
    label: '章节二',
    keepAbsolute: true,
    segments: [{ start: 0, end: 5 }],
  });
  assert.deepEqual(req, {
    clipStart: 0,
    clipEnd: 0,
    clipLabel: '',
    keepAbsolute: false,
  });
});

test('区间请求：scoped 多段时透传 segments 给后端', () => {
  const segments = [
    { start: 0, end: 7, label: '一', chapterId: 'c1' },
    { start: 14, end: 20, label: '三', chapterId: 'c3' },
  ];
  const req = subtitleClipRequest({
    scoped: true,
    start: 0,
    end: 20,
    label: '两章',
    keepAbsolute: false,
    segments,
  });
  assert.deepEqual(req.segments, segments);
});

test('按章拆分：未开启 / 单章退回单次请求，行为不变', () => {
  const base = { clipStart: 0, clipEnd: 20, clipLabel: '两章', keepAbsolute: false };
  const segments = [
    { start: 0, end: 7, label: '一' },
    { start: 14, end: 20, label: '三' },
  ];
  assert.deepEqual(subtitleSplitRequests(segments, false, base), [base]);
  assert.deepEqual(subtitleSplitRequests([segments[0]], true, base), [base]);
  assert.deepEqual(subtitleSplitRequests(undefined, true, base), [base]);
});

test('按章拆分：多章时逐章各出一份请求且各自归零', () => {
  const base = { clipStart: 0, clipEnd: 20, clipLabel: '两章', keepAbsolute: true };
  const segments = [
    { start: 0, end: 7, label: '一' },
    { start: 14, end: 20, label: '' },
  ];
  const reqs = subtitleSplitRequests(segments, true, base);
  assert.equal(reqs.length, 2);
  assert.deepEqual(reqs[0], {
    clipStart: 0,
    clipEnd: 7,
    clipLabel: '一',
    keepAbsolute: false,
  });
  assert.deepEqual(reqs[1], {
    clipStart: 14,
    clipEnd: 20,
    clipLabel: '',
    keepAbsolute: false,
  });
});

test('轨道中文标签：原文 / 译文 / 双语', () => {
  assert.equal(trackLabel('source'), '原文');
  assert.equal(trackLabel('target'), '译文');
  assert.equal(trackLabel('both'), '双语');
});

/**
 * 2026-12-12（内存生命周期 P2）：`syncSubtitleDefaults` 曾经**无条件**写回三个字段，
 * 而 `seen` 每次都是新对象——调用方的 `$effect` 读的正是这三个字段，于是
 * 「写 → 自己醒 → 再写」无限自激（`effect_update_depth_exceeded`，现场 170% CPU）。
 * 判重必须在纯函数里，且第二次调用必须返回空 patch。
 */
test('默认值联动写回是幂等的：第二次调用不再产生任何写入', () => {
  const defaults = { track: 'target', lang: 'zh-Hans' };
  const first = subtitleDefaultsPatch(
    { track: 'source', lang: '' },
    defaults,
    { track: 'source', lang: '' },
  );
  assert.deepEqual(first, {
    track: 'target',
    lang: 'zh-Hans',
    seen: { track: 'target', lang: 'zh-Hans' },
  });

  // 把 patch 应用上去，再跑一次：必须什么都不写（否则 $effect 永远停不下来）。
  const local = {
    track: first.track ?? 'source',
    lang: first.lang ?? '',
  };
  const second = subtitleDefaultsPatch(local, defaults, first.seen);
  assert.deepEqual(second, {}, '第二次必须返回空 patch，这是死循环的终止条件');
});

test('默认值联动写回：用户手动切换时 patch 为空（不回弹、也不写）', () => {
  const patch = subtitleDefaultsPatch(
    { track: 'source', lang: 'zh-Hans' },
    { track: 'target', lang: 'zh-Hans' },
    { track: 'target', lang: 'zh-Hans' },
  );
  assert.deepEqual(patch, {}, '默认值没变就不该写任何东西');
});
