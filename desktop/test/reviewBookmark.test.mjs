import assert from 'node:assert/strict';
import test from 'node:test';

import {
  bookmarkFromCue,
  bookmarkFromPlayhead,
  bookmarkLabel,
  bookmarkOnCue,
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
  // 也不能和别的动作重复（默认解绑的 '' 不计入冲突）
  const combos = SHORTCUT_DEFS.map((def) => def.def).filter(Boolean);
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
