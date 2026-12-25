/**
 * 进导出页时的默认值解析（S4，2026-12-11）——纯函数，零相对导入。
 *
 * 为什么单独抽出来：`ExportView.svelte` 的 `onMount()` / `$effect()` 里有 5 处
 * 直接写 `exporter.outDir / lang / track`。它们**必须不进历史**：改成走
 * `setExportOutDir / setExportLang / setExportTrack` 的话，每进一次导出页就会往
 * 50 步撤销栈里塞 2–3 条假记录，⌘Z 再也撤不回上一条字幕编辑（D-1 §7 纠偏 1）。
 *
 * 所以这里只做「该填什么」的判断，写盘由 `exportDefaults.svelte.ts` 完成，
 * 而那个模块**不碰** `editExportUi` / `checkpoint`。
 */

export interface ExportDefaultsInput {
  /** 当前已填的导出目录（可能为空）。 */
  outDir: string;
  /** 当前导出字幕轨设置。 */
  exportTrack: 'source' | 'target' | 'both' | 'none';
  /** 核对台当前的字幕轨设置。 */
  appTrack: 'source' | 'target' | 'both';
  /** 当前译文语种（可能已经失效）。 */
  lang: string;
  /** 核对台当前的译文语种。 */
  trackLang: string;
  /** 各语种译文的条数（0 = 该语种还没有译文）。 */
  translationCounts: Record<string, number>;
  /** `app.config`，原样传给 `pickOutDir`（本模块不关心它的形状）。 */
  config: unknown;
  /** 推导默认导出目录（注入，避免这里 import 另一个 lib 模块）。 */
  pickOutDir: (config: unknown) => string;
}

export interface ExportDefaultsResult {
  outDir: string;
  lang: string;
  track: 'source' | 'target' | 'both' | 'none';
  /** 是否把字幕轨从核对台继承了过来（视图据此同步本地的下拉框）。 */
  trackSynced: boolean;
}

/** 有译文的语种，按字母序（与视图里的 `translationLangs` 同一口径）。 */
export function translatedLangs(translationCounts: Record<string, number>): string[] {
  return Object.keys(translationCounts ?? {}).sort();
}

/**
 * 进页时的默认值：只在字段为空 / 失效时补齐，已有值一律不动。
 *
 * 语义逐条对应重构前的 5 处直写：
 * 1. 导出目录为空 → 用配置推导的默认目录；
 * 2. 当前译文语种没有译文 → 退到第一个有译文的语种（都没有 → 用核对台语种）；
 * 3. 核对台正在看译文轨且该语种有译文 → 导出字幕轨跟着走（`source` 不跟）。
 */
export function resolveExportDefaults(input: ExportDefaultsInput): ExportDefaultsResult {
  const outDir = input.outDir || input.pickOutDir(input.config);

  const counts = input.translationCounts ?? {};
  const currentHasTexts = (counts[input.trackLang] ?? 0) > 0;
  const langs = translatedLangs(counts);
  const lang = currentHasTexts ? input.trackLang : (langs[0] ?? input.trackLang);

  const trackSynced = input.exportTrack !== 'none' && input.appTrack !== 'source' && currentHasTexts;
  return {
    outDir,
    lang,
    track: trackSynced ? input.appTrack : input.exportTrack,
    trackSynced,
  };
}

/**
 * 译文语种列表变化后的兜底：当前语种不在列表里才切到第一个。
 *
 * 返回最终语种，视图不需要再判断一次（`$effect` 里连写两遍同样的条件最容易漂移）。
 */
export function reconcileExportLang(langs: string[], current: string): string {
  if (!langs.length) return current;
  return langs.includes(current) ? current : langs[0];
}
