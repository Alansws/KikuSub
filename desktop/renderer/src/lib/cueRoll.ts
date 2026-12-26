/**
 * 波形底部字幕轨道的卷动编辑（Roll Edit）与一键接缝对齐播放头（纯函数）。
 *
 * 严格保持零运行期相对导入（仅 `import type { Cue } from './api'`），
 * 使 `node --test` 可直接加载并通过 `layering.test.mjs` T1–T4。
 */

import type { Cue } from './api';

export const SEAM_GAP_EPS = 0.02;
export const SEAM_GRAB = 4;
export const SEAM_OUTER = 10;
export const MIN_ROLL_CUE_LEN = 0.05;
export const ROLL_DRAG_SLOP = 2;

export interface RollCueBlock {
  key: string;
  start: number;
  end: number;
  indices: number[];
}

export interface CueSeam {
  left: RollCueBlock;
  right: RollCueBlock;
  seamTime: number;
  seamX: number;
}

export interface CueRollDragState {
  left: RollCueBlock;
  right: RollCueBlock;
  initialSeam: number;
  anchorT: number;
  curTime: number | null;
  moved: boolean;
  snapTargets: number[];
  activeGuide: number | null;
}

export type WaveLaneHoverResult =
  | { kind: 'seam'; seam: CueSeam; cursor: 'col-resize'; hoverKey: string }
  | {
      kind: 'block';
      block: RollCueBlock;
      edge: 'start' | 'end' | 'move';
      cursor: 'ew-resize' | 'grab';
      hoverKey: string;
    }
  | { kind: 'empty'; cursor: 'crosshair'; hoverKey: '' };

export interface WaveHoverState {
  hoverKey: string;
  seamTime: number | null;
  cursor: string;
  cueTip: { x: number; label: string } | null;
}

export type RollToPlayheadPlan =
  | {
      ok: true;
      seam: CueSeam;
      time: number;
      changes: { index: number; start: number; end: number }[];
    }
  | { ok: false; reason: string };

const round3 = (value: number): number => Math.round(value * 1000) / 1000;

function shortTc(sec: number): string {
  const totalMs = Math.max(0, Math.round(sec * 1000));
  const pad = (n: number, w = 2) => String(n).padStart(w, '0');
  const h = Math.floor(totalMs / 3_600_000);
  const m = Math.floor((totalMs % 3_600_000) / 60_000);
  const s = Math.floor((totalMs % 60_000) / 1000);
  const ms = totalMs % 1000;
  return h > 0
    ? `${h}:${pad(m)}:${pad(s)}.${pad(ms, 3)}`
    : `${pad(m)}:${pad(s)}.${pad(ms, 3)}`;
}

function isConnectedGap(leftEnd: number, rightStart: number): boolean {
  const gap = rightStart - leftEnd;
  return gap >= -1e-6 && gap <= SEAM_GAP_EPS;
}

function computeSeamTime(leftEnd: number, rightStart: number): number {
  const gap = rightStart - leftEnd;
  return gap <= 1e-6 ? leftEnd : round3((leftEnd + rightStart) / 2);
}

/**
 * 按 `${start}:${end}` 聚合同区间多行（双语/三语 SRT），按 `start` 升序、`end` 升序返回。
 */
export function buildCueBlocks(cues: readonly Cue[]): RollCueBlock[] {
  const map = new Map<string, RollCueBlock>();
  cues.forEach((cue, index) => {
    const key = `${cue.start}:${cue.end}`;
    const existing = map.get(key);
    if (existing) {
      existing.indices.push(index);
    } else {
      map.set(key, { key, start: cue.start, end: cue.end, indices: [index] });
    }
  });
  return [...map.values()].sort((a, b) => a.start - b.start || a.end - b.end);
}

/**
 * 在底部轨道 `x` 处查找已首尾相连（间隙 `0..20ms`）的接缝。
 * 任一侧宽度 `< edgePx * 3` 时不抢接缝，保留极窄块整体拖动。
 */
