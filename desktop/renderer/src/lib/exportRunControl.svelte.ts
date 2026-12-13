/**
 * 编码中的暂停 / 恢复（2026-12-13 E7）。
 *
 * 后端对 ffmpeg 子进程发 `SIGSTOP` / `SIGCONT`（`core/procutil.py::pause_process`），
 * 暂停时长从均帧与 ETA 的分母里扣掉，所以「暂停 10 分钟再继续」不会让剩余时间崩掉。
 *
 * 这里只做两件事：调接口、把失败原因说出来。状态**不在这里存**——暂停态由
 * 后端的 progress 事件（`paused: true`）回传，界面读遥测即可，避免两处真相。
 */

import { api } from './api';
import { exporter, toast } from './store.svelte';

export async function pauseExport(): Promise<boolean> {
  const id = exporter.jobId;
  if (!id) return false;
  try {
    await api.pauseJob(id);
    return true;
  } catch (err) {
    toast((err as Error).message, 'error');
    return false;
  }
}

export async function resumeExport(): Promise<boolean> {
  const id = exporter.jobId;
  if (!id) return false;
  try {
    await api.resumeJob(id);
    return true;
  } catch (err) {
    toast((err as Error).message, 'error');
    return false;
  }
}
