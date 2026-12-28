/**
 * 人耳物理边界交接队列（Handoff）的响应式状态与服务端读写。
 *
 * 独立放在 `lib/` 中，避免把新状态塞进 `store.svelte.ts`（大文件预算红线 11）。
 * 数据真源是服务端 `/api/handoff`（按媒体指纹落盘的 `*.handoff.json`）。
 */
import { api, type LocalVisionOcrResponse } from './api';
import { openQaPanel } from './qaView.svelte';
import { refreshQa } from './qaStore.svelte';
import { registerProjectResetHook } from './projectLifecycle.svelte';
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
  queued = false;
  handoff.items = [];
  handoff.total = 0;
  handoff.pending = 0;
  handoff.resolved = 0;
  handoff.error = '';
  handoff.mediaId = '';
}

let inflight = false;
let queued = false;

export async function refreshHandoff(): Promise<void> {
  const { getActiveProjectId } = await import('./projectState');
  const pid = getActiveProjectId();
  if (!app.connected || !app.media) {
    queued = false;
    resetHandoff();
    return;
  }
  if (inflight) {
    queued = true;
    return;
  }
  inflight = true;
  handoff.loading = true;
  try {
    const res = await api.getHandoffs('all');
    if (pid !== getActiveProjectId()) return;
    applyPayload(res);
  } catch (err: any) {
    if (pid !== getActiveProjectId()) return;
    // 尚未绑定媒体或 409 时静默置空，不打断核对流
    if (err?.status === 409 || err?.status === 404) {
      resetHandoff();
    } else {
      handoff.error = err?.message || '读取人耳交接队列失败';
    }
  } finally {
    if (pid === getActiveProjectId()) handoff.loading = false;
    inflight = false;
    if (queued) {
      queued = false;
      void refreshHandoff();
    }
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
    void refreshQa();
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
    void refreshQa();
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
 * 长选区画面文字提取的前端超时（毫秒）。
 *
 * 30s 内 5–10 张卡，每张都要抽 1280px 单帧送本机 VLM 精校（每张 5–8s），服务端还在
 * 精校第 4 张时前端就提前 timeout 是很典型的误报。180s 足够覆盖 180s 上限选区的
 * 「Apple Vision 扫描 ~20s + 最多 24 次 VLM 精校」。
 */
export const VISUAL_TEXT_TIMEOUT_MS = 180_000;

/** 正在进行的画面文字识别请求（用于「识别中」按钮点击取消）。 */
let ocrController: AbortController | null = null;

/**
 * 取消当前正在进行的画面文字识别。
 *
 * 服务端是同步执行的，断开连接后它会跑完但结果被丢弃——这是有意的：
 * 中途打断 Python 侧正在跑的单帧 OCR 只会留下半截状态，代价远大于多跑几秒。
 */
export function cancelVisualTextExtract(): boolean {
  if (!ocrController) return false;
  ocrController.abort();
  return true;
}

/** 把一次响应翻译成人能读的一句提示（含空块替换 / 冲突 / 预算 / 未精校）。 */
export function describeVisualTextResult(res: LocalVisionOcrResponse): string {
  if (res.inserted > 0) {
    const bits: string[] = [];
    if (res.replaced_empty_cues) bits.push(`替换 ${res.replaced_empty_cues} 个空块`);
    if (res.skipped_collisions) bits.push(`跳过 ${res.skipped_collisions} 条与非空字幕重叠`);
    if (res.vlm_verified === false) bits.push('Apple Vision 极速识别');
    if (res.truncated_by_budget) bits.push('已达单次上限，缩小区间可补提');
    const tail = bits.length ? `（${bits.join('，')}）` : '';
    return `已提取 ${res.inserted} 条画面文字${tail}，可 ⌘Z 撤回`;
  }
  if (res.skipped_collisions > 0) {
    return '检测到画面文字，但全部与已有非空字幕重叠，未覆盖原字幕';
  }
  if (res.found > 0) {
    return `识别到 ${res.found} 条画面文字，但都太短或不可入轨`;
  }
  return '该区间未识别到有效画面文字（已忽略台标与水印）';
}

/**
 * 调用本机 Apple Vision（默认极速直出）对指定时间区间执行多段定位与文字识别并安全入轨；
 * `--vlm`/`use_vlm=true` 时才走本机 LM Studio 精校。
 *
 * 成功后同步刷新字幕轨、译文轨与人耳交接队列；全流程支持 ⌘Z 单步撤回。
 * 长选区（动态实拍连续多卡）请留足时间，必要时用 :func:`cancelVisualTextExtract` 取消。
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
    toast('正在执行画面文字识别，请稍候（可点「识别中」取消）');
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
  const controller = new AbortController();
  ocrController = controller;
  let timedOut = false;
  const timer = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, VISUAL_TEXT_TIMEOUT_MS);
  try {
    const res = await api.localVisionOcr(
      {
        start: s0,
        end: s1,
        apply: true,
        resolve_handoff: true,
        handoff_id: opts.handoffId ?? '',
        prefix: opts.prefix ?? '',
        // 用户手拉的空占位块要能被打散成多条真实文字（否则整段被算作「已有字幕」）
        replace_empty_cues: true,
        // 0 = 自动：按实际文字卡数分配 VLM 调用，不再 6 次硬截断
        max_vlm_calls: 0,
        // 默认仅用 Apple Vision 多帧共识直出，不调用本机模型
        use_vlm: false,
        allow_vision_only_fallback: true,
      },
      controller.signal,
    );
    if (res.inserted > 0) {
      await Promise.all([
        refreshCues(),
        loadTranslations({ keepPref: true }),
        refreshHandoff(),
      ]);
    }
    toast(describeVisualTextResult(res));
    return res;
  } catch (err: any) {
    if (controller.signal.aborted) {
      toast(timedOut ? '画面文字识别超时（已等 180s），请缩小选区重试' : '已取消画面文字识别');
      return null;
    }
    toast(err?.message || '提取画面文字失败', 'error');
    return null;
  } finally {
    clearTimeout(timer);
    ocrController = null;
    handoff.ocrBusy = false;
    handoff.ocrBusyId = '';
  }
}

registerProjectResetHook(resetHandoff);
