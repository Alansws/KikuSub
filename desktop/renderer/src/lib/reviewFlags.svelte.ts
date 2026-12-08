/**
 * 疑难句标记的动作层（2026-12-08）。
 *
 * 语义固定：人工「待回听 / 低把握」的回顾状态，**不改字幕文本**、不冒充模型
 * 置信度、不自动转写。状态在 `app.uncertain`（服务端快照的一部分），与字幕
 * 共用同一条 50 步历史，所以每一次标记 / 取消都是「一步 ⌘Z」。
 *
 * 纯计算在 `lib/reviewFlags.ts`；这里只负责请求、导航与 toast。放在独立文件
 * 而不是 `store.svelte.ts`，是为了不再给那个 3000 行文件增加行数（红线 11）。
 */
import { api } from './api';
import { app, applyCueSnapshot, jumpToCue, play, toast } from './store.svelte';
import { flaggedCount, flaggedRows, stepFlaggedRow } from './reviewFlags';

/** 核对台的「只看疑难句」筛选开关（视图状态，不落盘、不进历史）。 */
export const flagFilter = $state({
  /** 只看疑难句。关掉 = 回到全量列表。 */
  only: false,
  /** 正在标记 / 取消（按钮防抖）。 */
  busy: false,
});

/** 当前表的有效疑难句数（只算还存在的句子）。 */
export function currentFlagCount(): number {
  return flaggedCount(app.cues, app.uncertain);
}

/** 当前句是不是疑难句。 */
export function currentIsFlagged(): boolean {
  const cue = app.cues[play.selected];
  if (!cue?.id) return false;
  return app.uncertain.some((item) => item.id === cue.id);
}

/** 切换当前句的疑难标记（一次操作 = 一步历史）。 */
export async function toggleCurrentFlag(): Promise<boolean> {
  const index = play.selected;
  const cue = app.cues[index];
  if (!cue) {
    toast('先选一条字幕再标记', 'warn');
    return false;
  }
  if (!app.connected) {
    toast('内核还在启动，稍后再标记', 'warn');
    return false;
  }
  if (flagFilter.busy) return false;
  flagFilter.busy = true;
  try {
    const data = await api.toggleUncertain({ index, cue_id: cue.id ?? '' });
    applyCueSnapshot(data);
    toast(
      data.flagged
        ? `第 ${index + 1} 句已标记为待回听（⌘Z 可撤回）`
        : `第 ${index + 1} 句的疑难标记已取消（⌘Z 可撤回）`,
    );
    return data.flagged;
  } catch (err) {
    toast((err as Error).message, 'error');
    return false;
  } finally {
    flagFilter.busy = false;
  }
}

/** 按 id 整组替换（「清除全部」走这里，一次历史）。 */
export async function setFlaggedCueIds(cueIds: string[], label: string) {
  if (!app.connected) return;
  try {
    const data = await api.setUncertain({ cue_ids: cueIds, label });
    applyCueSnapshot(data);
  } catch (err) {
    toast((err as Error).message, 'error');
  }
}

/** 清除全部疑难标记。 */
export async function clearAllFlags() {
  if (!app.uncertain.length) {
    toast('当前没有疑难标记');
    return;
  }
  await setFlaggedCueIds([], '清除全部疑难句标记');
  toast('已清除全部疑难标记（⌘Z 可撤回）');
}

/** 在标记句之间跳转（环形）：`delta=+1` 下一条、`-1` 上一条。 */
export function stepFlag(delta: number): number {
  const rows = flaggedRows(app.cues, app.uncertain);
  if (!rows.length) {
    toast('还没有疑难句：按「标记」把需要回听的句子标出来', 'warn');
    return -1;
  }
  const target = stepFlaggedRow(app.cues, app.uncertain, play.selected, delta);
  if (target < 0) return -1;
  jumpToCue(target);
  return target;
}

/** 打开「只看疑难句」筛选；没有标记时给出可读提示而不是切到空表。 */
export function enableFlagFilter(): boolean {
  if (!currentFlagCount()) {
    toast('还没有疑难句：先给需要回听的句子打标记', 'warn');
    return false;
  }
  flagFilter.only = true;
  return true;
}

export function disableFlagFilter() {
  flagFilter.only = false;
}

export function toggleFlagFilter() {
  if (flagFilter.only) disableFlagFilter();
  else enableFlagFilter();
}
