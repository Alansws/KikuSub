/**
 * 选区 → 字幕下标的纯函数（段三从 ReviewView 抽出来）。
 *
 * 为什么抽出来：`ReviewView.svelte` 有行数预算（只许变短），而这两个函数是纯的、
 * 和界面无关；同时「另一引擎复核」的批量入口也要用同一套口径——两处各写一份
 * 就会出现「删除选中的」和「复核选中的」覆盖范围不一致。
 *
 * 字幕用 `${start}:${end}` 作键（与轨道块、合并逻辑一致）；时间改了键就变了，
 * 这是刻意的：改了时间的字幕不该再被当成原来那块。
 */

import type { Cue } from './api';

export function laneKey(cue: Cue): string {
  return `${cue.start}:${cue.end}`;
}

/**
 * 一条字幕对应的时间选区（点行 / 点底部轨道块时使用）。
 *
 * 零长度或倒序的字幕不产生选区——那种时间轴本身就不合法，写成选区只会让
 * 「转写选区」提交一个空区间。返回 null 时调用方应保持当前选区不变。
 */
export function cueRange(cue: Cue | null | undefined): { start: number; end: number } | null {
  if (!cue || !(cue.end > cue.start)) return null;
  return { start: cue.start, end: cue.end };
}

/** ⌘ 多选：有就移除、没有就追加（返回新数组，调用方负责赋值）。 */
export function toggleLaneSelection(keys: string[], key: string): string[] {
  return keys.includes(key) ? keys.filter((item) => item !== key) : [...keys, key];
}

/**
 * ⌘ 单击一次之后的选中集合。
 *
 * 关键点：**没做过多选时，基准是"当前这一句"**——用户已经单击选中了第 3 句，
 * 再 ⌘ 点第 4 句，期望是 {3,4}，而不是"只有 4"。早期实现只从空集合起算，
 * 于是 ⌘ 点第二句只得到 1 条、工具条不出现（2026-11-14 实测反馈）。
 *
 * 返回 `kept` 表示刚点的那一块是否仍在集合里（取消选中时不能让当前行留在外面）。
 * 集合不允许变成空：取消到空时保留刚点的那块，因为总要有一句是"当前句"。
 */
export function stepSelection(
  keys: string[],
  anchorKey: string,
  clickedKey: string,
): { keys: string[]; kept: boolean } {
  const base = keys.length ? keys : anchorKey ? [anchorKey] : [];
  const next = toggleLaneSelection(base, clickedKey);
  if (!next.length) return { keys: [clickedKey], kept: true };
  return { keys: next, kept: next.includes(clickedKey) };
}

/** 时间点落在哪条字幕里（不含"回退到当前选中"的兜底）。 */
export function cueIndexAtTime(cues: Cue[], time: number): number {
  for (let i = 0; i < cues.length; i += 1) {
    if (cues[i].start <= time && time <= cues[i].end) return i;
  }
  return -1;
}

/**
 * 删除一句之后按 `↓` / `↑` 该落到哪一句（2026-12-14 用户报障）。
 *
 * 根因：`deleteSelectedNow()` 删掉下标 `anchor` 后，把 `play.selected` 设成
 * 「顶上来的下一句 C」，但**没有 seek 播放头**（`play.time` 还停在被删句 B 的
 * 空档里）。随后按 `↓` 走的是通用的 `selected + 1`，于是从 C 又往后跳一句到 D，
 * C 被固定跳过——用户看到的是「删完按 ↓ 总漏一句」。
 *
 * 所以删除后不再假装「当前句是 C」，而是记下 `deletedAnchor`（被删的位置）：
 *
 * - `↓`（`delta > 0`）→ `min(anchor, count-1)`：正好是被删句之后的下一句 C；
 * - `↑`（`delta < 0`）→ `max(0, anchor-1)`：正好是被删句之前的上一句 A；
 * - 没有删除锚点（正常上下句导航）→ 老的 `clamp(selected + delta)`。
 *
 * `count === 0`（删光了）返回 `-1`，调用方据此不动选中。
 */
export function stepIndexAfterDelete(
  count: number,
  selected: number,
  deletedAnchor: number | null,
  delta: number,
): number {
  if (count <= 0) return -1;
  if (deletedAnchor !== null) {
    if (delta > 0) return Math.min(deletedAnchor, count - 1);
    if (delta < 0) return Math.max(0, deletedAnchor - 1);
  }
  return Math.max(0, Math.min(count - 1, selected + delta));
}

