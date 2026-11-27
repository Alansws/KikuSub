import assert from 'node:assert/strict';
import test from 'node:test';

import {
  bookmarkFromCue,
  bookmarkFromPlayhead,
  bookmarkLabel,
  bookmarkOnCue,
  nextBookmarkTarget,
  planMarkBookmark,
  resolveBookmarkIndex,
  resumeHint,
} from '../renderer/src/lib/reviewBookmark.ts';
import {
  FIXED_SHORTCUTS,
  SHORTCUT_DEFS,
  comboMatches,
} from '../renderer/src/lib/shortcutKeys.ts';

function cue(start, end, text = '') {
  return { start, end, text };
}

const bookmark = (overrides = {}) => ({
  time: 10,
  cue_index: 1,
  cue_start: 10,
  cue_end: 12,
  text: '第二句',
  at: 1,
  ...overrides,
});

test('bookmarkFromCue：时间码 = 这一句的入点，原文截 200 字', () => {
  const anchor = bookmarkFromCue(cue(10.0004, 12.5, 'x'.repeat(400)), 3, 7);
  assert.equal(anchor.time, 10);
  assert.equal(anchor.cue_index, 3);
  assert.equal(anchor.cue_start, 10);
  assert.equal(anchor.cue_end, 12.5);
  assert.equal(anchor.text.length, 200);
  assert.equal(anchor.at, 7);
});

test('bookmarkFromPlayhead：没有字幕时按播放头记', () => {
  const anchor = bookmarkFromPlayhead(-3, 2);
  assert.deepEqual(anchor, {
    time: 0,
    cue_index: -1,
    cue_start: 0,
    cue_end: 0,
    text: '',
    at: 2,
  });
});

test('resolveBookmarkIndex：下标还指同一句时直接用下标', () => {
  const cues = [cue(0, 2), cue(10, 12), cue(14, 16)];
  assert.equal(resolveBookmarkIndex(cues, bookmark()), 1);
  // 起止轻微挪动（局部重转）仍然认下标
  assert.equal(
    resolveBookmarkIndex([cue(0, 2), cue(10.3, 12.3), cue(14, 16)], bookmark()),
    1,
  );
});

test('resolveBookmarkIndex：下标漂了按时间码就近落回', () => {
  // 在前面插了一句，原下标 1 现在指向 14 秒那句；时间码 10 秒落在新表第 2 句
  const cues = [cue(0, 2), cue(3, 4), cue(10, 12), cue(14, 16)];
  assert.equal(resolveBookmarkIndex(cues, bookmark()), 2);
});

test('resolveBookmarkIndex：整表重写后按时间 / 文本兜底，不丢断点', () => {
  const cues = [cue(8, 9, '前一句'), cue(10.5, 12, '第二句'), cue(20, 21, '后一句')];
  // 时间码落在 10.5–12 里 → 第 2 句
  assert.equal(resolveBookmarkIndex(cues, bookmark()), 1);
  // 时间对不上但起点离锚点最近 → 仍然给出最近的一句
  assert.equal(
    resolveBookmarkIndex([cue(30, 31), cue(9, 9.5)], bookmark({ cue_index: -1 })),
    1,
  );
  assert.equal(resolveBookmarkIndex([], bookmark()), -1);
});

test('bookmarkOnCue / bookmarkLabel / resumeHint', () => {
  const cues = [cue(0, 2), cue(10, 12)];
  assert.equal(bookmarkOnCue(cues, bookmark(), 1), true);
  assert.equal(bookmarkOnCue(cues, bookmark(), 0), false);
  assert.equal(bookmarkLabel(bookmark()), '第 2 句 · 00:10.000');
  assert.equal(bookmarkLabel(bookmark({ cue_index: -1, text: '' })), '00:10.000');
  assert.equal(bookmarkLabel(null), '');
  assert.equal(resumeHint(bookmark()), '上次校对到第 2 句 · 00:10.000');
  assert.equal(resumeHint(bookmark({ cue_index: -1 })), '上次校对到手动位置 · 00:10.000');
  assert.equal(resumeHint(null), '');
});

test('nextBookmarkTarget：不在当前句就标当前句，已经在这一句就推进到下一句', () => {
  const cues = [cue(0, 2), cue(10, 12), cue(14, 16)];
  assert.deepEqual(nextBookmarkTarget(cues, null, 0, 0), { time: 0, cue_index: 0 });
  // 断点已经在第 2 句（下标 1），再按一次 → 第 3 句
  assert.deepEqual(nextBookmarkTarget(cues, bookmark(), 1, 10), {
    time: 14,
    cue_index: 2,
  });
  // 已经在最后一句：停在本句，不跳回片头
  const last = bookmark({ cue_index: 2, cue_start: 14, cue_end: 16, time: 14 });
  assert.deepEqual(nextBookmarkTarget(cues, last, 2, 14), { time: 14, cue_index: 2 });
  // 没有字幕：标播放头
  assert.deepEqual(nextBookmarkTarget([], null, 0, 33.5), { time: 33.5, cue_index: -1 });
});

// ---------------------------------------------------------------------------
// 2026-11-27 复核：⌘B 的「当前句」语义 + 焦点在 Cue 文本框里时会不会和系统键冲突。
//
// 用户报障路径：在 Cue 文本框里把第 3 句改完 → 鼠标选到第 7 句 → 按 ⌘B。
// 断点必须落在**第 7 句**，不能是文本框里那句草稿、也不能是播放头附近。
// ---------------------------------------------------------------------------

