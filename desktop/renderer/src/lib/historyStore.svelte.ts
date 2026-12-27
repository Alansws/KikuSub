/**
 * Layer 3 · 统一工作区历史与里程碑存档状态（Package 2A）。
 *
 * 直接静态依赖 L0–L2，已彻底删除 `registerHistoryBridge`。
 */
import { api, type AgentTimelineEntry, type CueHistoryItem } from './api';
import { applyCueSnapshot } from './cuesStore.svelte';
import { resetExportCoalesce } from './exportStore.svelte';
import {
  createMilestone,
  deleteMilestone,
  isHistorySeqExpiredError,
  jumpCueHistoryBySeq,
  listMilestones,
  restoreMilestone,
  type MilestoneItem,
} from './historyApi';
import { refreshQa } from './qaStore.svelte';
import { clampSelectedIndex } from './selection';
import {
  app,
  onHistoryDirty,
  play,
  registerProjectResetHook,
  scheduleDraftSave,
  setView,
  toast,
} from './state/kernel.svelte';
import { loadTranslations } from './translations.svelte';

export type HistoryPanelTab = 'timeline' | 'milestones';
export type HistoryFilterMode = 'all' | 'agent' | 'milestone';

let syncWorkspaceCallback: (() => Promise<void>) | null = null;
let syncChaptersCallback: (() => Promise<unknown>) | null = null;

export function registerHistorySyncCallback(fn: () => Promise<void>): void {
  syncWorkspaceCallback = fn;
}

export function registerHistoryChaptersCallback(fn: () => Promise<unknown>): void {
  syncChaptersCallback = fn;
}

export const cueHistory = $state({
  open: false,
  items: [] as CueHistoryItem[],
  cursor: -1,
  cursorSeq: 0,
  limit: 500,
  loading: false,
  error: '',
  milestones: [] as MilestoneItem[],
  milestonesLoading: false,
  milestonesError: '',
  creatingMilestone: false,
  activeTab: 'timeline' as HistoryPanelTab,
  filter: 'all' as HistoryFilterMode,
});

export function resetHistoryForDisconnect(): void {
  cueHistory.items = [];
  cueHistory.cursor = -1;
  cueHistory.cursorSeq = 0;
  cueHistory.open = false;
  cueHistory.milestones = [];
  cueHistory.milestonesError = '';
  cueHistory.creatingMilestone = false;
  cueHistory.activeTab = 'timeline';
  cueHistory.filter = 'all';
}

registerProjectResetHook(resetHistoryForDisconnect);
onHistoryDirty((force) => {
  if (force || cueHistory.open) void loadCueHistory();
});

export async function loadCueHistory(): Promise<void> {
  if (!app.connected) return;
  cueHistory.loading = true;
  cueHistory.error = '';
  try {
    const data = await api.getCueHistory();
    cueHistory.items = data.items;
    cueHistory.cursor = data.cursor;
    cueHistory.cursorSeq = data.cursor_seq ?? 0;
    cueHistory.limit = data.limit ?? 500;
    app.canUndo = data.can_undo;
    app.canRedo = data.can_redo;
    app.undoLabel = data.undo_label;
    app.redoLabel = data.redo_label;
    app.undoAt = data.undo_at;
    app.redoAt = data.redo_at;
  } catch (err) {
    cueHistory.error = (err as Error).message;
  } finally {
    cueHistory.loading = false;
  }
}

export async function loadMilestones(): Promise<void> {
  if (!app.connected) return;
  cueHistory.milestonesLoading = true;
  cueHistory.milestonesError = '';
  try {
    const data = await listMilestones();
    cueHistory.milestones = data.items;
  } catch (err) {
    cueHistory.milestonesError = (err as Error).message;
  } finally {
    cueHistory.milestonesLoading = false;
  }
}

export async function toggleCueHistory(open?: boolean): Promise<void> {
  const next = open ?? !cueHistory.open;
  cueHistory.open = next;
  if (next) {
    await Promise.all([loadCueHistory(), loadMilestones()]);
  }
}

