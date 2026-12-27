/**
 * 快捷键注册表与匹配规则（Wave 3 · W3-3 / W3-4）。
 *
 * 重点是 macOS 的**字符劫持**：`⌥Q` 的 `e.key` 是 `œ`、`⌥S` 是 `ß`、`⌥D` 是 `∂`。
 * 旧实现只写了 9 个 `CODE_KEYS`，用户把动作改到 `⌥S` 时录制能过、按下永远不匹配。
 * 这里逐键断言「物理键 → 组合名」在 `e.key` 完全错乱的情况下仍然成立。
 */

import assert from 'node:assert/strict';
import test from 'node:test';

import {
  CODE_KEYS,
  EXPORT_SHORTCUTS,
  FIXED_SHORTCUTS,
  GROUP_ORDER,
  SHORTCUT_DEFS,
  canonicalCombo,
  comboFromEvent,
  comboMatches,
  comboToKeys,
  eventKey,
  formatCombo,
  parseCombo,
  scopesOverlap,
  shortcutMatchesQuery,
} from '../renderer/src/lib/shortcutKeys.ts';

/** 造一个假 KeyboardEvent（node 里没有 DOM）。 */
function press(key, opts = {}) {
  return {
    key,
    code: opts.code ?? '',
    metaKey: Boolean(opts.meta),
    ctrlKey: Boolean(opts.ctrl),
    altKey: Boolean(opts.alt),
    shiftKey: Boolean(opts.shift),
  };
}

const LETTERS = 'abcdefghijklmnopqrstuvwxyz'.split('');
/** macOS 英文键盘上 ⌥ + 字母实际产出的字符（只列非 ASCII 的那部分）。 */
const OPTION_GLYPHS = {
  a: 'å', b: '∫', c: 'ç', d: '∂', e: '´', f: 'ƒ', g: '©', h: '˙', i: 'ˆ', j: '∆',
  k: '˚', l: '¬', m: 'µ', n: '˜', o: 'ø', p: 'π', q: 'œ', r: '®', s: 'ß', t: '†',
  u: '¨', v: '√', w: '∑', x: '≈', y: '¥', z: 'Ω',
};

test('CODE_KEYS 覆盖全部 26 个字母与 10 个数字', () => {
  for (const ch of LETTERS) assert.equal(CODE_KEYS[`Key${ch.toUpperCase()}`], ch, `缺 Key${ch}`);
  for (const digit of '0123456789') assert.equal(CODE_KEYS[`Digit${digit}`], digit, `缺 Digit${digit}`);
  // 常用标点也在（ExportView 的 [ / ] / , / . 与 ⌘, 都靠它）
  for (const code of ['BracketLeft', 'BracketRight', 'Comma', 'Period', 'Slash',
    'Semicolon', 'Quote', 'Backslash', 'Minus', 'Equal', 'Backquote']) {
    assert.equal(typeof CODE_KEYS[code], 'string', `缺 ${code}`);
  }
});

test('⌥+每个字母：e.key 变成特殊字符时仍按物理键识别（坑 1）', () => {
  for (const ch of LETTERS) {
    const e = press(OPTION_GLYPHS[ch], { code: `Key${ch.toUpperCase()}`, alt: true });
    assert.equal(eventKey(e), ch, `${ch} 的物理键解析错了`);
    const combo = comboFromEvent(e);
    assert.equal(combo, `alt+${ch}`, `${ch} 录制出的组合不对`);
    assert.equal(comboMatches(e, `alt+${ch}`), true, `${ch} 按下时不匹配`);
  }
});

test('⌥Q 实录：e.key=œ / code=KeyQ / altKey → alt+q，且不误判 ⌘Q', () => {
  const optionQ = press('œ', { code: 'KeyQ', alt: true });
  assert.equal(comboFromEvent(optionQ), 'alt+q');
  assert.equal(comboMatches(optionQ, 'alt+q'), true);
  assert.equal(comboMatches(optionQ, 'mod+q'), false, '⌥Q 不能触发退出');
  // 大写锁定 / ⇧ 下的 ⌥Q 不应命中（⇧ 是另一个组合）
  assert.equal(comboMatches(press('Œ', { code: 'KeyQ', alt: true, shift: true }), 'alt+q'), false);
});

