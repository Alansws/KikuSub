/**
 * 核对台里「当前时间 → 哪条字幕 / 画面该显示哪几行」的纯计算。
 *
 * 从 `views/ReviewView.svelte` 抽出（红线 11：大文件只许变短）。这里不读
 * 组件状态、不碰 DOM，只接收 cues / 时间 / 轨道，返回下标与行数组，方便
 * `node --test` 直接加载，也让二分查找只有一份实现。
 */

import type { Cue, TrackMode } from './api';

/**
 * 时间落在哪条 cue 里；没有就 -1。
 *
 * **边界口径与核对台一致**：`time === cue.end` 不算命中（二分里走 `time >= end`
 * 右移）。这一点和 `selection.ts` 的 `cueIndexAtTime`（`<= end` 算命中）不同，
 * 两者分别服务「播放头逐帧判定」与「点在句尾也算这句」的场景，不能互换。
 */
export function cueIndexAtTimeExclusive(cues: readonly Cue[], time: number): number {
  let lo = 0;
  let hi = cues.length - 1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    const cue = cues[mid];
    if (time < cue.start) hi = mid - 1;
    else if (time >= cue.end) lo = mid + 1;
    else return mid;
  }
  return -1;
}

/** 一条 cue 里的硬换行拆成多行，空行丢掉。画面叠加层与表格共用。 */
export function captionTextLines(text: string): string[] {
  return String(text || '')
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean);
}

/**
 * 表格里一行只能放一行文字（虚拟列表固定行高），多行 cue 用「 / 」分隔显示，
 * 不再让 newline 被 nowrap 压成一个空格——两种语言粘在一起看起来像识别错误。
 * 完整原文仍在检查器文本框里按原样编辑。
 */
export function cueDisplayText(text: string): string {
  return captionTextLines(text).join(' / ');
}

export interface CaptionLineEntry {
  text: string;
  role: 'source' | 'target';
}

/**
 * 画面字幕：当前时间对应的一整块 cue（双语同区间算一块），按当前轨道拼行，
 * 并保留每行是 `source`（原文）还是 `target`（译文）的角色信息。
 *
 * - `source`：只显示原文；
 * - `target`：只显示译文，译文缺失时退回原文（role 标为 `source`），绝不在画面上留空行；
 * - `both`：原文在上、译文在下，译文缺失时只留原文。
 *
 * 只收 `text.trim()` 非空的源 cue：整块都是空文本时画面不显示任何行。
 */
export function captionEntriesAt(
  cues: readonly Cue[],
  time: number,
  track: TrackMode,
  translationAt: (index: number) => string,
): CaptionLineEntry[] {
  if (!cues.length) return [];
  const hit = cueIndexAtTimeExclusive(cues, time);
  if (hit < 0) return [];

  const key = `${cues[hit].start}:${cues[hit].end}`;
  let first = hit;
  while (first >= 0 && `${cues[first].start}:${cues[first].end}` === key) first -= 1;

  const indices: number[] = [];
  for (let k = first + 1; k < cues.length; k += 1) {
    if (`${cues[k].start}:${cues[k].end}` !== key) break;
    if (cues[k].text.trim()) indices.push(k);
  }

  const entries: CaptionLineEntry[] = [];
  for (const index of indices) {
    const sourceLines = captionTextLines(cues[index].text);
    const targetLines = captionTextLines(translationAt(index));
    if (track === 'target') {
      if (targetLines.length) {
        for (const text of targetLines) entries.push({ text, role: 'target' });
      } else {
        for (const text of sourceLines) entries.push({ text, role: 'source' });
      }
    } else if (track === 'both') {
      for (const text of sourceLines) entries.push({ text, role: 'source' });
      for (const text of targetLines) entries.push({ text, role: 'target' });
    } else {
      for (const text of sourceLines) entries.push({ text, role: 'source' });
    }
  }
  return entries;
}

/**
 * 画面字幕纯文本行数组（保持原有签名，内部复用 `captionEntriesAt`）。
 */
export function captionLinesAt(
  cues: readonly Cue[],
  time: number,
  track: TrackMode,
  translationAt: (index: number) => string,
): string[] {
  return captionEntriesAt(cues, time, track, translationAt).map((entry) => entry.text);
}

/**
 * 右键菜单的落点：贴着光标，但**不越出窗口**（2026-12-09 抽出来）。
 *
 * 波形区与字幕表各有一份右键入口，原来两条路径各自写了一遍
 * `Math.min(e.clientX, innerWidth - 236)` ——同一个 236/190 的魔数抄了两遍，
 * 加菜单项时很容易只改一处。尺寸是菜单的最坏情况（宽 248px + 内边距 / 高约 190px），
 * 现在收在这里，两边共用。
 */
export const CONTEXT_MENU_MAX = { width: 248, height: 300 } as const;

export function clampMenuPoint(
  clientX: number,
  clientY: number,
  viewport: { width: number; height: number },
  size: { width: number; height: number } = CONTEXT_MENU_MAX,
): { x: number; y: number } {
  const margin = 8;
  const width = size.width;
  const height = size.height;
  return {
    x: Math.max(margin, Math.min(clientX, viewport.width - width - margin)),
    y: Math.max(margin, Math.min(clientY, viewport.height - height - margin)),
  };
}

/** 与 `time.ts::tcShort` 同格式（本模块保持零运行时导入，`node --test` 可直接加载）。 */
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

/** 波形字幕色条悬停提示（Stage 5）：`#N 起 → 止 · 文本摘要`。 */
export function cueHoverTip(
  cues: readonly Cue[],
  block: { indices: number[]; start: number; end: number },
): string {
  const idx = block.indices[0] ?? -1;
  const raw = (idx >= 0 ? cues[idx]?.text ?? '' : '').replace(/\s+/g, ' ').trim();
  const text = raw.length > 16 ? `${raw.slice(0, 16)}…` : raw;
  return `#${idx + 1} ${shortTc(block.start)} → ${shortTc(block.end)}${text ? ` · ${text}` : ''}`;
}