export function findSeamAtX(
  cues: readonly Cue[],
  x: number,
  xOf: (time: number) => number,
  edgePx = 6,
): CueSeam | null {
  const blocks = buildCueBlocks(cues);
  let best: CueSeam | null = null;
  let bestDist = Number.POSITIVE_INFINITY;
  for (let i = 0; i < blocks.length - 1; i += 1) {
    const left = blocks[i];
    const right = blocks[i + 1];
    if (!isConnectedGap(left.end, right.start)) continue;
    const leftPx = xOf(left.end) - xOf(left.start);
    const rightPx = xOf(right.end) - xOf(right.start);
    if (leftPx < edgePx * 3 || rightPx < edgePx * 3) continue;
    const seamTime = computeSeamTime(left.end, right.start);
    const seamX = xOf(seamTime);
    const dist = Math.abs(x - seamX);
    if (dist <= SEAM_GRAB && dist < bestDist) {
      bestDist = dist;
      best = { left, right, seamTime, seamX };
    }
  }
  return best;
}

/**
 * 统一底部字幕轨的悬停与按下命中判定（三分区：接缝中心 ±4px / 外侧单边 / 块体移动 / 空白）。
 */
export function resolveWaveLaneHover(
  cues: readonly Cue[],
  x: number,
  xOf: (time: number) => number,
  edgePx = 6,
): WaveLaneHoverResult {
  const seam = findSeamAtX(cues, x, xOf, edgePx);
  if (seam) {
    return { kind: 'seam', seam, cursor: 'col-resize', hoverKey: seam.left.key };
  }

  const blocks = buildCueBlocks(cues);
  let bestIdx = -1;
  let bestSpan = Number.POSITIVE_INFINITY;
  for (let i = 0; i < blocks.length; i += 1) {
    const block = blocks[i];
    const x0 = xOf(block.start);
    const x1 = xOf(block.end);
    if (x < x0 - 1 || x > x1 + 1) continue;
    const span = x1 - x0;
    if (span < bestSpan) {
      bestSpan = span;
      bestIdx = i;
    }
  }

  if (bestIdx < 0) {
    return { kind: 'empty', cursor: 'crosshair', hoverKey: '' };
  }

  const block = blocks[bestIdx];
  const x0 = xOf(block.start);
  const x1 = xOf(block.end);
  const span = x1 - x0;

  let edge: 'start' | 'end' | 'move' = 'move';
  if (span >= edgePx * 3) {
    const hasLeftSeam = bestIdx > 0 && isConnectedGap(blocks[bestIdx - 1].end, block.start);
    const hasRightSeam =
      bestIdx < blocks.length - 1 && isConnectedGap(block.end, blocks[bestIdx + 1].start);
    const leftRadius = span >= edgePx * 4 && hasLeftSeam ? SEAM_OUTER : edgePx;
    const rightRadius = span >= edgePx * 4 && hasRightSeam ? SEAM_OUTER : edgePx;
    const dStart = Math.abs(x - x0);
    const dEnd = Math.abs(x - x1);
    const hitStart = dStart <= leftRadius;
    const hitEnd = dEnd <= rightRadius;
    if (hitStart && hitEnd) {
      edge = dStart <= dEnd ? 'start' : 'end';
    } else if (hitStart) {
      edge = 'start';
    } else if (hitEnd) {
      edge = 'end';
    }
  }

  return {
    kind: 'block',
    block,
    edge,
    cursor: edge === 'move' ? 'grab' : 'ew-resize',
    hoverKey: block.key,
  };
}

function blockHoverTip(cues: readonly Cue[], block: RollCueBlock): string {
  const idx = block.indices[0] ?? -1;
  const raw = (idx >= 0 ? cues[idx]?.text ?? '' : '').replace(/\s+/g, ' ').trim();
  const text = raw.length > 16 ? `${raw.slice(0, 16)}…` : raw;
  return `#${idx + 1} ${shortTc(block.start)} → ${shortTc(block.end)}${text ? ` · ${text}` : ''}`;
}

/**
 * 收口波形区全部分区（ruler / playhead / wave / lane）的悬停态，确保移出字幕轨时清掉 `cueTip`。
 */
