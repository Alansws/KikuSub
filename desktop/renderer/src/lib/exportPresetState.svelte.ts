/**
 * 「套用导出预设」的**唯一写入口**（2026-12-13 E4）。
 *
 * 为什么不在组件里逐个调 `setExportMode` / `setExportResolution` …：
 * 那样点一次预设会在 50 步撤销栈里压 6–8 条记录，⌘Z 要按八次才回到原样。
 * 这里整包塞进**一次** `editExportUi`（kind = `preset`），历史里只有一条
 * 「套用导出预设「xxx」」。
 *
 * 分层守卫（`desktop/test/layering.test.mjs` T6）要求 `lib/` 里能写 `exporter.*`
 * 的模块必须显式登记；本模块已在 `EXPORT_WRITERS` 里写明理由：写入全部发生在
 * `editExportUi` 回调内，与 `exportRateControl.svelte.ts` 同构。
 */

import { exporter, editExportUi } from './store.svelte';
import { invalidateEstimate } from './estimateState.svelte';
import { uiPatchFromConfig } from './exportPresetConfig';
import type { ExportPreset } from './exportPresetsApi';

/** 把一条预设的配置整包写回 `exporter`，只压一条历史。 */
export function applyExportPreset(preset: ExportPreset): void {
  const patch = uiPatchFromConfig(preset.config);
  if (Object.keys(patch).length === 0) return;
  editExportUi(
    'preset',
    () => `套用导出预设「${preset.name}」`,
    () => {
      // `Object.assign` 只覆盖预设里真的有的键：预设没提到的字段保持用户当前值，
      // 避免「套个预设把我手调的字幕轨也重置了」。
      Object.assign(exporter, patch);
      // 分辨率 / 码控变了，采样试算的体积就作废了（与 `setExportResolution` 同口径）。
      invalidateEstimate();
    },
  );
}
