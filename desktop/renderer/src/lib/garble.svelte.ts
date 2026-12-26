/**
 * QA v2 客观乱码（`garble`）的响应式状态与服务端读写。
 *
 * 独立放在 `lib/` 中，避免把新状态塞进 `store.svelte.ts`（大文件预算红线 11）。
 * 数据真源是服务端 `/api/qa/garble?all_scopes=1`。
 */
import { api } from './api';
import type { QaGarbleItem } from './cuesApi';
import { registerProjectResetHook } from './projectLifecycle.svelte';
import { app, toast } from './store.svelte';

export const garble = $state<{
  errors: QaGarbleItem[];
  warnings: QaGarbleItem[];
  loading: boolean;
  dismissingId: string;
  mediaId: string;
  error: string;
}>({
  errors: [],
  warnings: [],
  loading: false,
  dismissingId: '',
  mediaId: '',
  error: '',
});

let inflight = false;
let queued = false;

export function resetGarble(): void {
  garble.errors = [];
  garble.warnings = [];
  garble.loading = false;
  garble.dismissingId = '';
  garble.mediaId = '';
  garble.error = '';
}

registerProjectResetHook(resetGarble);

export async function refreshGarble(): Promise<void> {
  if (!app.connected || !app.media) {
    resetGarble();
    return;
  }
  const targetMediaId = app.media.id;
  if (garble.mediaId && garble.mediaId !== targetMediaId) {
    resetGarble();
  }
  if (inflight) {
    queued = true;
    return;
  }
  inflight = true;
  garble.loading = true;
  garble.error = '';
  try {
    const res = await api.getQaGarble();
    if (app.media?.id !== targetMediaId) return;
    garble.mediaId = targetMediaId;
    garble.errors = Array.isArray(res?.errors) ? res.errors : [];
    garble.warnings = Array.isArray(res?.warnings) ? res.warnings : [];
  } catch (err: any) {
    if (app.media?.id === targetMediaId) {
      garble.error = err?.message || '读取乱码检测结果失败';
    }
  } finally {
    garble.loading = false;
    inflight = false;
    if (queued) {
      queued = false;
      void refreshGarble();
    }
  }
}

export async function dismissGarbleItem(cueId: string): Promise<boolean> {
  const id = String(cueId || '').trim();
  if (!id) return false;
  garble.dismissingId = id;
  try {
    await api.dismissQaGarble({ cue_ids: [id] });
    await refreshGarble();
    toast('已放行该条乱码提醒');
    return true;
  } catch (err: any) {
    toast(err?.message || '放行乱码提醒失败', 'error');
    return false;
  } finally {
    if (garble.dismissingId === id) {
      garble.dismissingId = '';
    }
  }
}