export function resolveWaveHover(
  zone: string,
  cues: readonly Cue[],
  x: number,
  xOf: (time: number) => number,
  waveW: number,
  edgePx = 6,
): WaveHoverState {
  if (zone === 'ruler' || zone === 'playhead') {
    return { hoverKey: '', seamTime: null, cursor: 'ew-resize', cueTip: null };
  }
  if (zone === 'wave') {
    return { hoverKey: '', seamTime: null, cursor: 'crosshair', cueTip: null };
  }
  if (zone !== 'lane') {
    return { hoverKey: '', seamTime: null, cursor: 'crosshair', cueTip: null };
  }

  const hit = resolveWaveLaneHover(cues, x, xOf, edgePx);
  const maxTipX = Math.max(72, waveW - 72);
  if (hit.kind === 'seam') {
    const lIdx = (hit.seam.left.indices[0] ?? 0) + 1;
    const rIdx = (hit.seam.right.indices[0] ?? 0) + 1;
    return {
      hoverKey: hit.hoverKey,
      seamTime: hit.seam.seamTime,
      cursor: hit.cursor,
      cueTip: {
        x: Math.max(72, Math.min(maxTipX, hit.seam.seamX)),
        label: `#${lIdx}↔#${rIdx} · ${shortTc(hit.seam.seamTime)} · 联动接缝`,
      },
    };
  }
  if (hit.kind === 'block') {
    const center = (xOf(hit.block.start) + xOf(hit.block.end)) / 2;
    return {
      hoverKey: hit.hoverKey,
      seamTime: null,
      cursor: hit.cursor,
      cueTip: {
        x: Math.max(72, Math.min(maxTipX, center)),
        label: blockHoverTip(cues, hit.block),
      },
    };
  }
  return { hoverKey: '', seamTime: null, cursor: 'crosshair', cueTip: null };
}

export function planRollDrag(
  seam: CueSeam,
  anchorT: number,
  snapTargets: number[],
): CueRollDragState {
  return {
    left: seam.left,
    right: seam.right,
    initialSeam: seam.seamTime,
    anchorT,
    curTime: null,
    moved: false,
    snapTargets,
    activeGuide: null,
  };
}

export function stepRollDrag(
  drag: CueRollDragState,
  pointerT: number,
  threshold: number,
  duration: number,
  snapEnabled: boolean,
): { time: number; guide: number | null } {
  const raw = drag.initialSeam + (pointerT - drag.anchorT);
  const lo = drag.left.start + MIN_ROLL_CUE_LEN;
  const hi = Math.min(
    duration > 0 ? duration : Number.POSITIVE_INFINITY,
    drag.right.end - MIN_ROLL_CUE_LEN,
  );
  if (hi < lo) {
    return { time: drag.initialSeam, guide: null };
  }

  let snappedTarget: number | null = null;
  if (snapEnabled && drag.snapTargets.length && threshold > 0) {
    if (drag.activeGuide !== null && Math.abs(raw - drag.activeGuide) <= threshold * 1.4) {
      snappedTarget = drag.activeGuide;
    } else {
      let best: number | null = null;
      let bestDelta = Number.POSITIVE_INFINITY;
      for (const target of drag.snapTargets) {
        const delta = Math.abs(raw - target);
        if (delta <= threshold && delta < bestDelta) {
          bestDelta = delta;
          best = target;
        }
      }
      snappedTarget = best;
    }
  }

  const candidate = snappedTarget !== null ? snappedTarget : raw;
  const clamped = round3(Math.max(lo, Math.min(hi, candidate)));
  const guide =
    snappedTarget !== null && Math.abs(clamped - round3(snappedTarget)) < 1e-6
      ? round3(snappedTarget)
      : null;
  return { time: clamped, guide };
}

export function rollDragMoved(drag: CueRollDragState): boolean {
  return (
    drag.moved &&
    drag.curTime !== null &&
    (Math.abs(drag.curTime - drag.left.end) > 1e-6 ||
      Math.abs(drag.curTime - drag.right.start) > 1e-6)
  );
}

export function rollDragChanges(
  drag: CueRollDragState,
): { index: number; start: number; end: number }[] {
  if (drag.curTime === null) return [];
  const t = drag.curTime;
  return [
    ...drag.left.indices.map((index) => ({ index, start: drag.left.start, end: t })),
    ...drag.right.indices.map((index) => ({ index, start: t, end: drag.right.end })),
  ];
}

