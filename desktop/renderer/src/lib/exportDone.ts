/**
 * 导出完成态的三条读数（纯函数，供舞台任务条、清单弹层与单测共用）。
 *
 * 为什么要单独抽出来：完成卡原来把「几个文件 / 多大 / 多久 / 哪个路径」四件事
 * 混成一行字符串，按章拆分时还只显示第一个文件（`result.name` 是首段的名字）。
 * 现在一律从 `outputs` 归一成列表，再按列表算出标题与按钮文案 —— 三处读同一份
 * 数据，不会再各算一套。
 *
 * 零依赖（只 `import type`，编译后无 import），`node --test` 直接加载 `.ts`。
 */

import type { ExportResult } from './api';
import { formatBytes, formatDuration } from './time.ts';

export interface DoneRow {
  /** `MP4` / `MKV` = 成片；`SRT` = 随片字幕（单独计，不算进「N 个文件」）。 */
  kind: 'MP4' | 'MKV' | 'SRT';
  name: string;
  path: string;
  sizeText: string;
  durationText: string;
}

function containerKind(container: string | undefined): 'MP4' | 'MKV' {
  return (container || '').toLowerCase() === 'mkv' ? 'MKV' : 'MP4';
}

function baseName(p: string): string {
  const trimmed = (p || '').replace(/\/+$/, '');
  const cut = trimmed.lastIndexOf('/');
  return cut >= 0 ? trimmed.slice(cut + 1) : trimmed;
}

/**
 * 成片 + 随片字幕归一成列表。
 *
 * - `outputs` 为空（单文件 / 旧内核）时退回 `result` 本身，`size` / `duration`
 *   直接读 result；
 * - `outputs` 非空时逐项读自己的 `size` / `duration`（批量结果里 result 本身
 *   是首段，直接读会把总量算成「首段 × 1」）；
 * - 字幕排在成片之后，每个成片自己的 `srt_path` 各占一行（按章拆分时一章一份）。
 */
export function doneRows(result: ExportResult | null | undefined): DoneRow[] {
  if (!result) return [];
  const list = result.outputs?.length ? result.outputs : [result];
  const rows: DoneRow[] = [];
  for (const item of list) {
    const path = item.path || '';
    if (!path) continue;
    rows.push({
      kind: containerKind(item.container),
      name: item.name || baseName(path),
      path,
      sizeText: formatBytes(item.size),
      durationText: formatDuration(item.duration),
    });
  }
  for (const item of list) {
    const srt = item.srt_path;
    if (!srt) continue;
    rows.push({
      kind: 'SRT',
      name: baseName(srt),
      path: srt,
      sizeText: '',
      durationText: '',
    });
  }
  return rows;
}

/** 只数成片（字幕在副标题里单独说）。 */
export function doneVideoRows(result: ExportResult | null | undefined): DoneRow[] {
  return doneRows(result).filter((row) => row.kind !== 'SRT');
}

/**
 * `2 个文件 · 共 2.9 GB · 805.8s`
 *
 * 单文件时省掉「1 个文件」：`1.4 GB · 805.8s`。
 */
export function doneHeadline(result: ExportResult | null | undefined): string {
  const videos = doneVideoRows(result);
  if (!result || !videos.length) return '没有产物';
  const total = videos.reduce((sum, row, index) => {
    const source = result.outputs?.length ? result.outputs[index] : result;
    return sum + (source?.size ?? 0);
  }, 0);
  const elapsed = `${(result.elapsed ?? 0).toFixed(1)}s`;
  const size = formatBytes(total);
  return videos.length > 1
    ? `${videos.length} 个文件 · 共 ${size} · ${elapsed}`
    : `${size} · ${elapsed}`;
}

/**
 * 只留一个定位入口：单文件 =「在访达中显示」（`open -R` 选中文件）；
 * 多文件 =「打开输出文件夹」（`open` 目录）。
 */
export function donePrimaryLabel(result: ExportResult | null | undefined): string {
  return doneVideoRows(result).length > 1 ? '打开输出文件夹' : '在访达中显示';
}

/** 弹层副标题：`2 个成片 · 4 个文件`（字幕单独计，避免把 SRT 数成片子）。 */
export function doneSheetSubtitle(result: ExportResult | null | undefined): string {
  const rows = doneRows(result);
  const videos = rows.filter((row) => row.kind !== 'SRT').length;
  return `${videos} 个成片 · ${rows.length} 个文件`;
}