/**
 * 选中下标夹到合法范围（撤销 / 重做 / 历史跳转兜底）。
 *
 * 删光字幕时 `play.selected` 会是 -1；撤销把字幕找回来后，旧实现只夹了上界，
 * 右侧检查器继续停在「这一条已删除」。`count <= 0` 返回 -1，否则夹到
 * `[0, count - 1]`。
 */
export function clampSelectedIndex(selected: number, count: number): number {
  if (count <= 0) return -1;
  return Math.max(0, Math.min(count - 1, selected));
}

/** 按轨道块的键找下标（⌘ 多选用的就是键）。 */
export function indicesForLaneKeys(cues: readonly Cue[], keys: readonly string[]): number[] {
  if (!keys.length) return [];
  const wanted = new Set(keys);
  const out: number[] = [];
  cues.forEach((cue, index) => {
    if (wanted.has(laneKey(cue))) out.push(index);
  });
  return out;
}

/**
 * 删除目标：**当前句优先**，只有当前句已不在表里时才回退到轨道多选。
 *
 * 2026-12-10 修 bug（用户报障，按 S 删错句）：原来「轨道多选优先」，而
 * `laneSelection` 几乎永远是**一条**（单击行 / 点字幕块 / `selectCue()` 都会写成
 * `[这一块]`），于是它就是「上一次点过的那句」的残留。播放头往前走到下一句、
 * 那个「自动跟随当前行」的 effect 已经把 `play.selected` 改成了下一句，此时按
 * 删除键，`deleteTargets()` 却把上一次点过、早已滚出视线的旧句删掉——用户看到的
 * 是「删了别的那一句」，而且那一句还可能是刚编辑过的（它正好是 `laneSelection`
 * 的来源）。
 *
 * 语义因此改成与「块多选」一致的判定：**只有真正的多选（≥2 块）才算覆盖当前句**。
 * 单选残留不参与决策，当前句就是唯一目标。多选时如果当前句被播放头带出了选区
 * （经典场景：⌘ 选了三块，播放头继续往前走），仍然保留多选语义并删整个集合——
 * 那正是用户显式选出来的一批，不能因为播放头跑开就被缩成一句。
 */
export function deleteTargets(cues: Cue[], laneKeys: string[], selected: number): number[] {
  const current = selected >= 0 && selected < cues.length ? selected : -1;
  const fromLane = indicesForLaneKeys(cues, laneKeys);
  // 真正的多选（≥2 块）优先：那是用户显式选出来的一批，播放头跑开不该缩小它。
  if (fromLane.length >= 2) return fromLane;
  if (current >= 0) return [current];
  // 当前句没了（表被替换 / 下标越界）才回退到单选残留。
  return fromLane.length === 1 ? fromLane : [];
}

/** 时间区间里的字幕下标（框选后右键合并、复核选区都用它）。 */
export function indicesInRange(cues: readonly Cue[], start: number, end: number): number[] {
  const out: number[] = [];
  cues.forEach((cue, index) => {
    if (cue.start < end && cue.end > start) out.push(index);
  });
  return out;
}

export interface CueBlock {
  key: string;
  start: number;
  end: number;
  indices: number[];
}

/**
 * 底部字幕轨道上 x 处的字幕块。
 * 双语 SRT 的日/中两行共享同一区间，必须作为一块整体移动；这里返回整块的下标。
 * 嵌套块取像素宽度更小的那块（内层优先）。
 */
export function cueBlockAtX(
  cues: Cue[],
  x: number,
  xOf: (time: number) => number,
): CueBlock | null {
  const seen = new Set<string>();
  let bestKey = '';
  let bestSpan = Number.POSITIVE_INFINITY;
  for (const cue of cues) {
    const key = laneKey(cue);
    if (seen.has(key)) continue;
    seen.add(key);
    const x0 = xOf(cue.start);
    const x1 = xOf(cue.end);
    if (x < x0 - 1 || x > x1 + 1) continue;
    const span = x1 - x0;
    if (span < bestSpan) {
      bestSpan = span;
      bestKey = key;
    }
  }
  if (!bestKey) return null;
  const indices: number[] = [];
  cues.forEach((cue, index) => {
    if (laneKey(cue) === bestKey) indices.push(index);
  });
  if (!indices.length) return null;
  const first = cues[indices[0]];
  return { key: bestKey, start: first.start, end: first.end, indices };
}

export interface CueRangeSelection {
  indices: number[];
  keys: string[];
  start: number;
  end: number;
}

