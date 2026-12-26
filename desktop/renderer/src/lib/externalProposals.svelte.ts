/**
 * 外部提案观察器：CLI / agent 提交提案后，让已打开的界面自己发现并刷新。
 *
 * 为什么是 2 秒轮询而不是 SSE：sidecar 是本地 FastAPI，轮询 `/api/proposals/status`
 * 只是一次 stat（不读提案正文），失败模式只有「这次没拉到」；SSE 要处理重连、
 * token 走查询参数、窗口休眠与连接生命周期，收益（最多快 2 秒）与风险不成比例。
 * 窗口不可见时不轮询，重新聚焦立即拉一次。
 *
 * 不覆盖用户草稿：润色/翻译有未提交的 accept/edits 时只提示、不重载；结构建议
 * 只在面板打开时刷新；断句重排只提示，由用户在页面上点「载入外部提案」。
 */

import { api } from './api';
import { getActiveProjectId } from './projectApi';
import { ai, aiBatchActive, loadAiProposal } from './aiWorkspace.svelte';
import { loadStructure, structure } from './structure.svelte';
import { focusReshapeRange, reshape } from './reshape.svelte';
import { app, toast } from './store.svelte';
import {
  acquireWorkspaceSocket,
  ensureWorkspaceSocket,
  onWorkspaceEvent,
  releaseWorkspaceSocket,
  workspaceSocket,
} from './workspaceSocket.svelte';
import {
  createEmptyProposalSnapshot,
  reconcileProposalSnapshot,
  type ProposalItemMeta,
  type ProposalWatchSnapshot,
} from './proposalWatchState';

export const externalProposals = $state({
  revision: '',
  /** 外部断句重排提案的摘要；ReshapeView 据此显示「载入」入口。 */
  reshape: null as null | { path: string; count: number; stale: boolean; at: number },
});

/** WS 断连时的降级轮询间隔（正常连通时不触发定时轮询）。 */
const FALLBACK_POLL_MS = 8000;

let timer: number | undefined;
let unsubWs: (() => void) | null = null;
let kickHandler: (() => void) | null = null;
let started = false;
let snapshot: ProposalWatchSnapshot = createEmptyProposalSnapshot();
let polling = false;

function aiDirty(): boolean {
  if (ai.saving || ai.applying) return true;
  if (Object.keys(ai.edits).length > 0) return true;
  return Object.values(ai.accept).some((value) => value === false);
}

async function refreshPolish(item: { kind: string; lang: string }): Promise<void> {
  if (item.kind !== ai.kind) return;
  if (item.kind === 'translate' && item.lang !== ai.lang) return;
  // 分批逐批应用后，本批提案**已被消费**（`ai.proposal === null`）。此时磁盘上那份
  // 文件是「上一批的结果」；重新载入只会把刚打勾的批又变回待应用，并炸出一条
  // 「核对台字幕已改动，这份旧建议不能直接写入」的假失效红条。
  if (aiBatchActive() && !ai.proposal) return;
  if (aiDirty()) {
    toast('外部 Agent 更新了提案，但你还有未应用的修改；已保留当前内容，点「重新加载」查看新版', 'warn');
    return;
  }
  await loadAiProposal(true);
  toast(
    item.kind === 'translate'
      ? `已载入外部 Agent 的新翻译提案（${item.lang}）`
      : '已载入外部 Agent 的新润色提案',
  );
}

