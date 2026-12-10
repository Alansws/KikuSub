/**
 * 「添加空字幕」的时间与插入位次 —— **纯计算**（2026-12-09 从 `store.svelte.ts` 抽出）。
 *
 * 两种入口共用同一套落点规则：
 *
 * 1. **有框选**（在波形上拖出一段时间，然后右键「添加字幕」）：直接按这段选区铺一条，
 *    起止就是选区两端。旧实现不看去选区，永远在光标处居中插 0.8 秒，用户还得手动
 *    把字幕条拉回去对齐——2026-12-09 报障的就是这个。
 * 2. **没有框选**（快捷键 ⌘↩ / 在空隙里右键）：光标处居中插一条 0.8 秒，
 *    贴片尾时自动前移，保证至少 `MIN_CUE_LENGTH`。
 *
 * 两者的插入位次同口径：插在「第一条起点严格晚于新句起点」的行之前，保持按起点有序。
 * 这里不 import 任何东西，`node --test` 可以直接加载。
 */

/** 无选区时的默认空字幕时长（气声 / 模型识别为空 / 只想手打一个「啊」）。 */
export const INSERT_LENGTH = 0.8;

/** 最短字幕：与粘贴、切割的最小间隔保持一致。 */
export const MIN_CUE_LENGTH = 0.05;

/** 只读的字幕区间（子集，避免这个模块依赖 `api.ts` 的类型）。 */
export interface CueSpan {
  start: number;
  end: number;
}

export type InsertPlan =
  | { ok: true; start: number; end: number; index: number; duration: number }
  | { ok: false; reason: string };

const round3 = (value: number) => Math.round(value * 1000) / 1000;

/** 按起点排序的插入位次：第一条起点严格晚于 `start` 的行之前。 */
export function insertIndexFor(cues: readonly CueSpan[], start: number): number {
  const index = cues.findIndex((cue) => cue.start > start + 0.0005);
  return index < 0 ? cues.length : index;
}

/** 夹到 [0, media]：媒体时长为 0（未知）时只夹下界。 */
function clampSpan(start: number, end: number, media: number): { start: number; end: number } {
  const max = media > 0 ? media : Number.POSITIVE_INFINITY;
  const s = round3(Math.max(0, Math.min(start, max)));
  const e = round3(Math.max(s, Math.min(end, max)));
  return { start: s, end: e };
}

/**
 * 光标处居中插一条 `INSERT_LENGTH` 秒空字幕。
 *
 * 贴片尾时**前移**而不是截短：用户要的是「在这里放一条能打字的小条」，
 * 一条被截到 0.1 秒的条在波形上根本抓不住。
 */
export function planCueAt(input: {
  center: number;
  mediaDuration: number;
  cues: readonly CueSpan[];
}): InsertPlan {
  const media = Number(input.mediaDuration) || 0;
  const center = Number(input.center);
  if (!Number.isFinite(center)) return { ok: false, reason: '播放头位置无效，无法添加字幕' };
  let start = Math.max(0, center - INSERT_LENGTH / 2);
  let end = start + INSERT_LENGTH;
  if (media > 0 && end > media) {
    end = media;
    start = Math.max(0, end - INSERT_LENGTH);
  }
  const span = clampSpan(start, end, media);
  if (span.end - span.start < MIN_CUE_LENGTH) {
    return { ok: false, reason: '这里太靠近片尾，放不下一条字幕' };
  }
  return {
    ok: true,
    ...span,
    index: insertIndexFor(input.cues, span.start),
    duration: round3(span.end - span.start),
  };
}

/**
 * 按时间选区铺一条空字幕：起止就是选区两端（会夹到片长）。
 *
 * 不居中、不固定时长——选区是用户已经划好的，替他决定长度等于把活重做一遍。
 */
export function planCueInRange(input: {
  start: number;
  end: number;
  mediaDuration: number;
  cues: readonly CueSpan[];
}): InsertPlan {
  const media = Number(input.mediaDuration) || 0;
  const start = Number(input.start);
  const end = Number(input.end);
  if (!Number.isFinite(start) || !Number.isFinite(end) || end <= start) {
    return { ok: false, reason: '选区无效，无法按选区添加字幕' };
  }
  const span = clampSpan(start, end, media);
  if (span.end - span.start < MIN_CUE_LENGTH) {
    return { ok: false, reason: '这段选区太短，放不下一条字幕' };
  }
  return {
    ok: true,
    ...span,
    index: insertIndexFor(input.cues, span.start),
    duration: round3(span.end - span.start),
  };
}

/**
 * 右键那一刻「要不要按选区落条」。
 *
 * 三个条件同时成立才用选区，否则退回「光标处 0.8 秒」：
 * 1. 有选区；
 * 2. 右键落点在选区内（在选区外点右键 = 想在那里新起一条，不是想用选区）；
 * 3. 选区**不等于某一条已存在的字幕块**——点字幕块本身也会留下同区间的选区
 *    （单击块 = 选中它并框出它的区间），那时按选区插会立刻复制出一条完全重叠的
 *    空条，属于明显的误伤。
 *
 * 这一条是纯判定，表格右键（`t` = 该句起点）与波形右键共用。
 */
export function cueRangeForAdd(
  selection: { start: number; end: number } | null | undefined,
  cues: readonly CueSpan[],
  t: number,
): { start: number; end: number } | null {
  if (!selection) return null;
  const { start, end } = selection;
  if (!(end > start)) return null;
  const at = Number(t);
  if (!Number.isFinite(at)) return null;
  if (at < start - 1e-6 || at > end + 1e-6) return null;
  const sameAsCue = cues.some(
    (cue) => Math.abs(cue.start - start) <= 1e-3 && Math.abs(cue.end - end) <= 1e-3,
  );
  return sameAsCue ? null : { start, end };
}

/** 与多少条已有字幕重叠、最大重叠多少秒（提示用，不阻止插入）。 */
export function overlapWithCues(
  span: { start: number; end: number },
  cues: readonly CueSpan[],
): { count: number; seconds: number } {
  let count = 0;
  let seconds = 0;
  for (const cue of cues) {
    const overlap = Math.min(span.end, cue.end) - Math.max(span.start, cue.start);
    if (overlap > 0.001) {
      count += 1;
      seconds = Math.max(seconds, overlap);
    }
  }
  return { count, seconds: round3(seconds) };
}

/** 插入成功后的 toast 文案（按选区 / 光标两种落点各说各的，别让用户猜条从哪来）。 */
export function insertToastText(plan: { start: number; end: number }, byRange: boolean): string {
  if (!byRange) return '已插入 0.8 秒空字幕，直接输入文本即可';
  const duration = (plan.end - plan.start).toFixed(2);
  return `已按选区插入 ${duration} 秒空字幕，直接输入文本即可`;
}

/** 「添加字幕」右键菜单项右侧的说明文字（落点会在菜单里如实写出来）。 */
export function addCueHint(
  range: { start: number; end: number } | null | undefined,
): string {
  return range
    ? `按选区铺 ${(range.end - range.start).toFixed(2)} 秒`
    : '在光标处居中插入空字幕';
}
