/**
 * 人耳物理边界交接队列（Handoff）的响应式状态与服务端读写。
 *
 * 独立放在 `lib/` 中，避免把新状态塞进 `store.svelte.ts`（大文件预算红线 11）。
 * 数据真源是服务端 `/api/handoff`（按媒体指纹落盘的 `*.handoff.json`）。
 */
import { api } from './api';
import { app, qa, toast } from './store.svelte';

export interface HandoffAttempt {
  summary?: string;
  [key: string]: unknown;
}

export interface HandoffBetweenCues {
  prev?: { i: number; end: number; end_tc: string } | null;
  next?: { i: number; start: number; start_tc: string } | null;
  label?: string;
}

export interface HandoffItem {
  id: string;
  start: number;
  end: number;
  start_tc: string;
  end_tc: string;
  range_tc: string;
  range_tc_precise: string;
  dur: number;
  reason: string;
  tried_attempts: HandoffAttempt[];
  raw_dbfs: number | null;
  vocals_dbfs: number | null;
  status: 'pending' | 'resolved';
  resolution: string;
  created_at: number;
  updated_at: number;
  chapter_id?: string;
  chapter_title?: string;
  between_cues?: HandoffBetweenCues;
}

export const handoff = $state<{
  items: HandoffItem[];
  total: number;
  pending: number;
  resolved: number;
  loading: boolean;
  error: string;
  mediaId: string;
  openTrigger: number;
}>({
  items: [],
  total: 0,
  pending: 0,
  resolved: 0,
  loading: false,
  error: '',
  mediaId: '',
  openTrigger: 0,
});

/** 切换到核对台的「质检 → 人耳交接」页签（不膨胀 store.svelte.ts）。 */
export function openHandoffPanel(): void {
  app.view = 'review';
  app.inspectorOpen = true;
  app.inspectorTab = 'qa';
  qa.open = true;
  handoff.openTrigger += 1;
  void refreshHandoff();
}

function applyPayload(payload: {
  items?: Array<Record<string, any>>;
  total?: number;
  pending?: number;
  resolved?: number;
}): void {
  const list = (payload.items ?? []) as HandoffItem[];
  handoff.items = list;
  handoff.total = Number(payload.total ?? list.length);
  handoff.pending = Number(
    payload.pending ?? list.filter((it) => it.status === 'pending').length,
  );
  handoff.resolved = Number(
    payload.resolved ?? list.filter((it) => it.status === 'resolved').length,
  );
  handoff.mediaId = app.media?.id ?? '';
  handoff.error = '';
}

export function resetHandoff(): void {
  handoff.items = [];
  handoff.total = 0;
  handoff.pending = 0;
  handoff.resolved = 0;
  handoff.error = '';
  handoff.mediaId = '';
}

let inflight = false;

export async function refreshHandoff(): Promise<void> {
  if (!app.connected || !app.media) {
    resetHandoff();
    return;
  }
  if (inflight) return;
  inflight = true;
  handoff.loading = true;
  try {
    const res = await api.getHandoffs('all');
    applyPayload(res);
  } catch (err: any) {
    // 尚未绑定媒体或 409 时静默置空，不打断核对流
    if (err?.status === 409 || err?.status === 404) {
      resetHandoff();
    } else {
      handoff.error = err?.message || '读取人耳交接队列失败';
    }
  } finally {
    handoff.loading = false;
    inflight = false;
  }
}

export async function setHandoffStatus(
  id: string,
  status: 'pending' | 'resolved',
  resolution?: string,
): Promise<boolean> {
  try {
    const res = await api.patchHandoff(id, {
      status,
      ...(resolution !== undefined ? { resolution } : {}),
    });
    applyPayload(res);
    toast(status === 'resolved' ? '已标记为已解决' : '已重新放回待核');
    return true;
  } catch (err: any) {
    toast(err?.message || '更新交接状态失败', 'error');
    return false;
  }
}

export async function removeHandoffItem(id: string): Promise<boolean> {
  try {
    const res = await api.deleteHandoff(id);
    applyPayload(res);
    toast('已移除这条人耳交接记录');
    return true;
  } catch (err: any) {
    toast(err?.message || '删除交接记录失败', 'error');
    return false;
  }
}

export async function clearResolvedHandoffs(): Promise<void> {
  try {
    const res = await api.clearHandoffs(true);
    applyPayload(res);
    toast(res.removed ? `已清理 ${res.removed} 条已解决记录` : '没有可清理的已解决记录');
  } catch (err: any) {
    toast(err?.message || '清理失败', 'error');
  }
}
