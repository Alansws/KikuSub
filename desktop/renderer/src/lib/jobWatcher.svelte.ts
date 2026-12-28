/**
 * Layer 1 · 通用 SSE 任务监听驱动（Package 2A）。
 *
 * 只依赖 Layer 0 `kernel.svelte.ts` 与 `api` / `backgroundJobs` / `dockTask`。
 * 导出与转写各自通过 `hooks` 回调注入领域状态更新，不再反向依赖 `exportStore` 或 `cuesStore`。
 */

import { api, logEvent, type JobEvent, type JobSnapshot } from './api';
import { removeBackgroundJob, upsertBackgroundJob } from './backgroundJobs.svelte';
import { applyJobProgress } from './dockTask';
import { getActiveProjectId } from './projectApi';
import { app, toast } from './state/kernel.svelte';

export type WatchedJobKind = 'transcribe' | 'proxy' | 'export';

export interface WatchJobHooks {
  /** 仅导出任务使用：过滤非当前导出任务的陈旧事件。 */
  shouldAccept?: (jobId: string) => boolean;
  onProgress?: (ev: JobEvent) => void;
  onDone?: (job: JobSnapshot, ev: JobEvent) => Promise<void> | void;
  onError?: (ev: JobEvent) => void;
  onCancelled?: (ev: JobEvent) => void;
}

const activeStreams = new Map<string, { kind: WatchedJobKind; unsub: () => void }>();

export function cancelAllJobStreams(): void {
  for (const entry of activeStreams.values()) entry.unsub();
  activeStreams.clear();
}

export async function cancelJob(): Promise<void> {
  if (!app.job?.id) return;
  try {
    await api.cancelJob(app.job.id);
    toast('已发送打断指令', 'warn');
  } catch (err) {
    toast((err as Error).message, 'error');
  }
}

export function watchJob(
  initial: JobSnapshot,
  kind: WatchedJobKind,
  hooks: WatchJobHooks = {},
): () => void {
  const jobProjectId = initial.project_id || getActiveProjectId();
  app.job = initial;
  app.jobKind = kind;

  for (const [id, entry] of Array.from(activeStreams.entries())) {
    if (entry.kind === kind) {
      entry.unsub();
      activeStreams.delete(id);
    }
  }

  let unsub: () => void = () => {};
  const cleanup = () => {
    if (activeStreams.get(initial.id)?.unsub === unsub) {
      activeStreams.delete(initial.id);
    }
    unsub();
  };

  unsub = api.streamJob(
    initial.id,
    async (ev) => {
      if (ev.type === 'done' || ev.type === 'error' || ev.type === 'cancelled') {
        cleanup();
      }
      const isActive = !jobProjectId || getActiveProjectId() === jobProjectId;
      if (!isActive) {
        const label = initial.media_name || ev.job?.media_name || '后台工程';
        if (ev.type === 'done' || ev.type === 'error' || ev.type === 'cancelled') {
          removeBackgroundJob(initial.id);
          const kindName = kind === 'export' ? '导出' : kind === 'proxy' ? '代理压制' : '转写';
          if (ev.type === 'done') toast(`「${label}」${kindName}已完成`);
          else if (ev.type === 'cancelled') toast(`「${label}」${kindName}已取消`, 'warn');
          else toast(`「${label}」${kindName}失败`, 'error');
        } else {
          upsertBackgroundJob({
            id: initial.id,
            project_id: jobProjectId,
            media_name: label,
            media_path: initial.media_path || ev.job?.media_path || '',
            kind,
            slot: ev.job?.slot ?? 'compute',
            status: ev.job?.status || 'running',
            percent: Number(ev.percent ?? ev.job?.percent ?? 0),
            stage: String(ev.stage ?? ev.job?.stage ?? ''),
            eta_s: ev.job?.eta_s ?? null,
          });
        }
        return;
      }

      if (hooks.shouldAccept && !hooks.shouldAccept(initial.id)) return;
      if (ev.job) app.job = ev.job;
      if (ev.type === 'progress' && (kind === 'transcribe' || kind === 'proxy') && app.job) {
        app.job = applyJobProgress(app.job, ev);
      }

      hooks.onProgress?.(ev);

      if (ev.type === 'done') {
        if (ev.job) await hooks.onDone?.(ev.job, ev);
        logEvent('info', 'job-done', `${kind} ${ev.job?.id ?? ''}`, {
          cue_count: ev.job?.result?.cue_count,
          applied: ev.job?.result?.applied,
          elapsed: ev.job?.elapsed,
        });
      }
      if (ev.type === 'error') {
        app.qaFillId = '';
        hooks.onError?.(ev);
        toast(
          kind === 'transcribe' ? '转写引擎异常中断，详情见任务报告' : `处理失败：${ev.message || ''}`,
          'error',
        );
        logEvent('error', 'job-failed', `${kind} ${ev.job?.id ?? ''}`, ev.message);
      }
      if (ev.type === 'cancelled') {
        app.qaFillId = '';
        hooks.onCancelled?.(ev);
        toast('任务已取消', 'warn');
        logEvent('warn', 'job-cancelled', `${kind} ${ev.job?.id ?? ''}`);
      }
    },
    () => {
      if (activeStreams.get(initial.id)?.unsub === unsub) {
        activeStreams.delete(initial.id);
      }
    },
  );
  activeStreams.set(initial.id, { kind, unsub });
  return unsub;
}
