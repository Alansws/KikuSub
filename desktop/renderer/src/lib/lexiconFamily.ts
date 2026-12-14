/**
 * 词族相关的纯函数（零 runes、零 DOM）：构词差异高亮、词族树构建、
 * Shift 区间选择。与后端 `core/lexicon_family.py` 同口径。
 */

export interface FamilyCardLike {
  id: string;
  term: string;
  romaji?: string;
  meaning?: string;
  encounters?: number;
  parent_id?: string;
  related_ids?: string[];
  updated_at?: number;
}

/** 构词差异切片：母词部分淡化（common），子卡新增部分高亮（added）。 */
export function diffTermParts(
  parent: string,
  child: string,
): { common: string; added: string; prefix: boolean; suffix: boolean } {
  const p = String(parent ?? '');
  const c = String(child ?? '');
  if (!p || !c) return { common: p, added: c, prefix: true, suffix: false };
  if (c.startsWith(p)) {
    return { common: p, added: c.slice(p.length), prefix: true, suffix: false };
  }
  const at = c.indexOf(p);
  if (at >= 0) {
    return {
      common: p,
      added: `${c.slice(0, at)}${c.slice(at + p.length)}`,
      prefix: at === 0,
      suffix: at + p.length === c.length,
    };
  }
  // 最长公共前缀
  let i = 0;
  while (i < Math.min(p.length, c.length) && p[i] === c[i]) i += 1;
  if (i >= 2) {
    return { common: c.slice(0, i), added: c.slice(i), prefix: true, suffix: false };
  }
  return { common: '', added: c, prefix: false, suffix: false };
}

export interface FamilyNode {
  parent: FamilyCardLike;
  children: FamilyCardLike[];
  related: FamilyCardLike[];
}

/** 词族树：母卡 + 子卡 + 横向关联；跳过自指与缺失母卡的脏数据。 */
export function buildFamilyTree(cards: FamilyCardLike[]): {
  families: FamilyNode[];
  ungrouped: FamilyCardLike[];
} {
  const byId = new Map(cards.map((card) => [card.id, card]));
  const children = new Map<string, FamilyCardLike[]>();
  const hasParent = new Set<string>();
  for (const card of cards) {
    const parent = String(card.parent_id ?? '').trim();
    if (parent && parent !== card.id && byId.has(parent)) {
      hasParent.add(card.id);
      (children.get(parent) ?? children.set(parent, []).get(parent)!).push(card);
    }
  }
  const families: FamilyNode[] = [];
  for (const card of cards) {
    if (hasParent.has(card.id)) continue;
    const kids = (children.get(card.id) ?? []).slice();
    if (!kids.length) continue;
    kids.sort((a, b) => Number(b.updated_at ?? 0) - Number(a.updated_at ?? 0));
    const related = (card.related_ids ?? [])
      .map((id) => byId.get(id))
      .filter((row): row is FamilyCardLike => Boolean(row && row.id !== card.id));
    families.push({ parent: card, children: kids, related });
  }
  const grouped = new Set(families.map((node) => node.parent.id));
  const ungrouped = cards.filter((card) => !hasParent.has(card.id) && !grouped.has(card.id));
  return { families, ungrouped };
}

/** Shift 区间连选：返回 anchor 与 target 之间（按当前展示序）的全部 id。 */
export function rangeIds(orderedIds: string[], anchorId: string, targetId: string): string[] {
  const from = orderedIds.indexOf(anchorId);
  const to = orderedIds.indexOf(targetId);
  if (from < 0 || to < 0) return targetId ? [targetId] : [];
  const [start, end] = from <= to ? [from, to] : [to, from];
  return orderedIds.slice(start, end + 1);
}

/** 稳定排序的建议去重键。 */
export function familyPairKey(a: string, b: string): string {
  return [a, b].sort().join('|');
}