/**
 * ⇧ 连选（文件系统那套）：锚点行到目标行之间（含两端）整块选中，
 * 同时给出「首块起点 → 末块终点」的时间选区，供用户在音轨上微调后再同步。
 *
 * 下标按表格行算，所以双语/三语同区间的多行会被整块覆盖；keys 去重，
 * 同一块只算一次。锚点应当是上一次普通单击 / ⌘ 单击的那一行。
 */
export function rangeSelection(
  cues: Cue[],
  anchor: number,
  target: number,
): CueRangeSelection | null {
  if (!cues.length) return null;
  const lo = Math.max(0, Math.min(anchor, target));
  const hi = Math.min(cues.length - 1, Math.max(anchor, target));
  const indices: number[] = [];
  const keys = new Set<string>();
  let start = Number.POSITIVE_INFINITY;
  let end = Number.NEGATIVE_INFINITY;
  for (let i = lo; i <= hi; i += 1) {
    const cue = cues[i];
    if (!cue) continue;
    indices.push(i);
    keys.add(laneKey(cue));
    start = Math.min(start, cue.start);
    end = Math.max(end, cue.end);
  }
  if (!indices.length || !Number.isFinite(start) || !Number.isFinite(end)) return null;
  return { indices, keys: [...keys], start, end };
}

/** 时间选区内与字幕轨重叠的块键（拖选区手柄时让「已选 N 块」跟着走）。 */
export function keysInRange(cues: Cue[], start: number, end: number): string[] {
  const keys = new Set<string>();
  for (const cue of cues) {
    if (cue.start < end && cue.end > start) keys.add(laneKey(cue));
  }
  return [...keys];
}

/**
 * 带重叠容差的时间选区块键（避免拖拽框选擦边 1px 误选邻句）。
 *
 * 仅当重叠时长 `ov >= minOverlapSec`（默认 80ms）、或占该句时长比例 `>= minRatio`
 * （默认 15%）、或该句被选区完全包含时才纳入结果。
 */
export function keysInRangeTolerant(
  cues: readonly Cue[],
  start: number,
  end: number,
  opts: { minRatio?: number; minOverlapSec?: number } = {},
): string[] {
  const minRatio = opts.minRatio ?? 0.15;
  const minOverlapSec = opts.minOverlapSec ?? 0.08;
  const keys = new Set<string>();
  for (const cue of cues) {
    const key = laneKey(cue);
    if (keys.has(key)) continue;
    const ov = Math.min(cue.end, end) - Math.max(cue.start, start);
    if (ov <= 0) continue;
    const dur = Math.max(cue.end - cue.start, 0.001);
    const contained = cue.start >= start && cue.end <= end;
    if (ov >= minOverlapSec || ov / dur >= minRatio || contained) {
      keys.add(key);
    }
  }
  return [...keys];
}

/**
 * 更新 ⇧ 连选锚点：多选期间（laneCount > 1）锁定锚点；
 * 单选态下仅当命中有效下标（>= 0）时刷新，防止空隙点击把锚点洗成 -1。
 */
export function nextRangeAnchor(
  currentAnchor: number,
  laneCount: number,
  nextSelected: number,
): number {
  if (laneCount > 1) return currentAnchor;
  return nextSelected >= 0 ? nextSelected : currentAnchor;
}

/** 根据已选块键计算连续时间选区（仅 ≥2 块且连续时返回区间，否则 null）。 */
export function selectionForLaneKeys(
  cues: readonly Cue[],
  keys: readonly string[],
): { start: number; end: number } | null {
  const indices = indicesForLaneKeys(cues, keys);
  if (indices.length < 2 || !isContiguous(indices)) return null;
  return { start: cues[indices[0]].start, end: cues[indices[indices.length - 1]].end };
}

export interface CueDragSpec {
  start: number;
  end: number;
  edge: 'move' | 'start' | 'end';
  anchorT: number;
}

/**
 * 拖字幕块 / 拖两端的落点：只算时间，不碰状态。
 * 块整体平移按「抓取时的相对位置」保持时长；两端各自夹在 0.05 秒以上，
 * 并限制在影片时长内。结果按毫秒取整，避免浮点尾巴写进 SRT。
 */
