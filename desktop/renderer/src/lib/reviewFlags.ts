/**
 * 疑难句标记的渲染层纯计算（2026-12-08）。
 *
 * 与 `core/review_flags.py` 同一套语义，但这里只做界面要用的**只读推导**：
 * 哪几行有标记、筛出来的行序、上一条 / 下一条、以及「标记句的音频片段」参数。
 * 写操作全部走服务端（`api.toggleUncertain` / `api.setUncertain`），
 * 这样标记才能和字幕共用同一条 50 步历史。
 *
 * 零运行时相对导入：`node --test` 直接加载 `.ts` 时 ESM 不给无扩展名路径补 `.ts`
 * （与 `lib/reviewBookmark.ts` 同一约定）。
 */
import type { Cue, UncertainFlag } from './api';

export type UncertainStatus = NonNullable<UncertainFlag['status']>;

/** 查找某句对应的疑难标记对象。 */
export function flagForCue(
  cue: Cue | null | undefined,
  flags: readonly UncertainFlag[] | null | undefined,
): UncertainFlag | null {
  const id = String(cue?.id || '');
  if (!id) return null;
  for (const flag of flags || []) {
    if (flag?.id === id) return flag;
  }
  return null;
}

/** 归一化疑难状态（旧数据缺省回落为 `open`）。 */
export function flagStatusOf(flag: UncertainFlag | null | undefined): UncertainStatus {
  const st = flag?.status;
  if (st === 'reviewed' || st === 'needs_human') return st;
  return 'open';
}

/** 已复核（绿旗）且仍在当前表中的疑难句数。 */
export function reviewedFlagCount(
  cues: readonly Cue[],
  flags: readonly UncertainFlag[] | null | undefined,
): number {
  if (!flags?.length) return 0;
  const byId = new Map<string, UncertainFlag>();
  for (const flag of flags) {
    const id = String(flag?.id || '');
    if (id) byId.set(id, flag);
  }
  let count = 0;
  for (const cue of cues) {
    const id = String(cue?.id || '');
    if (!id) continue;
    const f = byId.get(id);
    if (f && flagStatusOf(f) === 'reviewed') count += 1;
  }
  return count;
}

/** 该疑难标记是否带有值得悬停展示的详情（人工备注 / 复核说明 / Diff）。 */
export function hasFlagDetails(flag: UncertainFlag | null | undefined): boolean {
  if (!flag) return false;
  if (String(flag.note || '').trim()) return true;
  if (String(flag.agent_note || '').trim()) return true;
  if (flag.diff && Object.keys(flag.diff).length > 0) return true;
  return false;
}

/** 标记 id 集合（跳过空串：没有 id 的旧响应不该把第 0 句误当成标记句）。 */
export function flaggedIds(flags: readonly UncertainFlag[] | null | undefined): Set<string> {
  const out = new Set<string>();
  for (const flag of flags || []) {
    const id = String(flag?.id || '');
    if (id) out.add(id);
  }
  return out;
}

/** 这一句是否有疑难标记。 */
export function isCueFlagged(
  cue: Cue | null | undefined,
  flags: readonly UncertainFlag[] | null | undefined,
): boolean {
  const id = String(cue?.id || '');
  if (!id) return false;
  for (const flag of flags || []) {
    if (flag?.id === id) return true;
  }
  return false;
}

/** 标记 → 当前表里的行号（升序，去重）。对不上的标记直接跳过。 */
export function flaggedRows(
  cues: readonly Cue[],
  flags: readonly UncertainFlag[] | null | undefined,
): number[] {
  const ids = flaggedIds(flags);
  if (!ids.size) return [];
  const rows: number[] = [];
  for (let i = 0; i < cues.length; i += 1) {
    const id = String(cues[i]?.id || '');
    if (id && ids.has(id)) rows.push(i);
  }
  return rows;
}

