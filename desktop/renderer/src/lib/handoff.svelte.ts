/**
 * 人耳物理边界交接队列（Handoff）的响应式状态与服务端读写。
 *
 * 独立放在 `lib/` 中，避免把新状态塞进 `store.svelte.ts`（大文件预算红线 11）。
 * 数据真源是服务端 `/api/handoff`（按媒体指纹落盘的 `*.handoff.json`）。
 */
import { api, type LocalVisionOcrResponse } from './api';
import { openQaPanel } from './qaView.svelte';
import { app, loadTranslations, refreshCues, toast } from './store.svelte';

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
  ocrBusy: boolean;
  ocrBusyId: string;
  error: string;
  mediaId: string;
  openTrigger: number;
  preferredChapterId: string;
}>({
  items: [],
  total: 0,
  pending: 0,
  resolved: 0,
  loading: false,
  ocrBusy: false,
  ocrBusyId: '',
  error: '',
  mediaId: '',
  openTrigger: 0,
  preferredChapterId: '',
});

const VISUAL_TEXT_RE =
  /画面|屏幕|文字|提示|字幕卡|标题|告示|卡片|onscreen|has_onscreen_text|视觉|无开口|未开口|speech_likely\s*[:=]\s*false/i;

/** 判断一条人耳交接记录是否包含画面文字或无开口提示线索。 */
export function isVisualTextHint(item: HandoffItem): boolean {
  if (VISUAL_TEXT_RE.test(item.reason || '')) return true;
  for (const att of item.tried_attempts ?? []) {
    try {
      if (VISUAL_TEXT_RE.test(JSON.stringify(att))) return true;
    } catch {
      /* 忽略不可序列化字段 */
    }
  }
  return false;
}

let consumedOpenTrigger = 0;

/**
 * 消费一次性「跳转人耳交接」触发器：同一版本号最多返回一次 `triggered: true`，
 * 防止 QaPanel 因顶层页签切换重建时被旧版本号反复强制拉回人耳交接。
 */
export function consumeHandoffOpenTrigger(): { triggered: boolean; chapterId: string } {
  if (handoff.openTrigger <= consumedOpenTrigger) {
    return { triggered: false, chapterId: '' };
  }
  consumedOpenTrigger = handoff.openTrigger;
  const chapterId = handoff.preferredChapterId;
  handoff.preferredChapterId = '';
  return { triggered: true, chapterId };
}

/** 切换到核对台的「质检 → 人耳交接」页签（可选定位到指定章节筛选）。 */
export function openHandoffPanel(chapterId = ''): void {
  openQaPanel('handoff', chapterId);
  handoff.preferredChapterId = chapterId;
  handoff.openTrigger += 1;
  // 已由 openQaPanel 直接落地目标子页签与章节，同步推进已消费游标，避免重复触发
  consumedOpenTrigger = handoff.openTrigger;
  handoff.preferredChapterId = '';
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

/**
 * 调用本机 LM Studio 对指定时间区间执行「帧差定位 + 高清单帧 OCR」并安全入轨。
 *
 * 成功后同步刷新字幕轨、译文轨与人耳交接队列；全流程支持 ⌘Z 单步撤回。
 */
export async function extractVisualTextRange(
  start: number,
  end: number,
  opts: { handoffId?: string; prefix?: string } = {},
): Promise<LocalVisionOcrResponse | null> {
  if (!app.connected || !app.media) {
    toast('还没有打开媒体', 'error');
    return null;
  }
  if (handoff.ocrBusy) {
    toast('正在执行画面文字识别，请稍候');
    return null;
  }
  const s0 = Math.max(0, Number(start) || 0);
  const s1 = Number(end) || 0;
  if (s1 <= s0) {
    toast('时间区间不合法', 'error');
    return null;
  }
  handoff.ocrBusy = true;
  handoff.ocrBusyId = opts.handoffId ?? '__selection__';
  try {
    const res = await api.localVisionOcr({
      start: s0,
      end: s1,
      apply: true,
      resolve_handoff: true,
      handoff_id: opts.handoffId ?? '',
      prefix: opts.prefix ?? '',
    });
    if (res.inserted > 0) {
      await Promise.all([
        refreshCues(),
        loadTranslations({ keepPref: true }),
        refreshHandoff(),
      ]);
      toast(`已视觉提取 ${res.inserted} 条画面文字（可 ⌘Z 撤回）`);
    } else if (res.skipped_collisions > 0) {
      toast('检测到画面文字，但与已有音频字幕重叠，未覆盖原字幕');
    } else {
      toast('该区间未识别到有效画面文字（已忽略台标与水印）');
    }
    return res;
  } catch (err: any) {
    toast(err?.message || '提取画面文字失败，请确认本机 LM Studio 已就绪', 'error');
    return null;
  } finally {
    handoff.ocrBusy = false;
    handoff.ocrBusyId = '';
  }
}