export function cueDragTimes(
  drag: CueDragSpec,
  t: number,
  max: number,
): { start: number; end: number } {
  const minDur = 0.05;
  let start = drag.start;
  let end = drag.end;
  if (drag.edge === 'move') {
    const dur = drag.end - drag.start;
    start = Math.max(0, Math.min(Math.max(0, max - dur), drag.start + (t - drag.anchorT)));
    end = start + dur;
  } else if (drag.edge === 'start') {
    start = Math.max(0, Math.min(drag.end - minDur, t));
  } else {
    end = Math.min(max, Math.max(drag.start + minDur, t));
  }
  return {
    start: Math.round(start * 1000) / 1000,
    end: Math.round(end * 1000) / 1000,
  };
}

export interface CueNeighborBounds {
  /** 前一条字幕的结束时间（没有前一条时为 0）。 */
  prevEnd: number;
  /** 后一条字幕的开始时间（没有后一条时为 `Infinity`）。 */
  nextStart: number;
}

/**
 * 被拖动这一块**紧邻**的前后边界（2026-11-27）。
 *
 * 波形底部拖字幕条时要有物理阻挡：拖左缘不能早于前一条的 out 点，拖右缘不能
 * 晚于后一条的 in 点，整体平移时整块被夹在这两条边界之间。双语同区间的多行
 * 属于同一块，必须先排除，否则会把自己算成邻居。
 *
 * 与邻居本来就重叠的字幕不参与计算（那是已经坏掉的时间轴，挡住反而拖不动）；
 * 没有邻居时分别返回 0 / Infinity，调用方 clamp 时自然不生效。
 */
export function neighborBounds(
  cues: readonly Cue[],
  indices: readonly number[],
): CueNeighborBounds {
  const dragged = new Set(indices);
  let blockStart = Number.POSITIVE_INFINITY;
  let blockEnd = Number.NEGATIVE_INFINITY;
  for (const index of indices) {
    const cue = cues[index];
    if (!cue) continue;
    blockStart = Math.min(blockStart, cue.start);
    blockEnd = Math.max(blockEnd, cue.end);
  }
  if (!Number.isFinite(blockStart)) return { prevEnd: 0, nextStart: Number.POSITIVE_INFINITY };
  let prevEnd = 0;
  let nextStart = Number.POSITIVE_INFINITY;
  cues.forEach((cue, index) => {
    if (dragged.has(index)) return;
    if (cue.end <= blockStart + 1e-6) prevEnd = Math.max(prevEnd, cue.end);
    else if (cue.start >= blockEnd - 1e-6) nextStart = Math.min(nextStart, cue.start);
  });
  return { prevEnd, nextStart };
}

/**
 * 把一次拖动结果夹到相邻边界里：最紧只贴到 0ms 间隙，绝不越界压到邻居。
 *
 * - 拖左缘：不得早于 `prevEnd`；拖右缘：不得晚于 `nextStart`；
 * - 整体平移：整块落在这两条边界之间（放得下时）；
 * - 整块比空档还宽（本来就与邻居重叠）时不阻挡，让用户能拖开它。
 *
 * **已经坏掉的时间轴（拖动前就重叠）必须有退路**（2026-11-27 复核）：
 * 传了 `origin`（拖动开始时的起止）时，边界判定改用以它为准——否则
 * 「本来就是重叠的两条」一按下就被 `max(start, prevEnd)` 弹到 `prevEnd`，
 * 抓手瞬移、用户以为卡死；往左继续拉也拉不动。
 *
 * 1. **原本不重叠**：老的硬夹法（不允许制造新的重叠）；
 * 2. **原本就与前一条重叠**：只许**朝分离方向**（入点往右）走，
 *    不许把重叠拖得更深；
 * 3. **绝不出翻转 / 零长度**：`end - start ≥ 0.05` 是最后一道闸，
 *    它优先于第 2 条（短于最短时长的字幕本来就不合法）。
 *
 * 返回毫秒取整后的时间，与 `cueDragTimes` 同口径；调用方用同一份结果同时画
 * 拖动预览和提交，**松手落盘与拖动画面因此完全一致**。
 */
