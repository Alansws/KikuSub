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
import { api, type UncertainFlag } from './api';
import { registerProjectResetHook } from './projectLifecycle.svelte';
import { app, applyCueSnapshot, jumpToCue, play, toast } from './store.svelte';
import { flaggedCount, flaggedRows, stepFlaggedRow } from './reviewFlags';

/** 核对台的「只看疑难句」筛选开关（视图状态，不落盘、不进历史）。 */
export const flagFilter = $state({
  /** 只看疑难句。关掉 = 回到全量列表。 */
  only: false,
  /** 正在标记 / 取消（按钮防抖）。 */
  busy: false,
});

/** 右键菜单触发的疑难备注编辑浮层状态。 */
let notePopoverState = $state<{
  cueId: string;
  index: number;
  note: string;
  x: number;
  y: number;
} | null>(null);

export function getNotePopover() {
  return notePopoverState;
}

export function openNotePopover(cueId: string, index: number, note: string, x: number, y: number) {
  notePopoverState = { cueId, index, note, x, y };
}

export function closeNotePopover() {
  notePopoverState = null;
}

/** 疑难句悬停复核卡状态（延迟 ~150ms 打开，防误触）。 */
let uncertainHoverState = $state<{
  flag: UncertainFlag | null;
  anchorEl: HTMLElement | null;
}>({ flag: null, anchorEl: null });

let hoverOpenTimer: ReturnType<typeof setTimeout> | null = null;
let hoverCloseTimer: ReturnType<typeof setTimeout> | null = null;

function cancelHoverTimers() {
  if (hoverOpenTimer) {
    clearTimeout(hoverOpenTimer);
    hoverOpenTimer = null;
  }
  if (hoverCloseTimer) {
    clearTimeout(hoverCloseTimer);
    hoverCloseTimer = null;
  }
}

export function getUncertainHover() {
  return uncertainHoverState;
}

export function scheduleUncertainHoverOpen(flag: UncertainFlag, anchorEl: HTMLElement) {
  cancelHoverTimers();
  hoverOpenTimer = setTimeout(() => {
    uncertainHoverState = { flag, anchorEl };
  }, 150);
}

export function scheduleUncertainHoverClose() {
  cancelHoverTimers();
  hoverCloseTimer = setTimeout(() => {
    uncertainHoverState = { flag: null, anchorEl: null };
  }, 120);
}

export function cancelUncertainHoverClose() {
  if (hoverCloseTimer) {
    clearTimeout(hoverCloseTimer);
    hoverCloseTimer = null;
  }
}

export function clearUncertainHover() {
  cancelHoverTimers();
  uncertainHoverState = { flag: null, anchorEl: null };
}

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