test('⌃⌘S 与 ⌘S 区分开（ctrl 修饰键进注册表）', () => {
  // Linux CI 下 Node 22 的 navigator.platform 为 Linux，IS_MAC 为 false；显式传 true 测 macOS 键位。
  const both = press('s', { code: 'KeyS', meta: true, ctrl: true });
  assert.equal(comboFromEvent(both, true), 'mod+ctrl+s');
  assert.equal(comboMatches(both, 'ctrl+mod+s', true), true, '书写顺序不影响匹配');
  assert.equal(canonicalCombo('ctrl+mod+s'), canonicalCombo('mod+ctrl+s'));
  assert.equal(comboMatches(both, 'mod+s', true), false, '⌃⌘S 不能触发 ⌘S');
  assert.equal(comboMatches(press('s', { code: 'KeyS', meta: true }), 'ctrl+mod+s', true), false);
});

test('parseCombo / formatCombo / comboToKeys：一个组合拆成多枚键帽', () => {
  assert.deepEqual(parseCombo('mod+alt+shift+k'), {
    mod: true, ctrl: false, alt: true, shift: true, key: 'k',
  });
  assert.equal(formatCombo('alt+q'), '⌥Q');
  assert.deepEqual(comboToKeys('alt+q'), ['⌥', 'Q']);
  // 显示顺序按 macOS HIG 的 ⌃⌥⇧⌘（比较顺序仍是 mod→ctrl，见 canonicalCombo）
  assert.deepEqual(comboToKeys('ctrl+mod+s'), ['⌃', '⌘', 'S']);
  assert.deepEqual(comboToKeys('mod+arrowdown'), ['⌘', '↓']);
  assert.deepEqual(comboToKeys(''), []);
  assert.equal(formatCombo(''), '—');
});

test('视图注册表：⌘1..⌘9 + ⌘0 连续，风格校准有键', () => {
  const byId = new Map(SHORTCUT_DEFS.map((def) => [def.id, def]));
  const order = ['import', 'transcribe', 'review', 'dual', 'polish', 'reshape',
    'translate', 'export', 'lexicon', 'style'];
  order.forEach((view, index) => {
    const def = byId.get(`view.${view}`);
    assert.ok(def, `缺 view.${view}`);
    assert.equal(def.def, `mod+${index + 1 <= 9 ? index + 1 : 0}`, `view.${view} 的默认键不对`);
  });
  // ⌘0 是风格校准（本应用无缩放菜单，不冲突）
  assert.equal(byId.get('view.style').def, 'mod+0');
});

test('⌥Q 往返动作存在且允许在输入框里按', () => {
  const def = SHORTCUT_DEFS.find((item) => item.id === 'view.toggleLast');
  assert.ok(def, '缺 view.toggleLast');
  assert.equal(def.def, 'alt+q');
  assert.equal(def.scope, 'global');
  assert.equal(def.allowInTyping, true, '焦点在风格校准输入框里也必须能按');
});

test('一键收录：⌘⇧E 风格校准 / ⌘⇧D 词库，都在核对台且允许输入框内触发', () => {
  for (const [id, combo] of [['review.captureStyle', 'mod+shift+e'], ['review.captureLexicon', 'mod+shift+d']]) {
    const def = SHORTCUT_DEFS.find((item) => item.id === id);
    assert.ok(def, `缺 ${id}`);
    assert.equal(def.def, combo);
    assert.equal(def.scope, 'review');
    assert.equal(def.allowInTyping, true);
  }
});