async function watchRevision(mediaStem: string, items: ProposalItemMeta[]): Promise<void> {
  const { next, changed, mediaSwitched } = reconcileProposalSnapshot(snapshot, mediaStem, items);
  snapshot = next;
  if (mediaSwitched) {
    // 切换工程时丢掉上一部片的外部断句重排提示，并静默对齐新工程基线。
    externalProposals.reshape = null;
    return;
  }
  if (!changed.length) return;

  const messages: string[] = [];
  for (const item of changed) {
    if (item.kind === 'polish' || item.kind === 'translate') {
      const isCurrent =
        item.kind === ai.kind && (item.kind !== 'translate' || item.lang === ai.lang);
      if (isCurrent) {
        await refreshPolish(item);
      } else if (!messages.length) {
        messages.push(
          item.kind === 'translate'
            ? `外部 Agent 提交了翻译提案（${item.lang}）`
            : '外部 Agent 提交了润色提案',
        );
      }
    } else if (item.kind === 'structure') {
      await loadStructure(true);
      if (structure.ops.length > 0) {
        messages.push(`外部 Agent 提交了 ${structure.ops.length} 条结构建议，可在 AI 润色 › 重排润色 查看`);
      } else {
        messages.push('外部 Agent 提交了结构建议，到「AI 润色 → 重排润色」查看');
      }
    } else if (item.kind === 'reshape') {
      try {
        const payload = await api.getReshapeProposal();
        externalProposals.reshape = {
          path: payload.path,
          count: payload.cues.length,
          stale: payload.stale,
          at: Date.now(),
        };
        messages.push(
          payload.stale
            ? '断句重排提案已过期（字幕变过），请让 agent 重新提交'
            : `外部 Agent 提交了断句重排提案（${payload.cues.length} 条），到「断句重排」页载入`,
        );
      } catch {
        messages.push('外部 Agent 提交了断句重排提案，到「断句重排」页查看');
      }
    }
  }
  if (messages.length) toast(messages.join('；'));
}

async function poll(): Promise<void> {
  if (!app.connected || polling) return;
  polling = true;
  try {
    const payload = await api.proposalStatus();
    externalProposals.revision = payload.revision || '';
    await watchRevision(payload.media_stem || '', payload.items || []);
  } catch {
    /* 轮询失败不打扰用户：下一次 tick 会再试 */
  } finally {
    polling = false;
  }
}

export function startProposalWatcher(): void {
  if (started) return;
  started = true;
  acquireWorkspaceSocket();
  unsubWs = onWorkspaceEvent((ev) => {
    const evPid = String(ev.project_id || '');
    if (ev.type === 'proposals_changed' && evPid && evPid !== getActiveProjectId()) return;
    if ((ev.type === 'proposals_changed' || ev.type === 'connected') && document.visibilityState === 'visible') {
      void poll();
    }
  });
  const kick = () => {
    if (document.visibilityState === 'visible') {
      ensureWorkspaceSocket();
      void poll();
    }
  };
  kickHandler = kick;
  timer = window.setInterval(() => {
    // WS 正常连通时关闭定时轮询；仅断连期间降级为 >=8s 慢速轮询
    if (!workspaceSocket.connected && document.visibilityState === 'visible') void poll();
  }, FALLBACK_POLL_MS);
  document.addEventListener('visibilitychange', kick);
  window.addEventListener('focus', kick);
  void poll();
}

/** 内核重启或会话清空时重置提案基线，避免重连后把已有提案误判成新提交。 */
export function resetProposalWatcher(): void {
  snapshot = createEmptyProposalSnapshot();
  externalProposals.revision = '';
  externalProposals.reshape = null;
}

/** 页面主动「载入外部提案」：只填粘贴框，解析/覆盖仍由用户点。 */
export async function loadExternalReshape(): Promise<boolean> {
  try {
    const payload = await api.getReshapeProposal();
    if (payload.stale) {
      toast('这份断句重排提案是旧字幕的（digest 对不上），已拒绝载入', 'warn');
      return false;
    }
    // 先对准提案覆盖的条号区间，再填文本：parseReshapeText 用当前批次范围解析，
    // 不对准就会把整份新稿套到用户此刻停留的另一段上。
    if (payload.range?.from && payload.range?.to && !focusReshapeRange(payload.range.from, payload.range.to)) {
      toast('这份提案跨了多个批次：先关掉分批（整段一次）再载入', 'warn');
      return false;
    }
    reshape.text = payload.text;
    reshape.pasteOpen = true;
    reshape.errors = [];
    toast(`已填入外部提案（${payload.cues.length} 条）：确认批次范围后点「解析」`);
    return true;
  } catch (err) {
    toast((err as Error).message, 'error');
    return false;
  }
}

/** 仅供测试重置（页面生命周期里不需要）。 */
export function stopProposalWatcher(): void {
  if (timer !== undefined) window.clearInterval(timer);
  timer = undefined;
  if (unsubWs) {
    unsubWs();
    unsubWs = null;
  }
  if (kickHandler) {
    document.removeEventListener('visibilitychange', kickHandler);
    window.removeEventListener('focus', kickHandler);
    kickHandler = null;
  }
  releaseWorkspaceSocket();
  started = false;
  resetProposalWatcher();
}
