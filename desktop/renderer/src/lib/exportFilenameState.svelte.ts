/**
 * 输出文件名 / 命名模板的 setter（2026-12-13 E5）。
 *
 * 为什么单独成模块：`store.svelte.ts` 顶在 2986 行预算上（红线 11），而这里
 * 只是一层「走统一历史」的薄包装。分层守卫 T6 要求 `lib/` 里写 `exporter.*`
 * 的模块显式登记——本模块已在 `EXPORT_WRITERS` 里写明理由。
 *
 * 为什么走历史：文件名是**交付参数**，用户改了名再按 ⌘Z 应该退回上一个名字。
 * 连续打字由 `editExportUi` 的合并窗口（`UI_COALESCE_SECONDS`）压成一条记录，
 * 不会每敲一个字就压一步。
 */

import { exporter, editExportUi } from './store.svelte';
import type { ExportUiState } from './exportHelpers';

/** 只保留文件名主体：路径分隔符一律净化（后端还会再净化一次）。 */
export function sanitizeOutputName(raw: string): string {
  return String(raw || '')
    .replace(/[/\\:*?"<>|\u0000-\u001f]/g, '')
    .trim()
    .slice(0, 180);
}

export function setExportOutputName(raw: string): void {
  const next = sanitizeOutputName(raw);
  editExportUi(
    'outputName',
    (from: ExportUiState, to: ExportUiState) =>
      `输出文件名 ${from.outputName || '（默认）'} → ${to.outputName || '（默认）'}`,
    () => {
      exporter.outputName = next;
    },
  );
}

/** 清空 = 回到默认模板（`{stem}.{res}.{rate}{codec}.{ext}`）。 */
export function resetExportOutputName(): void {
  if (exporter.outputName) setExportOutputName('');
}
