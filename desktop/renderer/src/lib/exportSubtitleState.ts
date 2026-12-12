/**
 * 导出字幕面板的默认值联动（Wave 1 · W1-1）——纯函数，零 runes、零相对导入。
 *
 * 背景：`ExportSubtitlePanel.svelte` 旧版有两个 `$effect` 同时读 props
 * `defaultTrack/defaultLang` 与本地 `$state track/lang`，点击「译文 / 原文」改本地值时
 * 立刻被 effect 判为「与默认不一致」而弹回去——按钮永远点不动。
 *
 * 这里把「什么时候跟默认值走」收口成一个显式状态机：**只有当默认值本身发生了
 * 变化（换了引用值）时才跟随一次**；用户手动切换本地值时记住的是「新的默认值
 * 影子」，effect 再跑也不会认为自己落后于默认值。
 *
 * 单测：`desktop/test/exportSubtitleState.test.mjs`。
 */

export type SubtitleTrack = 'source' | 'target' | 'both';
export type SubtitleFormat = 'SRT' | 'ASS' | 'VTT' | 'TXT';

export interface SubtitleDefaults {
  track: SubtitleTrack;
  lang: string;
}

/**
 * 记录「上一次看到的默认值」。初值就是挂载时的默认值，因此首次 effect 不会误判。
 */
export function initSubtitleDefaults(defaults: SubtitleDefaults): SubtitleDefaults {
  return { track: defaults.track, lang: defaults.lang };
}

/**
 * 默认值联动：仅当外部默认值**真的变化**时返回新值，否则返回本地原值。
 *
 * 返回值是 `{ track, lang, seen }`，视图用它一次赋值三个 `$state`，避免分两次写
 * 导致 Svelte 5 在两个 effect 之间来回触发。语义：
 *   - `defaultTrack` 从 `source → target`（成片轨切换）：跟随一次；
 *   - 用户手动点「原文」：本地 `track` 变了但 `defaultTrack` 没变 → 不跟随；
 *   - `defaultLang` 从空串变成有效语种：跟随一次；用户手动改下拉：不跟随。
 */
export function reconcileSubtitleDefaults(
  local: SubtitleDefaults,
  defaults: SubtitleDefaults,
  seen: SubtitleDefaults,
): SubtitleDefaults & { seen: SubtitleDefaults } {
  const nextSeen = { track: defaults.track, lang: defaults.lang };
  return {
    track: defaults.track !== seen.track ? defaults.track : local.track,
    // 空默认值表示「还没有译文轨」，不覆盖用户选择。
    lang: defaults.lang && defaults.lang !== seen.lang ? defaults.lang : local.lang,
    seen: nextSeen,
  };
}

/**
 * `syncSubtitleDefaults()` 的纯逻辑：只返回**真正需要写回**的字段。
 *
 * 为什么不直接返回合并后的完整状态（2026-12-12 内存生命周期 P2 根因）：
 * `reconcileSubtitleDefaults` 每次都新建一个 `seen` 对象，调用方无条件写回时，
 * 那个读同一批字段的 `$effect`（`ExportView`）会被自己刚写的东西重新叫醒——
 * 一轮接一轮，`effect_update_depth_exceeded`（现场 170% CPU / 570 MB / 25 MB 日志）。
 * **返回空对象就表示「什么都不用写」**，effect 自然收敛。
 */
export function subtitleDefaultsPatch(
  local: SubtitleDefaults,
  defaults: SubtitleDefaults,
  seen: SubtitleDefaults,
): { track?: SubtitleTrack; lang?: string; seen?: SubtitleDefaults } {
  const next = reconcileSubtitleDefaults(local, defaults, seen);
  const patch: { track?: SubtitleTrack; lang?: string; seen?: SubtitleDefaults } = {};
  if (next.track !== local.track) patch.track = next.track;
  if (next.lang !== local.lang) patch.lang = next.lang;
  // `seen` 按值比较：它是「上一次看到的默认值」，值一样就没有写回的必要。
  if (next.seen.track !== seen.track || next.seen.lang !== seen.lang) patch.seen = next.seen;
  return patch;
}

/**
 * 时间轴坐标：归零 vs 保持原片绝对时间。
 *
 * W1-3：只要 `scoped` 为真，区间起止**恒传**（不再随 keepAbsolute 归零成 0/0），
 * 否则服务端 `clip_window()` 拿到 `(0,0)` 会返回 `None`，把片段导出悄悄变成全片。
 * 这一纯函数固定请求体的形状，单测直接断言三种组合。
 */
export function subtitleClipRequest(args: {
  scoped: boolean;
  start: number;
  end: number;
  label: string;
  keepAbsolute: boolean;
  segments?: { start: number; end: number; label?: string; chapterId?: string }[];
}): {
  clipStart: number;
  clipEnd: number;
  clipLabel: string;
  keepAbsolute: boolean;
  segments?: { start: number; end: number; label?: string; chapterId?: string }[];
} {
  const { scoped, start, end, label, keepAbsolute, segments } = args;
  return {
    clipStart: scoped ? start : 0,
    clipEnd: scoped ? end : 0,
    clipLabel: scoped ? label : '',
    keepAbsolute: scoped && keepAbsolute,
    ...(scoped && segments?.length ? { segments } : {}),
  };
}

/**
 * W1-4：字幕「按章拆分」——为每个章节生成一份独立的导出请求（各自归零）。
 *
 * 后端 `/api/cues/export` 已支持按 `clip_start/clip_end` 选段并归零；
 * 这里在前端串行按章调用同一接口（与 GUI 的「合并导出」走同一条后端路径，
 * 不引入第二套渲染逻辑），每章一份文件，最后汇总提示。
 * 单章 / 未开拆分时退回那一份基础请求，行为与旧版完全一致。
 */
export function subtitleSplitRequests(
  segments: { start: number; end: number; label?: string }[] | undefined,
  splitByChapter: boolean,
  base: {
    clipStart: number;
    clipEnd: number;
    clipLabel: string;
    keepAbsolute: boolean;
  },
): {
  clipStart: number;
  clipEnd: number;
  clipLabel: string;
  keepAbsolute: boolean;
}[] {
  if (!splitByChapter || !segments || segments.length < 2) return [base];
  return segments.map((seg) => ({
    clipStart: seg.start,
    clipEnd: seg.end,
    clipLabel: seg.label || '',
    // 每章各自归零（与面板开关 title「每章各出一份字幕，时间轴各自归零」一致）
    keepAbsolute: false,
  }));
}

/** 轨道对应的中文短标签（dock 摘要与导出按钮共用同一口径）。 */
export function trackLabel(track: SubtitleTrack): string {
  return track === 'both' ? '双语' : track === 'target' ? '译文' : '原文';
}