export async function openHistoryPanel(opts?: {
  tab?: HistoryPanelTab;
  filter?: HistoryFilterMode;
}): Promise<void> {
  if (app.view === 'lexicon' || app.view === 'style') {
    setView('review');
  }
  if (opts?.tab) cueHistory.activeTab = opts.tab;
  if (opts?.filter) cueHistory.filter = opts.filter;
  cueHistory.open = true;
  await Promise.all([loadCueHistory(), loadMilestones()]);
}

async function afterWorkspaceJump(label: string, toastPrefix = '已回到'): Promise<void> {
  await Promise.allSettled([
    loadTranslations(),
    refreshQa(),
    syncChaptersCallback ? syncChaptersCallback() : Promise.resolve(),
  ]);
  scheduleDraftSave();
  play.selected = clampSelectedIndex(play.selected, app.cues.length);
  play.selectNonce += 1;
  if (syncWorkspaceCallback) {
    await syncWorkspaceCallback().catch(() => {});
  }
  if (cueHistory.open) {
    await Promise.allSettled([loadCueHistory(), loadMilestones()]);
  }
  toast(`${toastPrefix}：${label}`);
}

export async function jumpCueHistory(index: number): Promise<void> {
  resetExportCoalesce();
  try {
    const data = await api.jumpCueHistory(index);
    applyCueSnapshot(data, { applyClientState: true });
    await afterWorkspaceJump(data.label);
  } catch (err) {
    toast((err as Error).message, 'error');
  }
}

export async function createManualMilestone(title: string): Promise<boolean> {
  const clean = title.trim();
  if (!clean) return false;
  cueHistory.creatingMilestone = true;
  try {
    await createMilestone({ title: clean, kind: 'manual', category: 'manual' });
    await loadMilestones();
    if (syncWorkspaceCallback) {
      await syncWorkspaceCallback().catch(() => {});
    }
    toast(`已创建存档：${clean}`);
    return true;
  } catch (err) {
    toast((err as Error).message, 'error');
    return false;
  } finally {
    cueHistory.creatingMilestone = false;
  }
}

export async function restoreMilestoneById(milestoneId: string): Promise<void> {
  resetExportCoalesce();
  try {
    const data = await restoreMilestone(milestoneId);
    applyCueSnapshot(data, { applyClientState: true });
    await afterWorkspaceJump(data.restored_milestone?.title || '存档', '已恢复存档');
  } catch (err) {
    toast((err as Error).message, 'error');
  }
}

export async function deleteMilestoneById(milestoneId: string): Promise<void> {
  try {
    await deleteMilestone(milestoneId);
    cueHistory.milestones = cueHistory.milestones.filter((m) => m.id !== milestoneId);
    if (syncWorkspaceCallback) {
      await syncWorkspaceCallback().catch(() => {});
    }
  } catch (err) {
    toast((err as Error).message, 'error');
  }
}

export async function rollbackAgentEntry(entry: AgentTimelineEntry): Promise<void> {
  resetExportCoalesce();
  try {
    if (entry.pre_history_seq != null) {
      try {
        const data = await jumpCueHistoryBySeq(entry.pre_history_seq);
        applyCueSnapshot(data, { applyClientState: true });
        await afterWorkspaceJump(`「${entry.label}」之前`, '已回退到');
        return;
      } catch (err) {
        if (!isHistorySeqExpiredError(err) || !entry.milestone_id) {
          throw err;
        }
      }
    }
    if (entry.milestone_id) {
      const data = await restoreMilestone(entry.milestone_id);
      applyCueSnapshot(data, { applyClientState: true });
      await afterWorkspaceJump(`「${entry.label}」之前`, '已通过存档回退到');
      return;
    }
    toast('该操作没有可回退的快照点', 'warn');
  } catch (err) {
    toast((err as Error).message, 'error');
  }
}
