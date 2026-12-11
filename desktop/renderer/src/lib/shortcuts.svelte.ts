/**
 * 快捷键的**状态层**：用户绑定（localStorage）、录制状态、冲突检查。
 *
 * 表与匹配规则在 `lib/shortcutKeys.ts`（纯数据 + 纯函数、零 runes），那边能被
 * `node --test` 直接加载；这里 `$state` 一出现就只有浏览器（或 Svelte 编译后）
 * 能跑。2026-11-27 拆分，原因见 `shortcutKeys.ts` 的文件头。
 *
 * 调用方的 `from './shortcuts.svelte'` 不用改：纯导出从这里再转一次。
 *
 * 2026-12-11（Wave 3）：存储键升到 **`kikusub.shortcuts.v2`**。
 *
 * 为什么要升版本：v2 的注册表多了 5 个动作（`⌥Q` 往返、`⌘0` 风格校准、`⌃⌘S` 侧栏、
 * 两个一键收录）、分组从 4 组改成 6 组，并且**允许把单条解绑成空串**。旧实现
 * `loadMap()` 会丢掉空串（`value.trim()` 为假就不认），于是「解绑」一刷新就复活。
 *
 * 迁移口径（**绝不静默覆盖用户自定义**）：
 *
 * 1. 先读 v2；读到就直接用，不再看 v1。
 * 2. 没有 v2 时才读 v1：v1 里出现过的 id 原样搬过来（那是用户真实的选择或旧默认值）；
 *    v2 新增的 id 用 v2 默认值补齐。
 * 3. 搬完仍要跑历史上两次「旧默认值顺延」（⌘4..⌘7 → ⌘4..⌘8），条件与旧实现一致：
 *    **只有值还等于旧默认时才改**。
 * 4. 迁移结果立刻写回 v2，避免下次启动再搬一遍。
 */

import {
  FIXED_SHORTCUTS,
  SHORTCUT_DEFS,
  canonicalCombo,
  comboMatches,
  normalizeKey,
  scopesOverlap,
  type ShortcutConflict,
  type ShortcutContext,
  type ShortcutDef,
  type ShortcutView,
} from './shortcutKeys';

export {
  CODE_KEYS,
  EXPORT_SHORTCUTS,
  FIXED_SHORTCUTS,
  GROUP_ORDER,
  SHORTCUT_DEFS,
  canonicalCombo,
  comboFromEvent,
  comboMatches,
  comboToKeys,
  formatCombo,
  normalizeKey,
  parseCombo,
  shortcutMatchesQuery,
  scopesOverlap,
  type FixedShortcut,
  type ShortcutContext,
  type ShortcutDef,
  type ShortcutScope,
  type ShortcutView,
} from './shortcutKeys';

const STORAGE_KEY = 'kikusub.shortcuts.v2';
const LEGACY_KEY = 'kikusub.shortcuts.v1';

const DEFAULTS: Record<string, string> = Object.fromEntries(
  SHORTCUT_DEFS.map((def) => [def.id, def.def]),
);

function readJson(key: string): Record<string, unknown> | null {
  try {
    const raw = JSON.parse(localStorage.getItem(key) || 'null');
    return raw && typeof raw === 'object' ? (raw as Record<string, unknown>) : null;
  } catch {
    return null;
  }
}

/**
 * 旧默认值顺延（两次，历史原因保留）。
 *
 * 第一次：上一版 ⌘4 是 AI 优化、⌘5 是导出 → 重排到 ⌘4..⌘7。
 * 第二次：加了「断句重排」→ 再顺延到 ⌘6..⌘8（第二段判断读 map，因为第一次可能刚改过它）。
 *
 * 两段都只在**仍是旧默认值**时生效，用户自定义过的键不动。
 */
