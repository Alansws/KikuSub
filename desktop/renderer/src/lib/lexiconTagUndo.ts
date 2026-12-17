/**
 * 标签选择器的纯逻辑（`node --test` 直接加载，不依赖 Svelte runes）：
 * - Backspace 两步删（先武装高亮末尾标签，再按一次确认移除）；
 * - 内联撤回按原位置精确插回并去重。
 */

export function insertTagAt(
  tags: string[],
  tag: string,
  index: number,
  max = 12,
): string[] {
  const value = String(tag || '').trim();
  if (!value) return tags.slice(0, max);
  const base = tags.filter((item) => item !== value);
  const idx = Math.max(0, Math.min(index, base.length));
  base.splice(idx, 0, value);
  return base.slice(0, max);
}

export function stepBackspaceRemove(
  tags: string[],
  armedTag: string,
): {
  nextTags: string[];
  nextArmed: string;
  removed: { tag: string; index: number } | null;
} {
  if (!tags.length) {
    return { nextTags: tags, nextArmed: '', removed: null };
  }
  const last = tags[tags.length - 1];
  if (armedTag !== last) {
    return { nextTags: tags, nextArmed: last, removed: null };
  }
  return {
    nextTags: tags.slice(0, -1),
    nextArmed: '',
    removed: { tag: last, index: tags.length - 1 },
  };
}
