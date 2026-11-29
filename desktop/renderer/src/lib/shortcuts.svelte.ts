/**
 * 快捷键的**状态层**：用户绑定（localStorage）、录制状态、冲突检查。
 *
 * 表与匹配规则在 `lib/shortcutKeys.ts`（纯数据 + 纯函数、零 runes），那边能被
 * `node --test` 直接加载；这里 `$state` 一出现就只有浏览器（或 Svelte 编译后）
 * 能跑。2026-11-27 拆分，原因见 `shortcutKeys.ts` 的文件头。
 *
 * 调用方的 `from './shortcuts.svelte'` 不用改：纯导出从这里再转一次。
 */

import {
  FIXED_SHORTCUTS,
  SHORTCUT_DEFS,
  canonicalCombo,
  comboMatches,
  normalizeKey,
  type ShortcutConflict,
  type ShortcutContext,
  type ShortcutDef,
  type ShortcutView,
} from './shortcutKeys';

export {
  CODE_KEYS,
  FIXED_SHORTCUTS,
  SHORTCUT_DEFS,
  canonicalCombo,
  comboFromEvent,
  comboMatches,
  formatCombo,
  normalizeKey,
  parseCombo,
  type FixedShortcut,
  type ShortcutContext,
  type ShortcutDef,
  type ShortcutScope,
  type ShortcutView,
} from './shortcutKeys';

const STORAGE_KEY = 'kikusub.shortcuts.v1';

const DEFAULTS: Record<string, string> = Object.fromEntries(
  SHORTCUT_DEFS.map((def) => [def.id, def.def]),
);

function loadMap(): Record<string, string> {
  const map = { ...DEFAULTS };
  try {
    const raw = JSON.parse(localStorage.getItem(STORAGE_KEY) || '{}');
    if (!raw || typeof raw !== 'object') return map;
    for (const def of SHORTCUT_DEFS) {
      const value = raw[def.id];
      if (typeof value === 'string' && value.trim()) map[def.id] = value;
    }
    // 旧默认值迁移（一）：上一版 ⌘4 是 AI 优化、⌘5 是导出。只有这两个值仍等于
    // 旧默认时才重排到 ⌘4..⌘7，避免覆盖用户自己改过的键。
    if (raw['view.ai'] === 'mod+4' && raw['view.export'] === 'mod+5') {
      map['view.dual'] = 'mod+4';
      map['view.polish'] = 'mod+5';
      map['view.translate'] = 'mod+6';
      map['view.export'] = 'mod+7';
    }
    // 旧默认值迁移（二）：⌘6 曾是翻译、⌘7 是导出。加了「断句重排」后顺延到
    // ⌘6..⌘8；同样只在仍是旧默认时迁移（第二段判断读 map，因为 (一) 可能刚改过它）。
    if (map['view.translate'] === 'mod+6' && map['view.export'] === 'mod+7') {
      map['view.reshape'] = 'mod+6';
      map['view.translate'] = 'mod+7';
      map['view.export'] = 'mod+8';
    }
  } catch {
    /* 手改坏 / 隐私模式：回到默认，不影响使用 */
  }
  return map;
}

export const shortcuts = $state({
  map: loadMap(),
  open: false,
  /** 正在录制新组合的动作 id；空串表示没在录制。 */
  capturing: '',
  /** 录制时的重复提示（会显示在正在录制的那一行下面）。 */
  conflict: '',
});

function persist() {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(shortcuts.map));
  } catch {
    /* 忽略 */
  }
}

export function shortcutDef(id: string): (typeof SHORTCUT_DEFS)[number] | undefined {
  return SHORTCUT_DEFS.find((def) => def.id === id);
}

export function comboOf(id: string): string {
  return shortcuts.map[id] ?? DEFAULTS[id] ?? '';
}

export function setShortcut(id: string, combo: string) {
  if (!shortcutDef(id) || !combo) return;
  shortcuts.map = { ...shortcuts.map, [id]: combo };
  shortcuts.conflict = '';
  persist();
}