export function applyCueDragLive(
  cues: Cue[],
  indices: readonly number[],
  start: number,
  end: number,
): void {
  for (const idx of indices) {
    const cue = cues[idx];
    if (!cue) continue;
    cue.start = start;
    cue.end = end;
  }
}

export function applyRollDragLive(cues: Cue[], drag: CueRollDragState, time: number): void {
  for (const idx of drag.left.indices) {
    const cue = cues[idx];
    if (cue) cue.end = time;
  }
  for (const idx of drag.right.indices) {
    const cue = cues[idx];
    if (cue) cue.start = time;
  }
}

export function rollbackCueDrag(
  cues: Cue[],
  drag: { indices: readonly number[]; start: number; end: number },
): void {
  applyCueDragLive(cues, drag.indices, drag.start, drag.end);
}

export function rollbackRollDrag(cues: Cue[], drag: CueRollDragState): void {
  for (const idx of drag.left.indices) {
    const cue = cues[idx];
    if (cue) cue.end = drag.left.end;
  }
  for (const idx of drag.right.indices) {
    const cue = cues[idx];
    if (cue) cue.start = drag.right.start;
  }
}

export function seamDragTip(
  time: number,
  xOf: (time: number) => number,
  waveW: number,
): { x: number; label: string } {
  return {
    x: Math.max(48, Math.min(Math.max(48, waveW - 48), xOf(time))),
    label: `接缝 ${shortTc(time)}`,
  };
}

/**
 * 快捷键 `R`：把当前选中字幕最近的有效相连接缝滚动对齐到播放头。
 */
export function planRollSeamToPlayhead(
  cues: readonly Cue[],
  selectedIndex: number,
  playTime: number,
  duration: number,
): RollToPlayheadPlan {
  if (!cues.length) {
    return { ok: false, reason: '先选中一条字幕' };
  }
  const blocks = buildCueBlocks(cues);
  let blockIdx = blocks.findIndex((b) => b.indices.includes(selectedIndex));
  if (blockIdx < 0) {
    blockIdx = blocks.findIndex((b) => b.start <= playTime && playTime <= b.end);
  }
  if (blockIdx < 0) {
    return { ok: false, reason: '先选中一条字幕' };
  }

  const cur = blocks[blockIdx];
  const candidates: CueSeam[] = [];
  if (blockIdx > 0) {
    const prev = blocks[blockIdx - 1];
    if (isConnectedGap(prev.end, cur.start)) {
      candidates.push({
        left: prev,
        right: cur,
        seamTime: computeSeamTime(prev.end, cur.start),
        seamX: 0,
      });
    }
  }
  if (blockIdx < blocks.length - 1) {
    const next = blocks[blockIdx + 1];
    if (isConnectedGap(cur.end, next.start)) {
      candidates.push({
        left: cur,
        right: next,
        seamTime: computeSeamTime(cur.end, next.start),
        seamX: 0,
      });
    }
  }

  if (!candidates.length) {
    return { ok: false, reason: '当前字幕两侧没有相连的接缝' };
  }

  const lower = Math.max(0, playTime);
  const target = round3(duration > 0 ? Math.min(lower, duration) : lower);

  const valid = candidates.filter(
    (s) => s.left.start + MIN_ROLL_CUE_LEN <= target && target <= s.right.end - MIN_ROLL_CUE_LEN,
  );
  if (!valid.length) {
    return { ok: false, reason: '播放头超出相邻两句的可调整范围' };
  }

  let chosen = valid[0];
  if (valid.length === 2) {
    const d0 = Math.abs(valid[0].seamTime - target);
    const d1 = Math.abs(valid[1].seamTime - target);
    if (d1 < d0) chosen = valid[1];
  }

  const changes = [
    ...chosen.left.indices.map((index) => ({
      index,
      start: chosen.left.start,
      end: target,
    })),
    ...chosen.right.indices.map((index) => ({
      index,
      start: target,
      end: chosen.right.end,
    })),
  ];

  return { ok: true, seam: chosen, time: target, changes };
}
