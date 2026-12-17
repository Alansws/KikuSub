/**
 * 全局命令面板（⇧⌘P）的纯逻辑：类型定义与模糊匹配。
 *
 * 零 runes、零浏览器依赖，可直接由 `node --test` 单测。
 */

export type CommandGroup = '视图' | '编辑' | '工具' | '外观';

export interface CommandItem {
  id: string;
  label: string;
  group: CommandGroup;
  keywords?: string[];
  shortcutText?: string;
  icon?: string;
  disabled?: boolean;
  hint?: string;
  run: () => void;
}

function isSubsequence(needle: string, haystack: string): boolean {
  if (!needle) return true;
  let ni = 0;
  for (let hi = 0; hi < haystack.length && ni < needle.length; hi += 1) {
    if (haystack[hi] === needle[ni]) ni += 1;
  }
  return ni === needle.length;
}

export function fuzzyScore(
  query: string,
  item: Pick<CommandItem, 'label' | 'group' | 'keywords' | 'hint'>,
): number {
  const q = query.trim().toLowerCase();
  if (!q) return 1;

  const label = item.label.toLowerCase();
  if (label === q) return 120;
  if (label.startsWith(q)) return 100;
  if (label.includes(q)) return 80;

  const keywords = (item.keywords ?? []).join(' ').toLowerCase();
  const group = item.group.toLowerCase();
  const hint = (item.hint ?? '').toLowerCase();

  if (keywords.includes(q) || group.includes(q) || hint.includes(q)) return 60;
  if (isSubsequence(q, label) || isSubsequence(q, keywords)) return 30;
  return 0;
}

export function filterCommands<T extends Pick<CommandItem, 'label' | 'group' | 'keywords' | 'hint'>>(
  items: readonly T[],
  query: string,
): T[] {
  const q = query.trim();
  if (!q) return [...items];

  const scored: { item: T; score: number; index: number }[] = [];
  for (let i = 0; i < items.length; i += 1) {
    const item = items[i];
    const score = fuzzyScore(q, item);
    if (score > 0) scored.push({ item, score, index: i });
  }
  scored.sort((a, b) => b.score - a.score || a.index - b.index);
  return scored.map((entry) => entry.item);
}