/** 切换指定行的疑难标记（一次操作 = 一步历史）。 */
export async function toggleFlagAt(index: number): Promise<boolean> {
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
    if (flagFilter.only && currentFlagCount() === 0) resetFlagFilter();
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
    if (flagFilter.only && currentFlagCount() === 0) resetFlagFilter();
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

/** 保存疑难句人工备注（一次操作 = 一步历史）。 */
export async function saveFlagNote(cueId: string, note: string): Promise<boolean> {
  if (!app.connected) {
    toast('内核还在启动，稍后再试', 'warn');
    return false;
  }
  try {
    const data = await api.patchUncertain(cueId, { note });
    applyCueSnapshot(data);
    toast('已保存疑难备注（⌘Z 可撤回）');
    return true;
  } catch (err) {
    toast((err as Error).message, 'error');
    return false;
  }
}

/** 一键验收所有已复核（绿旗）疑难句（保留黄旗和红旗，⌘Z 可撤回）。 */
export async function acceptAllReviewedFlags(): Promise<number> {
  if (!app.connected) return 0;
  try {
    const data = await api.acceptReviewedUncertain();
    applyCueSnapshot(data);
    if (flagFilter.only && currentFlagCount() === 0) resetFlagFilter();
    if (data.removed > 0) {
      toast(`已验收 ${data.removed} 条疑难句（⌘Z 可撤回）`);
    }
    return data.removed;
  } catch (err) {
    toast((err as Error).message, 'error');
    return 0;
  }
}

/** 清除全部疑难标记。 */
export async function clearAllFlags() {
  if (!app.uncertain.length) {
    toast('当前没有疑难标记');
    return;
  }
  await setFlaggedCueIds([], '清除全部疑难句标记');
  resetFlagFilter();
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

/**
 * 「进出疑难筛选之前，用户正在看哪一句」。
 *
 * 进筛选时当前句多半不是标记句，退出筛选后要能回到它，而不是回到第 1 条
 * （2026-12-09 用户报障）。
 */
let pinnedCue = -1;

/** 打开「只看疑难句」筛选；没有标记时给出可读提示而不是切到空表。 */
export function enableFlagFilter(): boolean {
  if (!currentFlagCount()) {
    toast('还没有疑难句：先给需要回听的句子打标记', 'warn');
    return false;
  }
  if (flagFilter.only) return true;
  flagFilter.only = true;
  pinnedCue = play.selected >= 0 ? play.selected : -1;
  return true;
}

export function disableFlagFilter() {
  flagFilter.only = false;
}

/** 复位筛选状态与锚点（用于换片、清空全部、或标记归零自动退出）。 */
export function resetFlagFilter() {
  flagFilter.only = false;
  pinnedCue = -1;
  notePopoverState = null;
  clearUncertainHover();
}

/** 当筛选投影因标记归零而自动退出时，同步复位 `flagFilter.only` 与 `pinnedCue`。 */
export function syncFlagFilterProjection(filtered: boolean) {
  if (flagFilter.only && !filtered) resetFlagFilter();
}

export function toggleFlagFilter() {
  if (flagFilter.only) disableFlagFilter();
  else enableFlagFilter();
}

/**
 * 筛选进出后的**重新定位**（2026-12-09 修用户报障）。
 *
 * 报障：在表头那枚疑难胶囊 / 右键菜单里点开「只看疑难句」，再用同一个入口退出，
 * 列表总是回到第 1 条，回不到刚才那一条；而且之后在波形上点那条字幕，底部表格
 * 也不跟过去——得先点旁边一条、再点回来才会跳。
 *
 * 两个症状是同一处「行号投影换血」造成的：
 * 1. 筛选开 / 关会把表格的**行号映射整个换掉**（筛选态只渲染标记句）。退出后
 *    `scrollTop` 还停在筛选列表的位置，没有任何人重新定位，于是看到的是顶部第 1 条；
 * 2. 视图里的 `lastRevealed` 去重锚点还记着旧投影下的那一句，之后播放头落到同一句时
 *    `first === lastRevealed` 直接 return，滚动被静默吞掉——必须换一句再换回来才会
 *    重新触发，正是用户描述的操作序列。
 *
 * 修法分两半：视图那边作废去重锚点并调这里；这里负责「按当前句重新选中」。
 * 进筛选时若当前句不是标记句，落到**离它最近**的一条标记句，列表里始终有高亮行。
 */
export function refocusAfterFlagFilter(): number {
  const cues = app.cues;
  if (!cues.length) return -1;
  const current = play.selected;
  // 出筛选：用进筛选前钉住的那一句（钉住值要留到这一刻才消费）。
  // 进筛选：目标取当前句；它多半不是标记句，下面会落到最近的一条。
  let target = !flagFilter.only && pinnedCue >= 0 ? pinnedCue : current;
  if (!flagFilter.only) pinnedCue = -1;
  if (flagFilter.only) {
    const rows = flaggedRows(cues, app.uncertain);
    if (!rows.length) return -1;
    if (!rows.includes(target)) {
      target = rows.reduce(
        (best, row) => (Math.abs(row - target) < Math.abs(best - target) ? row : best),
        rows[0],
      );
    }
  }
  if (target < 0 || target >= cues.length) return -1;
  play.selected = target;
  // 自增让视图的「程序化选中」effect 绕过 lastRevealed 去重，强制滚到目标行。
  play.selectNonce += 1;
  return target;
}

registerProjectResetHook(resetFlagFilter);
