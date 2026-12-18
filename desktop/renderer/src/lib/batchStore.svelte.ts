/**
 * 多文件串行批量处理队列前端状态（Phase 8）。
 *
 * 通过 `/api/batch*` 与后端同步，并订阅 `/ws/workspace` 的 `batch_changed` 事件实时刷新。
 */

import { req } from './api';
import type {
  BatchEnqueueRequest,
  BatchEnqueueResponse,
  BatchItemView,
  BatchProbeItem,
  BatchProbeResponse,
  BatchRemoveResponse,
  BatchSnapshotResponse,
  BatchUpdateRequest,
} from './api.gen';
import { onWorkspaceEvent } from './workspaceSocket.svelte';

export type BatchStep = 'transcribe' | 'polish' | 'translate' | 'export';

export const BATCH_STEP_LABELS: Record<BatchStep, string> = {
  transcribe: '转录',
  polish: '润色',
  translate: '翻译',
  export: '导出',
};

export const batchState = $state<{
  paused: boolean;
  runningId: string;
  counts: { total: number; queued: number; running: number; done: number; failed: number };
  items: BatchItemView[];
  stagedItems: BatchProbeItem[];
  drawerOpen: boolean;
  loading: boolean;
  probing: boolean;
  busy: boolean;
  error: string;
}>({
  paused: false,
  runningId: '',
  counts: { total: 0, queued: 0, running: 0, done: 0, failed: 0 },
  items: [],
  stagedItems: [],
  drawerOpen: false,
  loading: false,
  probing: false,
  busy: false,
  error: '',
});

let unsubSocket: (() => void) | null = null;

function applySnapshot(snap: BatchSnapshotResponse): void {
  batchState.paused = Boolean(snap.paused);
  batchState.runningId = snap.running_id ?? '';
  batchState.counts = {
    total: snap.counts?.total ?? 0,
    queued: snap.counts?.queued ?? 0,
    running: snap.counts?.running ?? 0,
    done: snap.counts?.done ?? 0,
    failed: snap.counts?.failed ?? 0,
  };
  batchState.items = Array.isArray(snap.items) ? snap.items : [];
}

export function initBatchSync(): () => void {
  if (unsubSocket) return unsubSocket;
  unsubSocket = onWorkspaceEvent((ev) => {
    if (ev.type === 'batch_changed') {
      void refreshBatch();
    } else if (ev.type === 'connected') {
      void refreshBatch();
    }
  });
  void refreshBatch();
  return () => {
    unsubSocket?.();
    unsubSocket = null;
  };
}

export async function refreshBatch(): Promise<void> {
  batchState.loading = true;
  try {
    const snap = await req<BatchSnapshotResponse>('/api/batch');
    applySnapshot(snap);
    batchState.error = '';
  } catch (err) {
    batchState.error = (err as Error).message || '读取批量队列失败';
  } finally {
    batchState.loading = false;
  }
}

