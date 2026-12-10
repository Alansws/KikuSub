/**
 * 「试算体积」的副作用封装（画质优先下没有公式，只能采样试编）。
 *
 * 单独成文件而不是塞进 `store.svelte.ts`：store 已经贴着大文件预算（红线 #11），
 * 而这里是一次异步请求 + 两个瞬时状态，跟「导出设置的唯一真源」不是一类东西。
 * 依赖方向只有一条：组件 → 本文件 → store。
 */

import { api } from './api';
import { buildExportJobPayload } from './exportHelpers';
import { estimateState } from './estimateState.svelte';
import { app, currentExportUiState, toast } from './store.svelte';

/**
 * 采样试编估算成片体积。
 *
 * 恒定质量下体积由画面复杂度决定，服务端会真编 3 段各 6 秒再外推（1080p 约 2–4 秒）。
 * 失败只提示，**不改任何导出设置**——估不出来不代表导不了。
 */
export async function estimateExportSize() {
  if (estimateState.busy || !app.media) return;
  estimateState.busy = true;
  try {
    const res = await api.exportEstimate(
      buildExportJobPayload(app.media.id, currentExportUiState()),
    );
    estimateState.bytes = res.estimate.bytes;
    estimateState.method = res.estimate.method;
    estimateState.seconds = res.estimate.sampled_seconds;
  } catch (err) {
    estimateState.bytes = 0;
    estimateState.method = 'failed';
    estimateState.seconds = 0;
    toast(err instanceof Error ? err.message : '体积试算失败', 'warn');
  } finally {
    estimateState.busy = false;
  }
}