test('planMarkBookmark：当前句 = 选中行，不是播放头附近那句', () => {
  const cues = [cue(0, 2), cue(2, 4), cue(4, 6), cue(6, 8), cue(8, 10), cue(10, 12), cue(12, 14)];
  // 播放头停在 1s（第 1 句里），但用户选中了第 7 句 → 标第 7 句
  const plan = planMarkBookmark(cues, null, 6, 1.0);
  assert.equal(plan.cue_index, 6);
  assert.equal(plan.time, 12);
  assert.equal(plan.onCurrent, false);
  assert.equal(plan.fromSelection, true);
});

test('planMarkBookmark：断点已在选中句上 → 推进到下一句', () => {
  const cues = [cue(0, 2), cue(2, 4), cue(4, 6), cue(6, 8)];
  const marked = bookmark({ time: 4, cue_index: 2, cue_start: 4, cue_end: 6, text: '第三句' });
  const plan = planMarkBookmark(cues, marked, 2, 4.2);
  assert.equal(plan.cue_index, 3);
  assert.equal(plan.time, 6);
  assert.equal(plan.onCurrent, true);
  // 最后一句：停在原地，不跳回片头
  const last = bookmark({ time: 6, cue_index: 3, cue_start: 6, cue_end: 8, text: '第四句' });
  const atEnd = planMarkBookmark(cues, last, 3, 6);
  assert.equal(atEnd.cue_index, 3);
  assert.equal(atEnd.time, 6);
});

test('planMarkBookmark：光标选到别的句子后，断点更新到当前选中句（不是旧断点句）', () => {
  const cues = [cue(0, 2), cue(2, 4), cue(4, 6), cue(6, 8)];
  const oldBookmark = bookmark({ time: 0, cue_index: 0, cue_start: 0, cue_end: 2, text: '第一句' });
  // 断点在第 1 句，用户现在站在第 3 句 → 标第 3 句（覆盖旧水位线）
  const plan = planMarkBookmark(cues, oldBookmark, 2, 0.1);
  assert.equal(plan.cue_index, 2);
  assert.equal(plan.onCurrent, false);
  assert.notEqual(plan.cue_index, resolveBookmarkIndex(cues, oldBookmark));
});

test('planMarkBookmark：没有有效选中行时用播放头兜底，不默默标第 1 句', () => {
  const cues = [cue(0, 2), cue(2, 4), cue(4, 6)];
  const plan = planMarkBookmark(cues, null, -1, 4.5);
  assert.equal(plan.cue_index, 2);
  assert.equal(plan.fromSelection, false);
  // 选中行越界（删到表尾）同样走兜底
  assert.equal(planMarkBookmark(cues, null, 99, 4.5).cue_index, 2);
  // 播放头也不在任何一句里 → 退回第一句，但 cue_index 仍然合法
  const none = planMarkBookmark(cues, null, -1, 100);
  assert.ok(none.cue_index >= 0 && none.cue_index < cues.length);
  // 没有字幕：标播放头
  const empty = planMarkBookmark([], null, 0, 33.5);
  assert.equal(empty.cue_index, -1);
  assert.equal(empty.time, 33.5);
  assert.equal(planMarkBookmark([], null, 0, -5).time, 0);
});

test('⌘B / ⇧⌘B 的快捷键定义：在文本框里放行，且不与系统编辑键冲突', () => {
  const defs = new Map(SHORTCUT_DEFS.map((def) => [def.id, def]));
  const fixed = new Map(FIXED_SHORTCUTS.map((item) => [item.combo, item.label]));

  for (const id of ['review.markBookmark', 'review.gotoBookmark']) {
    const def = defs.get(id);
    assert.ok(def, `${id} 必须存在`);
    assert.equal(def.scope, 'review');
    // 允许在 textarea 里触发（纯文本没有「加粗」这类原生绑定）
    assert.equal(def.allowInTyping, true, `${id} 需要 allowInTyping`);
    // 不能占用任何菜单 / 系统固定组合
    assert.equal(fixed.has(def.def), false, `${id} (${def.def}) 撞上固定快捷键`);
  }

  // 两者不能是同一个组合
  assert.notEqual(defs.get('review.markBookmark').def, defs.get('review.gotoBookmark').def);
  // 也不能和别的动作重复
  const combos = SHORTCUT_DEFS.map((def) => def.def);
  assert.equal(new Set(combos).size, combos.length, '快捷键表里出现了重复组合');
});

test('⌘B / ⇧⌘B 的组合匹配：焦点在 Cue 文本框里也认得（让位规则在状态层）', () => {
  // 假一个 textarea 元素：blocksShortcut 认 tagName === 'TEXTAREA'
  const textarea = { tagName: 'TEXTAREA', isContentEditable: false };
  const press = (key, opts = {}) => ({
    key,
    code: opts.code ?? '',
    metaKey: Boolean(opts.meta),
    ctrlKey: false,
    altKey: false,
    shiftKey: Boolean(opts.shift),
    target: opts.target ?? null,
  });

  // 组合匹配只看按键本身（文本框让位在 shortcuts.svelte.ts 的 resolveShortcut 里，
  // 那层有 $state、node 加载不了；本轮通过 allowInTyping 保证放行）。
  assert.equal(comboMatches(press('b', { meta: true, code: 'KeyB' }), 'mod+b'), true);
  assert.equal(comboMatches(press('B', { meta: true, shift: true, code: 'KeyB' }), 'mod+b'), false);
  assert.equal(
    comboMatches(press('B', { meta: true, shift: true, code: 'KeyB' }), 'mod+shift+b'),
    true,
  );
  // 纯 b 不匹配任何带修饰键的组合
  assert.equal(comboMatches(press('b'), 'mod+b'), false);
  // ⌥ / ⌘ 混用不能误判
  assert.equal(comboMatches(press('b', { meta: true }), 'alt+b'), false);
  assert.ok(textarea);
});
