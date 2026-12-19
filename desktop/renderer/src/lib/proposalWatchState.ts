/**
 * 外部提案观察器的纯状态差分逻辑（无 Svelte rune 依赖，供单测直接导入）。
 *
 * 核心不变量：
 * 1. 首次建立基线（`seen === null`）不触发提示；
 * 2. 切换媒体 / 打开另一个工程（`mediaStem` 变化，含 `"" → "影片A"` 或 `"影片A" → "影片B"`）
 *    时只重建当前工程基线、绝不把目标工程磁盘上早已存在的历史提案当成「外部 Agent 刚提交」；
 * 3. 仅在同一 `mediaStem` 下出现新增或时间戳更新的提案时，才返回变更列表。
 */

export interface ProposalItemMeta {
  kind: string;
  lang: string;
  mtime: number;
  mtime_ns?: number;
}

export interface ProposalWatchSnapshot {
  mediaStem: string | null;
  seen: Map<string, number> | null;
}

export interface ProposalReconcileResult<T extends ProposalItemMeta> {
  next: ProposalWatchSnapshot;
  changed: T[];
  mediaSwitched: boolean;
}

export function createEmptyProposalSnapshot(): ProposalWatchSnapshot {
  return { mediaStem: null, seen: null };
}

export function proposalItemKey(item: { kind: string; lang: string }): string {
  return `${item.kind}:${item.lang || ''}`;
}

function versionOf(item: ProposalItemMeta): number {
  return typeof item.mtime_ns === 'number' && Number.isFinite(item.mtime_ns)
    ? item.mtime_ns
    : item.mtime;
}

export function reconcileProposalSnapshot<T extends ProposalItemMeta>(
  prev: ProposalWatchSnapshot,
  mediaStem: string,
  items: T[],
): ProposalReconcileResult<T> {
  const normalizedStem = String(mediaStem || '');
  const current = new Map(items.map((item) => [proposalItemKey(item), versionOf(item)]));

  if (prev.seen === null) {
    return {
      next: { mediaStem: normalizedStem, seen: current },
      changed: [],
      mediaSwitched: false,
    };
  }

  if (prev.mediaStem !== normalizedStem) {
    return {
      next: { mediaStem: normalizedStem, seen: current },
      changed: [],
      mediaSwitched: true,
    };
  }

  const changed = items.filter((item) => prev.seen?.get(proposalItemKey(item)) !== versionOf(item));
  return {
    next: { mediaStem: normalizedStem, seen: current },
    changed,
    mediaSwitched: false,
  };
}
