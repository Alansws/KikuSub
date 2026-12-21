/**
 * 统一工作区历史与里程碑存档状态（2026-12-20 从 store.svelte.ts 抽离）。
 */
import { api, type AgentTimelineEntry, type CueHistoryItem, type CueSnapshot } from './api';
import {
  createMilestone,
  deleteMilestone,
  isHistorySeqExpiredError,
  jumpCueHistoryBySeq,
  listMilestones,
  restoreMilestone,
  type MilestoneItem,
} from './historyApi';
import { registerProjectResetHook } from './projectLifecycle.svelte';

export type HistoryPanelTab = 'timeline' | 'milestones';
export type HistoryFilterMode = 'all' | 'agent' | 'milestone';

interface HistoryBridge {
  app: {
    connected: boolean;
    view: string;
    cues: { length: number };
    canUndo: boolean;
    canRedo: boolean;
    undoLabel: string;
    redoLabel: string;
    undoAt: number;
    redoAt: number;
  };
  play: {
    selected: number;
    selectNonce: number;
  };
  setView: (view: string) => void;
  applyCueSnapshot: (data: CueSnapshot, opts?: { applyClientState?: boolean }) => void;
  loadTranslations: () => Promise<unknown>;
  refreshQa: () => Promise<unknown>;
  scheduleDraftSave: () => void;
  resetExportCoalesce: () => void;
  clampSelectedIndex: (selected: number, count: number) => number;
  toast: (msg: string, tone?: 'info' | 'warn' | 'error') => void;
}

let bridge: HistoryBridge | null = null;
let syncWorkspaceCallback: (() => Promise<void>) | null = null;
let syncChaptersCallback: (() => Promise<unknown>) | null = null;

export function registerHistoryBridge(next: HistoryBridge): void {
  bridge = next;
}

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
  limit: 200,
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

export async function loadCueHistory(): Promise<void> {
  if (!bridge?.app.connected) return;
  cueHistory.loading = true;
  cueHistory.error = '';
  try {
    const data = await api.getCueHistory();
    cueHistory.items = data.items;
    cueHistory.cursor = data.cursor;
    cueHistory.cursorSeq = data.cursor_seq ?? 0;
    cueHistory.limit = data.limit ?? 200;
    bridge.app.canUndo = data.can_undo;
    bridge.app.canRedo = data.can_redo;
    bridge.app.undoLabel = data.undo_label;
    bridge.app.redoLabel = data.redo_label;
    bridge.app.undoAt = data.undo_at;
    bridge.app.redoAt = data.redo_at;
  } catch (err) {
    cueHistory.error = (err as Error).message;
  } finally {
    cueHistory.loading = false;
  }
}

export async function loadMilestones(): Promise<void> {
  if (!bridge?.app.connected) return;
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
  if (bridge && (bridge.app.view === 'lexicon' || bridge.app.view === 'style')) {
    bridge.setView('review');
  }
  if (opts?.tab) cueHistory.activeTab = opts.tab;
  if (opts?.filter) cueHistory.filter = opts.filter;
  cueHistory.open = true;
  await Promise.all([loadCueHistory(), loadMilestones()]);
}

async function afterWorkspaceJump(label: string, toastPrefix = '已回到'): Promise<void> {
  if (!bridge) return;
  await Promise.allSettled([
    bridge.loadTranslations(),
    bridge.refreshQa(),
    syncChaptersCallback ? syncChaptersCallback() : Promise.resolve(),
  ]);
  bridge.scheduleDraftSave();
  bridge.play.selected = bridge.clampSelectedIndex(bridge.play.selected, bridge.app.cues.length);
  bridge.play.selectNonce += 1;
  if (syncWorkspaceCallback) {
    await syncWorkspaceCallback().catch(() => {});
  }
  if (cueHistory.open) {
    await Promise.allSettled([loadCueHistory(), loadMilestones()]);
  }
  bridge.toast(`${toastPrefix}：${label}`);
}

export async function jumpCueHistory(index: number): Promise<void> {
  if (!bridge) return;
  bridge.resetExportCoalesce();
  try {
    const data = await api.jumpCueHistory(index);
    bridge.applyCueSnapshot(data, { applyClientState: true });
    await afterWorkspaceJump(data.label);
  } catch (err) {
    bridge.toast((err as Error).message, 'error');
  }
}

export async function createManualMilestone(title: string): Promise<boolean> {
  if (!bridge) return false;
  const clean = title.trim();
  if (!clean) return false;
  cueHistory.creatingMilestone = true;
  try {
    await createMilestone({ title: clean, kind: 'manual', category: 'manual' });
    await loadMilestones();
    if (syncWorkspaceCallback) {
      await syncWorkspaceCallback().catch(() => {});
    }
    bridge.toast(`已创建存档：${clean}`);
    return true;
  } catch (err) {
    bridge.toast((err as Error).message, 'error');
    return false;
  } finally {
    cueHistory.creatingMilestone = false;
  }
}

export async function restoreMilestoneById(milestoneId: string): Promise<void> {
  if (!bridge) return;
  bridge.resetExportCoalesce();
  try {
    const data = await restoreMilestone(milestoneId);
    bridge.applyCueSnapshot(data, { applyClientState: true });
    await afterWorkspaceJump(data.restored_milestone?.title || '存档', '已恢复存档');
  } catch (err) {
    bridge.toast((err as Error).message, 'error');
  }
}

export async function deleteMilestoneById(milestoneId: string): Promise<void> {
  if (!bridge) return;
  try {
    await deleteMilestone(milestoneId);
    cueHistory.milestones = cueHistory.milestones.filter((m) => m.id !== milestoneId);
    if (syncWorkspaceCallback) {
      await syncWorkspaceCallback().catch(() => {});
    }
  } catch (err) {
    bridge.toast((err as Error).message, 'error');
  }
}

export async function rollbackAgentEntry(entry: AgentTimelineEntry): Promise<void> {
  if (!bridge) return;
  bridge.resetExportCoalesce();
  try {
    if (entry.pre_history_seq != null) {
      try {
        const data = await jumpCueHistoryBySeq(entry.pre_history_seq);
        bridge.applyCueSnapshot(data, { applyClientState: true });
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
      bridge.applyCueSnapshot(data, { applyClientState: true });
      await afterWorkspaceJump(`「${entry.label}」之前`, '已通过存档回退到');
      return;
    }
    bridge.toast('该操作没有可回退的快照点', 'warn');
  } catch (err) {
    bridge.toast((err as Error).message, 'error');
  }
}
