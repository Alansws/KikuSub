/**
 * 整表提交时搬运 `cue.id`（2026-12-09，修 BUG-1 的纯逻辑部分）。
 *
 * 为什么需要它：`cue.id` 是**按内容算出来的**确定性号（`core/review_flags.make_cue_id`
 * = 起止时间 + 文本的 sha1），所以「改文本」必然换号。而疑难句标记、第二版对齐、
 * 校对断点都按 id / 时间锚点跟随，于是整表替换时不带原 id 就会**静默丢标记**：
 *
 * ```ts
 * // 错：改完文本重新构造，id 丢了 → /api/cues/replace-all 里 _copy 补出一个新号
 * app.cues.map((cue, i) => ({ start: cue.start, end: cue.end, text: next[i] }))
 *
 * // 对：原样回传 id
 * app.cues.map((cue, i) => ({ start: cue.start, end: cue.end, text: next[i], id: cue.id }))
 * ```
 *
 * 这条路径踩过两次（清理标点 / 查找替换），所以抽成函数让「搬运」只有一处实现，
 * 而不是散在每个调用点各写一遍 map。
 */

import type { Cue } from './api';

/** 提交给 `/api/cues/replace-all` 的单条载荷（`id` 必填，空串也照传）。 */
export interface ReplaceAllCue {
  start: number;
  end: number;
  text: string;
  id: string;
}

/**
 * 用新文本数组拼出整表提交载荷，**逐条保留原 `cue.id`**。
 *
 * `texts` 比 `cues` 短时缺的位置回填原文（宁可原样提交，也不要发一份错位数组）；
 * 时间码原样搬过去——渲染层不在这里做任何时间计算。
 */
export function cuesWithIds(cues: readonly Cue[], texts: readonly string[]): ReplaceAllCue[] {
  return cues.map((cue, index) => ({
    start: cue.start,
    end: cue.end,
    text: texts[index] ?? cue.text,
    // `Cue.id` 在类型上是可选的（旧工程没有 id），提交时统一收敛成空串：
    // 空串 = 「请服务端补号」，与 `Cue.id` 的既有约定一致。
    id: cue.id ?? '',
  }));
}
