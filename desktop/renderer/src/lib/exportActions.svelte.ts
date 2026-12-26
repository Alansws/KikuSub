/**
 * 导出页的默认值回填、体积试算与运行控制（Package 2B）。
 *
 * 合并自 `exportDefaults.svelte.ts` / `exportEstimate.svelte.ts` /
 * `exportRunControl.svelte.ts` / `estimateState.svelte.ts`（后两者状态住 `exportStore.svelte.ts`）。
 *
 * 重要不变量（由 `desktop/test/export-view-sync.test.mjs` 静态守卫）：
 * 本模块**绝不调用** `editExportUi` 或 `checkpoint`——进页默认值回填必须不进历史。
 */

import { api } from './api';
import {
  reconcileExportLang,
  resolveExportDefaults,
  translatedLangs,
} from './exportDefaults';
import { buildExportJobPayload } from './exportHelpers';
import {
  currentExportUiState,
  estimateState,
  exporter,
  invalidateEstimate,
} from './exportStore.svelte';
import { pickVideoExportDir } from './mediaPath';
import { app, toast } from './state/kernel.svelte';

export { estimateState, invalidateEstimate };

// ---------------------------------------------------------------- 无历史默认值回填
function translationCounts(): Record<string, number> {
  const out: Record<string, number> = {};
  for (const [lang, track] of Object.entries(app.translations ?? {})) {
    out[lang] = track?.texts?.length ?? 0;
  }
  return out;
}

function resolveDefaults(): ReturnType<typeof resolveExportDefaults> {
  return resolveExportDefaults({
    outDir: exporter.outDir,
    exportTrack: exporter.track,
    appTrack: app.track,
    lang: exporter.lang,
    trackLang: app.trackLang,
    translationCounts: translationCounts(),
    config: app.config,
    pickOutDir: (config) => pickVideoExportDir(config as Parameters<typeof pickVideoExportDir>[0]),
  });
}

export function syncExportOutDir(): void {
  exporter.outDir = resolveDefaults().outDir;
}

export function syncExportLangTrack(): boolean {
  const result = resolveDefaults();
  exporter.lang = result.lang;
  if (!app.cues.length) {
    exporter.track = 'none';
    return false;
  }
  if (result.trackSynced) exporter.track = result.track;
  return result.trackSynced;
}

export function reconcileExportLangWith(
  langs: string[] = translatedLangs(translationCounts()),
): string {
  const next = reconcileExportLang(langs, exporter.lang);
  if (next !== exporter.lang) exporter.lang = next;
  return next;
}

// ---------------------------------------------------------------- 采样试编估体积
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

// ---------------------------------------------------------------- 暂停 / 恢复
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