export function clampCueDrag(
  times: { start: number; end: number },
  edge: 'move' | 'start' | 'end',
  bounds: CueNeighborBounds,
  origin?: { start: number; end: number },
): { start: number; end: number } {
  const minDur = 0.05;
  const prevEnd = Math.max(0, bounds.prevEnd);
  const nextStart = bounds.nextStart;
  const EPS = 1e-6;
  let start = times.start;
  let end = times.end;
  // 没给基准（老调用方 / 单测直接喂结果）时退回硬夹法：没有「原本重叠」这个
  // 上下文，就不该猜，宁可严格一点。
  const baseStart = origin ? origin.start : null;
  const baseEnd = origin ? origin.end : null;

  if (edge === 'start') {
    // 原本就与前一条重叠：把 prevEnd 当软边界——只挡「越拖越叠」，
    // 朝分离方向（入点往右）一律放行，否则这种块一按下就弹走、拖不动。
    const overlapping = baseStart !== null && baseStart < prevEnd - EPS;
    start = overlapping ? Math.max(start, Math.min(baseStart, prevEnd)) : Math.max(start, prevEnd);
    // 最短时长优先于「不许更重叠」：宁可贴住也不做负长度。
    start = Math.min(start, end - minDur);
  } else if (edge === 'end') {
    const overlapping = baseEnd !== null && baseEnd > nextStart + EPS;
    end = overlapping ? Math.min(end, Math.max(baseEnd, nextStart)) : Math.min(end, nextStart);
    end = Math.max(end, start + minDur);
  } else {
    const dur = end - start;
    const low = prevEnd;
    const high = nextStart - dur;
    if (high >= low) {
      // 空档放得下：整块夹进去（本来就重叠时这一步等于顺手把它贴齐）。
      start = Math.min(Math.max(start, low), high);
      end = start + dur;
    } else {
      // 空档放不下 = 整块比间隙还宽：不硬夹（否则这条根本拖不动）。
      // 时长由 `cueDragTimes` 保证，这里只兜住「翻转 / 零长度」。
      if (end - start < minDur) end = start + minDur;
    }
  }
  if (end - start < minDur) end = start + minDur;
  return {
    start: Math.round(start * 1000) / 1000,
    end: Math.round(end * 1000) / 1000,
  };
}

export interface CueDragState {
  indices: number[];
  start: number;
  end: number;
  edge: 'move' | 'start' | 'end';
  anchorT: number;
  curStart: number | null;
  curEnd: number | null;
  /** 拖动开始时冻结的吸附候选（含当时播放头）。 */
  snapTargets: number[];
  /** 拖动开始时冻结的前后邻居边界（0ms 贴齐，不越界）。 */
  bounds: CueNeighborBounds;
  activeGuide: number | null;
}

/**
 * 这次拖动到底有没有改动时间？
 *
 * 只是「点了一下字幕块」（按下即松开、指针没动）时不能写盘，否则一次点击会
 * 变成一步历史、还会把播放头跳走。判定抽在这里是为了给 `ReviewView` 腾行数
 * （红线 11），同时让「阈值 1e-6」只有一处。
 */
export function cueDragMoved(drag: CueDragState): boolean {
  if (drag.curStart === null || drag.curEnd === null) return false;
  return (
    Math.abs(drag.curStart - drag.start) > 1e-6 || Math.abs(drag.curEnd - drag.end) > 1e-6
  );
}

export interface CueDragPlan {
  edge: 'move' | 'start' | 'end';
  /** 直接赋给 `ReviewView` 的 `cueDrag`。 */
  drag: CueDragState;
  /** 与 `edge` 对应的拖动手势名（`cue-move` / `cue-l` / `cue-r`）。 */
  mode: string;
  /** 手势对应的光标。 */
  cursor: string;
}

/**
 * 按下字幕块时决定「拖哪一端」并冻结这次拖动的全部参照。
 *
 * 全景视图里很短的一句可能只有几像素宽：边缘抓手会互相重叠，这时整块都当
 * **移动**处理，否则根本拖不动（这条阈值 `EDGE * 3` 是用户报障过的行为，
 * 不在组件里另写一份）。
 *
 * 纯函数：命中半径、吸附候选、邻句边界都在这里一次算好，组件只赋值。
 */
export function planCueDrag(
  cues: readonly Cue[],
  block: CueBlock,
  x: number,
  xOf: (time: number) => number,
  anchorT: number,
  playhead: number,
  duration: number,
  edgePx = 6,
  snapTargets: number[] = [],
): CueDragPlan {
  const pixelWidth = Math.abs(xOf(block.end) - xOf(block.start));
  const edge: 'move' | 'start' | 'end' =
    pixelWidth < edgePx * 3
      ? 'move'
      : Math.abs(x - xOf(block.start)) <= edgePx
        ? 'start'
        : Math.abs(x - xOf(block.end)) <= edgePx
          ? 'end'
          : 'move';
  return {
    edge,
    mode: edge === 'move' ? 'cue-move' : edge === 'start' ? 'cue-l' : 'cue-r',
    cursor: edge === 'move' ? 'grabbing' : 'ew-resize',
    drag: {
      indices: block.indices,
      start: block.start,
      end: block.end,
      edge,
      anchorT,
      curStart: null,
      curEnd: null,
      snapTargets,
      bounds: neighborBounds(cues, block.indices),
      activeGuide: null,
    },
  };
}