function migrateLegacyDefaults(map: Record<string, string>, raw: Record<string, unknown>): void {
  if (raw['view.ai'] === 'mod+4' && raw['view.export'] === 'mod+5') {
    map['view.dual'] = 'mod+4';
    map['view.polish'] = 'mod+5';
    map['view.translate'] = 'mod+6';
    map['view.export'] = 'mod+7';
  }
  if (map['view.translate'] === 'mod+6' && map['view.export'] === 'mod+7') {
    map['view.reshape'] = 'mod+6';
    map['view.translate'] = 'mod+7';
    map['view.export'] = 'mod+8';
  }
}

function loadMap(): { map: Record<string, string>; migrated: boolean } {
  const map = { ...DEFAULTS };
  const current = readJson(STORAGE_KEY);
  const legacy = current ? null : readJson(LEGACY_KEY);
  const raw = current ?? legacy;
  if (!raw) return { map, migrated: false };

  for (const def of SHORTCUT_DEFS) {
    const value = raw[def.id];
    // 空串是**故意的解绑**（面板里的 ✕），必须原样保留；旧实现会把它当坏值丢掉。
    if (typeof value === 'string') map[def.id] = value.trim();
  }
  migrateLegacyDefaults(map, raw);
  return { map, migrated: Boolean(legacy) };
}

const loaded = loadMap();

export const shortcuts = $state({
  map: loaded.map,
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

// v1 → v2 迁移只在首次启动发生一次，随后立刻落盘。
if (loaded.migrated) persist();

export function shortcutDef(id: string): (typeof SHORTCUT_DEFS)[number] | undefined {
  return SHORTCUT_DEFS.find((def) => def.id === id);
}

/** 当前生效的组合；空串 = 用户把它解绑了。 */
export function comboOf(id: string): string {
  const value = shortcuts.map[id];
  if (typeof value === 'string') return value;
  return DEFAULTS[id] ?? '';
}

/** 这一条是否被用户改过（改键或解绑都算）。 */
export function isCustomized(id: string): boolean {
  return comboOf(id) !== (DEFAULTS[id] ?? '');
}

export function setShortcut(id: string, combo: string) {
  if (!shortcutDef(id)) return;
  shortcuts.map = { ...shortcuts.map, [id]: combo };
  shortcuts.conflict = '';
  persist();
}

/** 解绑单条（存空串，`comboMatches` 对空组合恒为 false）。 */
export function clearShortcut(id: string) {
  setShortcut(id, '');
}

/** 单条恢复默认。 */
export function resetShortcut(id: string) {
  setShortcut(id, DEFAULTS[id] ?? '');
}

export function resetShortcuts() {
  shortcuts.map = { ...DEFAULTS };
  shortcuts.conflict = '';
  persist();
}

/** 有没有任何一条被改过（面板顶部「仅看已修改」的计数）。 */
export function customizedCount(): number {
  return SHORTCUT_DEFS.filter((def) => isCustomized(def.id)).length;
}

/**
 * 同一个组合被别的动作占用时返回那个动作；固定组合也会返回（fixed=true）。
 *
 * 2026-12-11：加上作用域过滤（`scopesOverlap`）。旧实现按字符串一刀切，
 * 「核对台 ⌘G」与「查找栏 ⌘G」这类根本不重叠的键会被报成冲突。
 */
export function conflictingShortcut(id: string, combo: string): ShortcutConflict | null {
  const target = canonicalCombo(combo);
  if (!target) return null;
  const self = shortcutDef(id);
  for (const other of SHORTCUT_DEFS) {
    if (other.id === id) continue;
    if (self && !scopesOverlap(self.scope, other.scope)) continue;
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

/**
 * 把占用 `combo` 的另一个动作解绑，然后把这枚键给自己（面板里的「直接替换」）。
 *
 * 只解绑**可自定义**的条目；撞上菜单 / 系统固定键时不提供这个按钮（调用方判断
 * `conflict.fixed`）。
 */
export function takeOverShortcut(id: string, combo: string): boolean {
  const conflict = conflictingShortcut(id, combo);
  if (!conflict) {
    setShortcut(id, combo);
    return true;
  }
  if (conflict.fixed) return false;
  shortcuts.map = { ...shortcuts.map, [conflict.id]: '', [id]: combo };
  shortcuts.conflict = '';
  persist();
  return true;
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
