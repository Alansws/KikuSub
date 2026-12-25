/**
 * 导出页的「无历史同步」写入口（S4，2026-12-11）。
 *
 * `ExportView.svelte` 进页时要把导出目录、译文语种、字幕轨补齐到合理默认值。
 * 这些写入**绝不能进 `Session.history`**：它们不是用户动作，进历史的话每进一次
 * 导出页就往 50 步撤销栈里塞 2–3 条假记录，⌘Z 再也撤不回上一条字幕编辑
 * （D-1 §7 纠偏 1；与红线 8「导出设置必须进历史」不冲突——红线 8 说的是
 * **用户改设置**这个动作）。
 *
 * 依赖方向：`views → 本模块 → store`（和 `exportRateControl.svelte.ts` 同构）。
 * 判断逻辑在 `exportDefaults.ts`（纯函数、可被 `node --test` 直接加载），
 * 这里只负责把结论写回 `exporter`。
 */

import { app, exporter } from './store.svelte';
import { pickVideoExportDir } from './mediaPath';
import { reconcileExportLang, resolveExportDefaults, translatedLangs } from './exportDefaults';

/** 各语种已翻译的条数（视图里 `app.translations[lang].texts.length`）。 */
function translationCounts(): Record<string, number> {
  const out: Record<string, number> = {};
  for (const [lang, track] of Object.entries(app.translations ?? {})) {
    out[lang] = track?.texts?.length ?? 0;
  }
  return out;
}

/** 解析一次默认值（纯函数的薄包装，两个写入口共用同一套输入）。 */
function resolve(): ReturnType<typeof resolveExportDefaults> {
  return resolveExportDefaults({
    outDir: exporter.outDir,
    exportTrack: exporter.track,
    appTrack: app.track,
    lang: exporter.lang,
    trackLang: app.trackLang,
    translationCounts: translationCounts(),
    config: app.config,
    // 配置形状由 `mediaPath` 自己声明，这里不做类型转换的中间人
    pickOutDir: (config) => pickVideoExportDir(config as Parameters<typeof pickVideoExportDir>[0]),
  });
}

/**
 * 只补导出目录（**不写历史**）。
 *
 * 与 `syncExportLangTrack()` 分开是因为 `onMount` 里顺序有意义：原实现先补目录、
 * 再刷新一次计划、最后补语种/字幕轨。合成一次调用会让第一次计划请求带上新语种，
 * 那是行为变更，不属于等价重构。
 */
export function syncExportOutDir(): void {
  exporter.outDir = resolve().outDir;
}

/**
 * 补译文语种与字幕轨（**不写历史**）。
 *
 * @returns 是否把核对台的字幕轨继承了过来（视图据此同步本地下拉框）
 */
export function syncExportLangTrack(): boolean {
  const result = resolve();
  exporter.lang = result.lang;
  if (!app.cues.length) {
    exporter.track = 'none';
    return false;
  }
  if (result.trackSynced) exporter.track = result.track;
  return result.trackSynced;
}

/**
 * 译文语种列表变化后兜底（**不写历史**）：当前语种失效才切到第一个。
 *
 * @returns 最终生效的语种
 */
export function reconcileExportLangWith(
  langs: string[] = translatedLangs(translationCounts()),
): string {
  const next = reconcileExportLang(langs, exporter.lang);
  if (next !== exporter.lang) exporter.lang = next;
  return next;
}
