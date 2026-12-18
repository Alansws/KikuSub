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

const FOLD_PUNCT_RE = /[\s！!？?。．.、,，・「」『』（）()〜～]+/g;
const KANJI_RE = /[\u4e00-\u9fff々]/;
const FUNCTION_ONLY_TERMS = new Set([
  'それ', 'これ', 'あれ', 'どれ', 'どう', 'それじゃ', 'それとも', 'どうして',
  'されて', 'される', 'られて', 'られる', 'れて', 'れる', 'して', 'した', 'する',
  'ている', 'てる', 'ていた', 'てた', 'です', 'ます', 'ない', 'から', 'まで', 'より',
]);

function foldTerm(term: string): string {
  return String(term ?? '').trim().toLowerCase().replace(FOLD_PUNCT_RE, '');
}

function sharedPrefixLen(a: string, b: string): number {
  let i = 0;
  while (i < Math.min(a.length, b.length) && a[i] === b[i]) i += 1;
  return i;
}

function isHighConfidenceRelated(a: string, b: string): boolean {
  if (!a || !b || a === b) return false;
  const [shorter, longer] = a.length <= b.length ? [a, b] : [b, a];
  if (FUNCTION_ONLY_TERMS.has(shorter)) return false;
  if (shorter.length >= 3 && longer.includes(shorter)) return true;
  const pref = sharedPrefixLen(a, b);
  return pref >= 2 && KANJI_RE.test(a.slice(0, pref));
}

/**
 * 零噪音相关词推荐：合并手动关联、历史母/子卡与高置信度同根词，去重并排除自身。
 */
export function autoRelatedForCard<T extends FamilyCardLike>(
  card: T,
  allCards: T[],
  limit = 6,
): T[] {
  if (!card?.id || limit <= 0) return [];
  const byId = new Map(allCards.map((item) => [item.id, item]));
  const seen = new Set<string>([card.id]);
  const out: T[] = [];
  const push = (item: T | undefined): void => {
    if (!item || seen.has(item.id) || out.length >= limit) return;
    seen.add(item.id);
    out.push(item);
  };

  for (const id of card.related_ids ?? []) {
    push(byId.get(id));
  }
  const parentId = String(card.parent_id ?? '').trim();
  if (parentId) push(byId.get(parentId));
  for (const item of allCards) {
    if (String(item.parent_id ?? '').trim() === card.id) push(item);
  }

  const baseFold = foldTerm(card.term);
  if (baseFold && out.length < limit) {
    for (const item of allCards) {
      if (out.length >= limit) break;
      if (seen.has(item.id)) continue;
      if (isHighConfidenceRelated(baseFold, foldTerm(item.term))) {
        push(item);
      }
    }
  }
  return out;
}

/** 按第一条例句的影片名聚类，无出处归入「未关联影片」，保持组内原排序。 */
export function groupCardsByFilm<T extends { examples?: { source?: string }[] }>(
  cards: T[],
  extractFilm: (source?: string) => string,
): Array<{ film: string; cards: T[] }> {
  const groups = new Map<string, T[]>();
  for (const card of cards) {
    const raw = card.examples?.[0]?.source ?? '';
    const film = raw ? extractFilm(raw).trim() : '';
    const key = film || '未关联影片';
    const bucket = groups.get(key);
    if (bucket) bucket.push(card);
    else groups.set(key, [card]);
  }
  return Array.from(groups.entries(), ([film, items]) => ({ film, cards: items }));
}