export function resetShortcuts() {
  shortcuts.map = { ...DEFAULTS };
  shortcuts.conflict = '';
  persist();
}

/** 同一个组合被别的动作占用时返回那个动作；固定组合也会返回（fixed=true）。 */
export function conflictingShortcut(id: string, combo: string): ShortcutConflict | null {
  const target = canonicalCombo(combo);
  if (!target) return null;
  for (const other of SHORTCUT_DEFS) {
    if (other.id === id) continue;
    if (canonicalCombo(comboOf(other.id)) === target) {
      return { id: other.id, label: other.label };
    }
  }
  for (const fixed of FIXED_SHORTCUTS) {
    if (canonicalCombo(fixed.combo) === target) {
      return { id: fixed.id, label: fixed.label, fixed: true, reason: fixed.reason };
    }
  }
  return null;
}

/** 已经保存过的组合是否与另一项重复（用于在面板里标红，而不是等到按下才发现）。 */
export function savedConflict(id: string): ShortcutConflict | null {
  const combo = comboOf(id);
  if (!combo) return null;
  return conflictingShortcut(id, combo);
}

function isTextEntry(el: HTMLElement): boolean {
  if (el.isContentEditable) return true;
  if (el.tagName === 'TEXTAREA') return true;
  if (el.tagName !== 'INPUT') return false;
  const type = (el as HTMLInputElement).type;
  return !['range', 'checkbox', 'radio', 'button', 'submit', 'file'].includes(type);
}

/**
 * 焦点在控件上时是否要让位给原生行为。
 *
 * 文本框里当然不能触发核对台快捷键；按钮 / 链接只在 Space / Enter / 方向键
 * 时让位（那是激活与导航），字母键仍然可以触发用户自定义的动作——否则
 * 点过一次工具栏按钮后，用户把「删除」改成 s 就再也按不出来了。
 */
function blocksShortcut(
  e: KeyboardEvent,
  target: EventTarget | null,
  allowOnControls = false,
): boolean {
  const el = target as HTMLElement | null;
  if (!el) return false;
  // 文本输入永远让位；range 滑杆 / 复选框 / 下拉也保留原生键盘行为。
  if (isTextEntry(el)) return true;
  const tag = el.tagName;
  const key = normalizeKey(e.key);
  if (tag === 'SELECT' || tag === 'INPUT') return true;
  if (allowOnControls) return false;
  if (tag === 'BUTTON' || tag === 'A') {
    return [' ', 'enter', 'arrowup', 'arrowdown', 'arrowleft', 'arrowright', 'tab'].includes(key);
  }
  return false;
}

/** 事件焦点是否在查找栏内（查找框、替换框、上一处/下一处按钮）。 */
function insideFindBar(target: EventTarget | null): boolean {
  return target instanceof Element && Boolean(target.closest('.find-bar'));
}

export function resolveShortcut(
  e: KeyboardEvent,
  view: ShortcutView,
  context: ShortcutContext = {},
): ShortcutDef | null {
  const available = SHORTCUT_DEFS.filter((def) => {
    if (def.scope === 'find') return Boolean(context.findOpen) && view === 'review';
    if (def.scope === 'global' || def.scope === 'view') return true;
    if (def.scope === 'review') return view === 'review';
    return false;
  });

  const inFindBar = insideFindBar(e.target);
  for (const def of available) {
    if (!comboMatches(e, comboOf(def.id))) continue;
    // 查找动作在查找栏里要能压过「输入框让位」规则：用户正在查找框/替换框里
    // 按快捷键是主要用法。焦点在正文编辑框里时仍然让位，不抢文字输入。
    if (def.scope === 'find') {
      if (!inFindBar && blocksShortcut(e, e.target)) continue;
    } else if (!def.allowInTyping && blocksShortcut(e, e.target, def.allowOnControls)) {
      continue;
    }
    return def;
  }
  return null;
}
