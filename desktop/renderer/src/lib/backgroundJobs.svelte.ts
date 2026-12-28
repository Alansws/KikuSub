/**
 * 跨工程后台任务状态（Phase 4 · Step 4.4）。
 *
 * 仅记录非当前 GUI 活跃工程（`project_id !== getActiveProjectId()`）正在执行的
 * 后台长任务，供底部 `StatusBar.svelte` 展示紧凑胶囊并支持一键切回。
 */

import type { JobEvent } from './api';
import { getActiveProjectId } from './projectApi';
import { toast } from './state/kernel.svelte';

export interface BackgroundJobItem {
  id: string;
  project_id: string;
  media_name: string;
  media_path: string;
  kind: string;
  slot?: 'compute' | 'io';
  status: string;
  percent: number;
  stage: string;
  eta_s?: number | null;
}

export const backgroundJobs = $state<{ items: BackgroundJobItem[] }>({
  items: [],
});

const TERMINAL_STATUSES = new Set(['done', 'error', 'cancelled']);

export function upsertBackgroundJob(job: BackgroundJobItem): void {
  const pid = String(job.project_id || '').trim();
  const activePid = getActiveProjectId();
  if (pid && activePid && pid === activePid) {
    removeBackgroundJob(pid);
    return;
  }
  if (TERMINAL_STATUSES.has(String(job.status || '').toLowerCase())) {
    removeBackgroundJob(job.id || pid);
    return;
  }
  const idx = backgroundJobs.items.findIndex((it) =>
    job.id ? it.id === job.id : Boolean(pid && it.project_id === pid && it.slot === job.slot),
  );
  if (idx >= 0) {
    backgroundJobs.items[idx] = { ...backgroundJobs.items[idx], ...job };
  } else {
    backgroundJobs.items = [...backgroundJobs.items, job];
  }
}

export function removeBackgroundJob(projectOrJobId: string): void {
  const key = String(projectOrJobId || '').trim();
  if (!key) return;
  const next = backgroundJobs.items.filter(
    (it) => it.project_id !== key && it.id !== key,
  );
  if (next.length !== backgroundJobs.items.length) {
    backgroundJobs.items = next;
  }
}

export function syncBackgroundJobsFromStatus(
  raw: Array<Record<string, any>> | undefined,
): void {
  if (!Array.isArray(raw) || raw.length === 0) {
    if (backgroundJobs.items.length > 0) backgroundJobs.items = [];
    return;
  }
  const activePid = getActiveProjectId();
  const next: BackgroundJobItem[] = [];
  for (const it of raw) {
    if (!it || typeof it !== 'object') continue;
    const pid = String(it.project_id || '');
    if (pid && activePid && pid === activePid) continue;
    const status = String(it.status || 'running');
    if (TERMINAL_STATUSES.has(status.toLowerCase())) continue;
    next.push({
      id: String(it.job_id || it.id || ''),
      project_id: pid,
      media_name: String(it.media_name || ''),
      media_path: String(it.media_path || ''),
      kind: String(it.kind || ''),
      slot: it.slot === 'io' ? 'io' : it.slot === 'compute' ? 'compute' : undefined,
      status,
      percent: Number(it.percent ?? 0),
      stage: String(it.stage || ''),
      eta_s: typeof it.eta_s === 'number' ? it.eta_s : null,
    });
  }
  backgroundJobs.items = next;
}

export function resetBackgroundJobs(): void {
  if (backgroundJobs.items.length > 0) {
    backgroundJobs.items = [];
  }
}

export function handleBackgroundJobEvent(
  ev: JobEvent,
  meta: {
    id: string;
    projectId: string;
    kind: string;
    kindLabel: string;
    mediaName?: string;
    mediaPath?: string;
    slot?: 'compute' | 'io';
    onTerminal?: () => void;
  },
): void {
  const terminal = ev.type === 'done' || ev.type === 'error' || ev.type === 'cancelled';
  if (!terminal) {
    upsertBackgroundJob({
      id: meta.id,
      project_id: meta.projectId,
      media_name: meta.mediaName || ev.job?.media_name || '后台工程',
      media_path: meta.mediaPath || ev.job?.media_path || '',
      kind: meta.kind,
      slot: meta.slot,
      status: String(ev.job?.status || (ev.type === 'cancelling' ? 'cancelling' : 'running')),
      percent: Number(ev.percent ?? ev.job?.percent ?? 0),
      stage: String(ev.stage ?? ev.job?.stage ?? ''),
      eta_s: ev.job?.eta_s ?? null,
    });
    return;
  }
  removeBackgroundJob(meta.id);
  meta.onTerminal?.();
  const label = meta.mediaName || ev.job?.media_name || '后台工程';
  if (ev.type === 'done') toast(`「${label}」${meta.kindLabel}已完成`);
  else if (ev.type === 'cancelled') toast(`「${label}」${meta.kindLabel}已取消`, 'warn');
  else toast(`「${label}」${meta.kindLabel}失败`, 'error');
}