export interface MergePlan {
  /** 真正要合并的下标（升序）；空数组 = 这次不该出现「合并」。 */
  indices: number[];
  /**
   * 选中集合不连续（例如 ⌘ 选了 1、3、5 而 2、4 没选）。
   *
   * 合并的语义是「把区间 [首, 末] 压成一条」（服务端 `Session.merge_cues`
   * 要求下标连续，不连续直接 422），所以中间没选中的行会被**顺带吞掉**。
   * 这不是用户表达的意图，也不能让用户点下去才看到报错——菜单要把这一项藏掉 /
   * 置灰，并说明「需连续选择」。底部字幕表与波形走同一个判断，所以两处永远一致。
   */
  blocked: 'gap' | null;
  /** 拦下时菜单上要显示的原因（不给菜单就恒为空串）。 */
  reason: string;
}

const EMPTY_MERGE: MergePlan = { indices: [], blocked: null, reason: '' };

/** 下标是否连续（含去重后的判定）。 */
export function isContiguous(indices: readonly number[]): boolean {
  if (indices.length < 2) return false;
  const sorted = [...new Set(indices)].sort((a, b) => a - b);
  for (let i = 1; i < sorted.length; i += 1) {
    if (sorted[i] !== sorted[i - 1] + 1) return false;
  }
  return true;
}

/**
 * 右键「合并」的目标（波形主体 / 底部轨道条 / 字幕表整行共用）。
 *
 * **明确的多选优先于时间选区**：⌘ 多选是用户当下的直接意图，而时间选区可能
 * 是上一次单击留下的。以前这里先看选区，导致波形上 ⌘ 选了三块再右键只显示
 * 「切割」——用户得回表格重新选一遍。
 *
 * 三条与「底部表格完全一致」的保证：
 * 1. 目标来自同一次调用（组件不再各写一份）；
 * 2. 少于 2 条不出现「合并」；
 * 3. **不连续的选择被拦下**（`blocked = 'gap'`），绝不把中间未选中的行吞掉，
 *    也不让用户点了才收到 422。
 */
export function mergeTargetsFor(
  cues: readonly Cue[],
  laneKeys: readonly string[],
  selection: { start: number; end: number } | null | undefined,
): MergePlan {
  if (!cues.length) return EMPTY_MERGE;
  const fromLane = laneKeys.length >= 2 ? indicesForLaneKeys(cues, laneKeys) : [];
  const fromRange =
    selection && selection.end - selection.start > 0.08
      ? indicesInRange(cues, selection.start, selection.end)
      : [];
  // 哪一路更「明确」就用哪一路；两路都不足 2 条时没有合并。
  const indices = fromLane.length >= 2 ? fromLane : fromRange;
  if (indices.length < 2) return EMPTY_MERGE;
  if (!isContiguous(indices)) {
    return {
      indices: [],
      blocked: 'gap',
      reason: `选中的 ${indices.length} 句不连续，合并会把中间没选的行一起吞掉`,
    };
  }
  return { indices, blocked: null, reason: '' };
}

export type WaveHitZone = 'ruler' | 'lane' | 'playhead' | 'wave';

export interface WaveHitZones {
  rulerH: number;
  laneH: number;
  resizeH: number;
  playheadGrab: number;
}

/**
 * 波形画布的纵向命中分区。
 *
 * 顶部刻度条始终优先；底部字幕轨道（含高度拖拽条上方的整条轨道）次之——
 * 播放头 ±8px 擦洗热区只覆盖波形主体，不能向下穿透压住底部字幕轨道，否则
 * 播放头停在字幕条左/右端时用户根本抓不住字幕端。
 */
export function waveHitZone(
  pt: { x: number; y: number; h: number },
  playheadX: number,
  zones: WaveHitZones,
): WaveHitZone {
  if (pt.y <= zones.rulerH + 1) return 'ruler';
  if (pt.y >= pt.h - zones.resizeH - zones.laneH) return 'lane';
  if (Math.abs(pt.x - playheadX) <= zones.playheadGrab) return 'playhead';
  return 'wave';
}
