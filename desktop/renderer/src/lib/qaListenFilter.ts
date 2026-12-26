/**
 * 听写补漏分组与筛选纯函数（零 Svelte runes，供 `node --test` 直接单测）。
 */

export type ListenFilter = 'pending' | 'done' | 'all';
export type ListenGroup = 'miss' | 'low' | 'all';

export const DEFAULT_LISTEN_GROUP: ListenGroup = 'all';

export interface ListenItemLike {
  id: string;
  start?: number | string;
  kind?: string;
  group?: string;
}

export type ListenStatusMap = Record<string, { status?: string; resolution?: string } | undefined>;

export interface ListenSummary {
  listenTotal: number;
  missCount: number;
  lowCount: number;
  viewPending: number;
  viewDone: number;
  viewTotal: number;
}

export function listenGroupOf(item: ListenItemLike): 'miss' | 'low' {
  if (item.group === 'miss' || item.group === 'low') return item.group;
  return item.kind === 'coverage' || item.kind === 'ensemble' ? 'miss' : 'low';
}

export function resolveEffectiveListenGroup(
  requested: ListenGroup,
  missCount: number,
  lowCount: number,
): ListenGroup {
  if (missCount > 0 && lowCount === 0) return 'miss';
  return requested;
}

export function listenStatusOf(statuses: ListenStatusMap, id: string): string {
  return statuses[id]?.status ?? 'pending';
}

export function summarizeListenItems(
  items: readonly ListenItemLike[],
  statuses: ListenStatusMap,
  effectiveGroup: ListenGroup,
): ListenSummary {
  let missCount = 0;
  let lowCount = 0;
  let viewPending = 0;
  let viewDone = 0;
  let viewTotal = 0;

  for (const item of items) {
    const group = listenGroupOf(item);
    if (group === 'miss') missCount += 1;
    else lowCount += 1;

    if (effectiveGroup === 'all' || group === effectiveGroup) {
      viewTotal += 1;
      if (listenStatusOf(statuses, item.id) === 'pending') viewPending += 1;
      else viewDone += 1;
    }
  }

  return {
    listenTotal: items.length,
    missCount,
    lowCount,
    viewPending,
    viewDone,
    viewTotal,
  };
}

export function sortListenItems<T extends ListenItemLike>(
  items: readonly T[],
  statuses: ListenStatusMap,
): T[] {
  return [...items].sort((a, b) => {
    const sa = listenStatusOf(statuses, a.id) === 'pending' ? 0 : 1;
    const sb = listenStatusOf(statuses, b.id) === 'pending' ? 0 : 1;
    if (sa !== sb) return sa - sb;
    const ga = listenGroupOf(a) === 'miss' ? 0 : 1;
    const gb = listenGroupOf(b) === 'miss' ? 0 : 1;
    if (ga !== gb) return ga - gb;
    return Number(a.start ?? 0) - Number(b.start ?? 0);
  });
}

export function filterListenItems<T extends ListenItemLike>(
  items: readonly T[],
  statuses: ListenStatusMap,
  effectiveGroup: ListenGroup,
  listenFilter: ListenFilter,
): T[] {
  return items.filter((item) => {
    if (effectiveGroup !== 'all' && listenGroupOf(item) !== effectiveGroup) return false;
    const st = listenStatusOf(statuses, item.id);
    if (listenFilter === 'pending') return st === 'pending';
    if (listenFilter === 'done') return st !== 'pending';
    return true;
  });
}
