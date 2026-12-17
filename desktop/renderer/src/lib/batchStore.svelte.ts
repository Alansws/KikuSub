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
  BatchRemoveResponse,
  BatchSnapshotResponse,
} from './api.gen';
import { onWorkspaceEvent } from './workspaceSocket.svelte';

export type BatchStep = 'transcribe' | 'polish' | 'reshape' | 'translate' | 'export';

export const BATCH_STEP_LABELS: Record<BatchStep, string> = {
  transcribe: '转录',
  polish: '润色',
  reshape: '重排',
  translate: '翻译',
  export: '导出',
};

export const batchState = $state<{
  paused: boolean;
  runningId: string;
  counts: { total: number; queued: number; running: number; done: number; failed: number };
  items: BatchItemView[];
  stagedPaths: string[];
  drawerOpen: boolean;
  loading: boolean;
  busy: boolean;
  error: string;
}>({
  paused: false,
  runningId: '',
  counts: { total: 0, queued: 0, running: 0, done: 0, failed: 0 },
  items: [],
  stagedPaths: [],
  drawerOpen: false,
  loading: false,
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

export async function retryBatchItem(itemId: string): Promise<void> {
  batchState.busy = true;
  try {
    await req<BatchItemView>(`/api/batch/${encodeURIComponent(itemId)}/retry`, {
      method: 'POST',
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

export function toggleBatchDrawer(): void {
  batchState.drawerOpen = !batchState.drawerOpen;
  if (batchState.drawerOpen) {
    void refreshBatch();
  }
}

export function closeBatchDrawer(): void {
  batchState.drawerOpen = false;
}

export function setStagedBatchPaths(paths: string[]): void {
  batchState.stagedPaths = paths.filter((p) => Boolean(p && p.trim()));
}

export function clearStagedBatchPaths(): void {
  batchState.stagedPaths = [];
}