/** 有效标记数（只算仍能对上当前表的句子）。 */
export function flaggedCount(
  cues: readonly Cue[],
  flags: readonly UncertainFlag[] | null | undefined,
): number {
  return flaggedRows(cues, flags).length;
}

/**
 * 筛选后的行号列表。
 *
 * `only` 关掉时返回全表（「清除筛选回到全量列表」就是这个开关，而不是另一套
 * 列表状态——筛选只是视图，不改变字幕表本身）。
 */
export function visibleRows(
  cues: readonly Cue[],
  flags: readonly UncertainFlag[] | null | undefined,
  only: boolean,
): number[] {
  if (!only) return cues.map((_, index) => index);
  return flaggedRows(cues, flags);
}

/**
 * 上一条 / 下一条疑难句。
 *
 * 从当前句出发按**环形**走（最后一条再往下回到第一条），这样用户在一屏里连续
 * 按也不会卡在末尾；当前句本身不是疑难句时，往下取「第一条比它大的标记句」，
 * 没有就绕回第一条。
 */
export function stepFlaggedRow(
  cues: readonly Cue[],
  flags: readonly UncertainFlag[] | null | undefined,
  selected: number,
  delta: number,
): number {
  const rows = flaggedRows(cues, flags);
  if (!rows.length) return -1;
  const at = rows.indexOf(selected);
  if (at >= 0) {
    return rows[(at + (delta >= 0 ? 1 : -1) + rows.length) % rows.length];
  }
  if (delta >= 0) {
    for (const row of rows) if (row > selected) return row;
    return rows[0];
  }
  for (let i = rows.length - 1; i >= 0; i -= 1) {
    if (rows[i] < selected) return rows[i];
  }
  return rows[rows.length - 1];
}

/** 筛选条上的计数文案：「疑难 7」/「疑难 7 · 第 3 条」。 */
export function flagCountLabel(count: number, position = -1): string {
  if (count <= 0) return '疑难 0';
  if (position >= 0 && position < count) return `疑难 ${count} · 第 ${position + 1} 条`;
  return `疑难 ${count}`;
}

/** 表格行 / 波形字幕块的标记提示。 */
export function flagTitle(flagged: boolean): string {
  return flagged
    ? '人工标记「待回听 / 低把握」：点这里取消（⌘Z 可撤回）'
    : '标记为待回听 / 低把握（人工回顾状态，不改字幕文本）';
}

/**
 * 音频片段导出的建议文件名。
 *
 * 与后端 `core/audio_clip.py` 的 `clip_filename` 同口径（渲染层只用来给原生
 * 保存对话框填默认值；最终名字以服务端返回的落盘路径为准）。
 */
export function clipFileName(
  mediaName: string,
  index: number,
  start: number,
  end: number,
): string {
  const stem = sanitizeStem(mediaName);
  const number = Math.max(1, Math.floor(index) + 1);
  return `${stem} - #${String(number).padStart(4, '0')} ${timeTag(start)}-${timeTag(end)}.wav`;
}

function sanitizeStem(text: string): string {
  const cleaned = Array.from(String(text || ''))
    .map((ch) => ('/\\:*?"<>|\n\r\t'.includes(ch) || ch.charCodeAt(0) < 32 ? '_' : ch))
    .join('')
    .trim()
    .replace(/^\.+/, '')
    .replace(/[ .]+$/, '');
  return (cleaned || 'clip').slice(0, 60).replace(/[ .]+$/, '') || 'clip';
}

function timeTag(seconds: number): string {
  const value = Math.max(0, Number(seconds) || 0);
  const minutes = Math.floor(value / 60);
  const rest = value - minutes * 60;
  return `${String(minutes).padStart(2, '0')}m${rest.toFixed(3).padStart(6, '0')}s`;
}

/** 片段时长文案：「3.00s（含前后各 0.5s 留白）」。 */
export function clipSummaryLabel(duration: number, pad: number): string {
  const body = `${duration.toFixed(2)}s`;
  return pad > 0 ? `${body}（含前后各 ${pad}s 留白）` : body;
}