export async function enqueueBatch(payload: BatchEnqueueRequest): Promise<BatchItemView[]> {
  batchState.busy = true;
  try {
    const res = await req<BatchEnqueueResponse>('/api/batch/enqueue', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
    applySnapshot(res.snapshot);
    batchState.drawerOpen = true;
    batchState.error = '';
    return res.added;
  } finally {
    batchState.busy = false;
  }
}

export async function retryBatchItem(itemId: string, startPaused = false): Promise<void> {
  batchState.busy = true;
  try {
    await req<BatchItemView>(`/api/batch/${encodeURIComponent(itemId)}/retry`, {
      method: 'POST',
      body: JSON.stringify({ start_paused: startPaused }),
    });
    await refreshBatch();
  } finally {
    batchState.busy = false;
  }
}

export async function removeBatchItem(itemId: string): Promise<void> {
  batchState.busy = true;
  try {
    const res = await req<BatchRemoveResponse>(`/api/batch/${encodeURIComponent(itemId)}`, {
      method: 'DELETE',
    });
    applySnapshot(res.snapshot);
  } finally {
    batchState.busy = false;
  }
}

export async function pauseBatch(): Promise<void> {
  batchState.busy = true;
  try {
    const snap = await req<BatchSnapshotResponse>('/api/batch/pause', { method: 'POST' });
    applySnapshot(snap);
  } finally {
    batchState.busy = false;
  }
}

export async function resumeBatch(): Promise<void> {
  batchState.busy = true;
  try {
    const snap = await req<BatchSnapshotResponse>('/api/batch/resume', { method: 'POST' });
    applySnapshot(snap);
  } finally {
    batchState.busy = false;
  }
}

export async function probeBatchPaths(paths: string[]): Promise<BatchProbeItem[]> {
  const cleaned = paths.map((p) => p.trim()).filter(Boolean);
  if (!cleaned.length) return [];
  const res = await req<BatchProbeResponse>('/api/batch/probe', {
    method: 'POST',
    body: JSON.stringify({ media_paths: cleaned }),
  });
  return Array.isArray(res.items) ? res.items : [];
}

export async function reorderBatch(orderedIds: string[]): Promise<void> {
  batchState.busy = true;
  try {
    const snap = await req<BatchSnapshotResponse>('/api/batch/reorder', {
      method: 'POST',
      body: JSON.stringify({ ordered_ids: orderedIds }),
    });
    applySnapshot(snap);
  } finally {
    batchState.busy = false;
  }
}

export async function clearFinishedBatch(): Promise<void> {
  batchState.busy = true;
  try {
    const snap = await req<BatchSnapshotResponse>('/api/batch/clear-finished', {
      method: 'POST',
    });
    applySnapshot(snap);
  } finally {
    batchState.busy = false;
  }
}

export async function clearFailedBatch(): Promise<void> {
  batchState.busy = true;
  try {
    const snap = await req<BatchSnapshotResponse>('/api/batch/clear-failed', {
      method: 'POST',
    });
    applySnapshot(snap);
  } finally {
    batchState.busy = false;
  }
}

export async function applyBatchConfigToPending(
  patch: BatchUpdateRequest,
): Promise<void> {
  batchState.busy = true;
  try {
    const snap = await req<BatchSnapshotResponse>('/api/batch/apply-config', {
      method: 'POST',
      body: JSON.stringify(patch),
    });
    applySnapshot(snap);
  } finally {
    batchState.busy = false;
  }
}

export async function retryFailedBatch(startPaused = false): Promise<void> {
  batchState.busy = true;
  try {
    const snap = await req<BatchSnapshotResponse>('/api/batch/retry-failed', {
      method: 'POST',
      body: JSON.stringify({ start_paused: startPaused }),
    });
    applySnapshot(snap);
  } finally {
    batchState.busy = false;
  }
}

export async function updateBatchItem(itemId: string, patch: BatchUpdateRequest): Promise<BatchItemView> {
  batchState.busy = true;
  try {
    const updated = await req<BatchItemView>(`/api/batch/${encodeURIComponent(itemId)}`, {
      method: 'PATCH',
      body: JSON.stringify(patch),
    });
    await refreshBatch();
    return updated;
  } finally {
    batchState.busy = false;
  }
}

export function openBatchModal(): void {
  batchState.drawerOpen = true;
  void refreshBatch();
}

export function closeBatchModal(): void {
  batchState.drawerOpen = false;
}

export function toggleBatchModal(): void {
  if (batchState.drawerOpen) {
    closeBatchModal();
  } else {
    openBatchModal();
  }
}

export function toggleBatchDrawer(): void {
  toggleBatchModal();
}

export function closeBatchDrawer(): void {
  closeBatchModal();
}

export async function addStagedBatchPaths(paths: string[]): Promise<void> {
  const existing = new Set(batchState.stagedItems.map((it) => it.path));
  const uniqueNew: string[] = [];
  for (const raw of paths) {
    const p = raw.trim();
    if (!p || existing.has(p) || uniqueNew.includes(p)) continue;
    uniqueNew.push(p);
  }
  if (!uniqueNew.length) return;

  batchState.probing = true;
  try {
    const probed = await probeBatchPaths(uniqueNew);
    const currentSet = new Set(batchState.stagedItems.map((it) => it.path));
    const additions = probed.filter((it) => !currentSet.has(it.path));
    if (additions.length) {
      batchState.stagedItems = [...batchState.stagedItems, ...additions];
    }
  } catch {
    // 若探测请求异常，退化为本地文件名占位，确保不丢用户选择的文件
    const currentSet = new Set(batchState.stagedItems.map((it) => it.path));
    const fallback: BatchProbeItem[] = uniqueNew
      .filter((p) => !currentSet.has(p))
      .map((p) => ({
        path: p,
        title: p.split(/[\\/]/).pop() || p,
        size: 0,
        duration: 0,
        exists: true,
        error: '',
      }));
    if (fallback.length) {
      batchState.stagedItems = [...batchState.stagedItems, ...fallback];
    }
  } finally {
    batchState.probing = false;
  }
}

export async function stageBatchPathsAndOpen(paths: string[]): Promise<void> {
  openBatchModal();
  await addStagedBatchPaths(paths);
}

export function removeStagedBatchPath(path: string): void {
  batchState.stagedItems = batchState.stagedItems.filter((it) => it.path !== path);
}

export function moveStagedBatchPath(index: number, delta: number): void {
  const next = index + delta;
  if (index < 0 || index >= batchState.stagedItems.length) return;
  if (next < 0 || next >= batchState.stagedItems.length) return;
  const copy = [...batchState.stagedItems];
  const [moved] = copy.splice(index, 1);
  copy.splice(next, 0, moved);
  batchState.stagedItems = copy;
}

export function clearStagedBatchItems(): void {
  batchState.stagedItems = [];
}