test('注册表完整性：id / 组合唯一，分组都在 GROUP_ORDER 里', () => {
  const ids = SHORTCUT_DEFS.map((def) => def.id);
  assert.equal(new Set(ids).size, ids.length, 'id 重复');
  const combos = SHORTCUT_DEFS.map((def) => canonicalCombo(def.def)).filter(Boolean);
  assert.equal(new Set(combos).size, combos.length, '默认组合重复');
  // 译制规范三个直达入口默认解绑（def === ''），不抢占默认键
  for (const id of ['view.glossary', 'view.styleDirect', 'view.prompts']) {
    const entry = SHORTCUT_DEFS.find((def) => def.id === id);
    assert.ok(entry, `缺少直达动作 ${id}`);
    assert.equal(entry.def, '', `${id} 必须默认解绑`);
  }
  for (const def of SHORTCUT_DEFS) {
    assert.ok(GROUP_ORDER.includes(def.group), `${def.id} 的分组「${def.group}」不在 GROUP_ORDER`);
  }
  // 6 大分组：5 个可改 + 只读（导出页专用 / 系统固定）
  assert.equal(GROUP_ORDER.length, 5);
  assert.ok(EXPORT_SHORTCUTS.length >= 8, '导出页专属键要能查到');
  assert.ok(FIXED_SHORTCUTS.some((item) => item.combo === 'mod+q'));
});

test('可改动作不得占用菜单 / 系统固定组合', () => {
  const fixed = new Set(FIXED_SHORTCUTS.map((item) => canonicalCombo(item.combo)));
  for (const def of SHORTCUT_DEFS) {
    assert.equal(
      fixed.has(canonicalCombo(def.def)),
      false,
      `${def.id}（${def.def}）撞上了固定快捷键`,
    );
  }
});

test('作用域隔离：review 与 view 不互相报冲突，global 与谁都重叠', () => {
  assert.equal(scopesOverlap('review', 'review'), true);
  assert.equal(scopesOverlap('review', 'view'), false, '核对台专属键不影响别的页面');
  assert.equal(scopesOverlap('find', 'review'), false);
  assert.equal(scopesOverlap('find', 'find'), true);
  assert.equal(scopesOverlap('global', 'review'), true);
  assert.equal(scopesOverlap('global', 'find'), true);
  assert.equal(scopesOverlap('view', 'global'), true);
});

test('搜索：功能名 / 说明 / 符号 / 英文键名都能命中', () => {
  const row = { label: '在最近两页之间往返', note: '⌥Q；只在最近两页之间互换', combo: 'alt+q' };
  assert.equal(shortcutMatchesQuery('往返', row), true);
  assert.equal(shortcutMatchesQuery('⌥Q', row), true);
  assert.equal(shortcutMatchesQuery('⌥q', row), true);
  assert.equal(shortcutMatchesQuery('alt+q', row), true);
  assert.equal(shortcutMatchesQuery('option q', row), true, '英文修饰键别名');
  assert.equal(shortcutMatchesQuery('导出', row), false);
  assert.equal(shortcutMatchesQuery('', row), true, '空查询不过滤');
});

test('精听模式快捷键：浓缩播放默认 C、单句末停顿默认解绑，均在播放与走带分组', () => {
  const skip = SHORTCUT_DEFS.find((item) => item.id === 'review.toggleCondensed');
  assert.ok(skip, '缺 review.toggleCondensed');
  assert.equal(skip.def, 'c');
  assert.equal(skip.group, '播放与走带');
  assert.equal(skip.scope, 'review');
  assert.equal(skip.allowOnControls, true);
  assert.equal(comboMatches(press('c', { code: 'KeyC' }), skip.def, true), true);
  assert.equal(comboMatches(press('c', { code: 'KeyC', meta: true }), skip.def, true), false);

  const autoPause = SHORTCUT_DEFS.find((item) => item.id === 'review.toggleAutoPause');
  assert.ok(autoPause, '缺 review.toggleAutoPause');
  assert.equal(autoPause.def, '');
  assert.equal(autoPause.group, '播放与走带');
  assert.equal(autoPause.scope, 'review');
  assert.equal(autoPause.allowOnControls, true);
});
