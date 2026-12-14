/**
 * store ↔ 风格记忆库之间的**两处胶水**（2026-12-13 抽出，红线 11）。
 *
 * `lib/store.svelte.ts` 顶在行数预算上，而这两处接线会一直长。它们共同的形状是
 * 「store 发生了一件事 → 顺手问风格库一声」，所以整块搬到这里。
 *
 * ## 为什么用动态 import
 *
 * `styleMemory.svelte.ts` 读 store（`app.cues` / `app.translations`），store 若在
 * 顶层 import 它就成环（`layering.test.mjs` T4 会红）。这里改成**动态 import**：
 * 只在真的触发的时刻加载那一小块，正常路径零开销。
 *
 * ## 两处时机
 *
 * 1. **改原文之后**：风格库里存着同一句旧文本的样本会过时——它们继续当 Few-Shot
 *    喂模型，等于在教模型照着错听文本翻（用户实测：`ごくごく` 改成 `ガクガク`
 *    后，风格库里那条仍留着错听文本）。
 * 2. **导出字幕之后**：顺手记一次本片初译通过率（复利看板的数据来源）。此前
 *    只有「全片收割 → 批量入库」才写 `film_metrics`，走单句采集的用户永远是 0%。
 *
 * 两个动作都**不打断**用户：写失败只吞掉，字幕编辑与导出照常完成。
 */

/** 安静地记一次本片初译通过率（动态 import 破环）。 */
export async function recordPassRateQuietly(): Promise<void> {
  try {
    const mod = await import('./styleMemory.svelte');
    await mod.recordCurrentPassRate();
  } catch {
    // 风格库不可用不该影响导出。
  }
}

/** 原文改了以后通知风格库：找到同一句旧文本的样本并同步（只提醒 + 同步，不改译文）。 */
export async function notifyStyleSourceChanged(oldJp: string, newJp: string): Promise<void> {
  try {
    const mod = await import('./styleMemory.svelte');
    await mod.syncStyleAfterSourceEdit(oldJp, newJp);
  } catch {
    // 风格库不可用不该影响字幕编辑（它只是提醒）。
  }
}
