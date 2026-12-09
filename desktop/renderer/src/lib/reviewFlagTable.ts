/**
 * 疑难句筛选的**表格视图适配**（2026-12-08，纯计算）。
 *
 * 核对表是虚拟列表：`view.rows` 是 `app.cues` 的一个切片，行号由
 * `view.rowStart + k` 推出。筛选（只看疑难句）不能改字幕表本身，也不能改行高
 * 与滚动口径——否则「点波形跳转 / 播放头跟随 / 块内多行」全都会错位。
 *
 * 所以筛选做成**行号投影**：
 *
 * - 全量模式：`rows` 仍是原切片，行号 = `rowStart + k`（行为零变化）；
 * - 筛选模式：`rows` 变成「被标记的那些句」，行号 = `app.cues` 里的真实下标
 *   （表格用 `rowIndex` 回调取，不再自己算）。
 *
 * 这个模块把「窗口 → 要渲染的行 + 每行的真实下标」的换算集中成一处，
 * `ReviewTable` 只消费结果，`ReviewView` 里不再堆条件分支（红线 11 的行数预算）。
 */
import type { Cue } from './api';

export interface RowProjection {
  /** 要渲染的行（`Cue` 本身，表格只读 start/end/text）。 */
  rows: Cue[];
  /** 与 `rows` 一一对应的**真实下标**（在 `app.cues` 里）。 */
  indices: number[];
  /** 顶部占位高度：全量模式 = 已滚过行数 × 行高；筛选模式为 0（列表本身就是筛选结果）。 */
  padTop: number;
  padBottom: number;
  /** 表头 / 状态条用的「当前视图里一共几行」。 */
  total: number;
}

/**
 * 计算表格当前要渲染的行。
 *
 * @param cues   全量表
 * @param rows   已按虚拟窗口切好的行（全量模式下是切片；筛选模式下是筛选结果）
 * @param rowStart 切片起点（全量模式有效）
 * @param rowH   行高
 * @param filtered 是否处于「只看疑难句」
 */
export function projectRows(
  cues: readonly Cue[],
  rows: readonly Cue[],
  rowStart: number,
  rowH: number,
  filtered: boolean,
): RowProjection {
  if (!filtered) {
    const start = Math.max(0, Math.min(rowStart, cues.length));
    const safeRows = Array.from(rows);
    const indices = safeRows.map((_, k) => start + k);
    const below = Math.max(0, cues.length - (start + safeRows.length));
    return {
      rows: safeRows,
      indices,
      padTop: start * rowH,
      padBottom: below * rowH,
      total: cues.length,
    };
  }
  // 筛选模式：`rows` 已经是筛选后的整表（不是什么窗口切片），直接用真实下标。
  const safeRows = Array.from(rows);
  const indices = safeRows.map((cue) => cueIndexByIdentity(cues, cue));
  return {
    rows: safeRows,
    indices,
    padTop: 0,
    padBottom: 0,
    total: safeRows.length,
  };
}

/** 按句对象在 `app.cues` 里找回真实下标；找不到返回 -1（调用方跳过渲染）。 */
function cueIndexByIdentity(cues: readonly Cue[], cue: Cue): number {
  // 优先用稳定 id（2026-12-08 起服务端总会回传）
  if (cue.id) {
    for (let i = 0; i < cues.length; i += 1) {
      if (cues[i]?.id === cue.id) return i;
    }
  }
  // 老响应没有 id：退回「起止 + 文本」严格相等（同区间多行时会取第一条，
  // 但那种表必然带 id，这条只是旧服务端兼容）。
  for (let i = 0; i < cues.length; i += 1) {
    const item = cues[i];
    if (item && item.start === cue.start && item.end === cue.end && item.text === cue.text) {
      return i;
    }
  }
  return -1;
}

/** 筛选条上的位置：「第 3 / 7 条」；当前行不在疑难句里时为 -1。 */
export function flagPosition(flaggedRowList: readonly number[], selected: number): number {
  return flaggedRowList.indexOf(selected);
}

export interface TableProjection extends RowProjection {
  /** 疑难句的行集合（表格页边画小旗用）。 */
  flagged: Set<number>;
  /**
   * 这一份投影**实际**是不是筛选结果。
   *
   * 不能拿 `flagFilter.only` 当判据：一条标记都没有时投影退回全量（`only &&
   * flagged.size > 0`），此时滚动仍按真实下标算。用错了会把列表滚到空处。
   */
  filtered: boolean;
}

/**
 * 核对表的一整份行投影：把「虚拟窗口 + 疑难筛选 + 页边记号」合成一次计算。
 *
 * 父组件只拿一个结果对象，不再自己拼三个 `$derived`（红线 11：ReviewView 只许
 * 变短）。筛选关闭时行为与改动前完全一致。
 */
export function tableProjection(
  cues: readonly Cue[],
  flags: readonly { id?: string }[] | null | undefined,
  only: boolean,
  rowStart: number,
  rowEnd: number,
  rowH: number,
): TableProjection {
  const flagged = new Set<number>();
  if (flags && flags.length) {
    const ids = new Set(flags.map((item) => String(item?.id || '')).filter(Boolean));
    if (ids.size) {
      for (let i = 0; i < cues.length; i += 1) {
        const id = String(cues[i]?.id || '');
        if (id && ids.has(id)) flagged.add(i);
      }
    }
  }
  const filtered = only && flagged.size > 0;
  const rows = filtered
    ? Array.from(flagged).sort((a, b) => a - b).map((i) => cues[i])
    : cues.slice(rowStart, rowEnd);
  const projection = projectRows(cues, rows, rowStart, rowH, filtered);
  return { ...projection, flagged, filtered };
}

/**
 * 「要滚到第 i 句」在**当前表格的滚动坐标**里是第几行（`-1` = 完全落不到表里）。
 *
 * 表头的疑难筛选是行号投影：筛选态下表格只渲染标记句，第 520 句可能正好是筛选结果
 * 里的第 3 行。调用方必须用这个行位置算滚动偏移，不能直接拿 `app.cues` 的真实下标当
 * 行号——真实下标会把列表滚到筛选结果的外面，表现就是「点波形跳转到某句，表格纹丝
 * 不动」，用户 2026-12-09 报的正是这个。
 *
 * 全量模式下投影就是整张表，真实下标 = 滚动行号（与改动前的口径完全一致）。
 *
 * 筛选态里目标句没被标记时（`indices` 里找不到），落到**行号最接近**的那条标记句：
 * 用户点的是波形上的某一处，列表至少应该跟到附近，而不是原地不动。
 */
export function scrollRowFor(projection: RowProjection, index: number, filtered: boolean): number {
  if (index < 0) return -1;
  if (!filtered) return index;
  const { indices } = projection;
  if (!indices.length) return -1;
  const at = indices.indexOf(index);
  if (at >= 0) return at;
  let best = 0;
  let bestDelta = Number.POSITIVE_INFINITY;
  for (let k = 0; k < indices.length; k += 1) {
    const delta = Math.abs(indices[k] - index);
    if (delta < bestDelta) {
      best = k;
      bestDelta = delta;
    }
  }
  return best;
}

