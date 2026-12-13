/**
 * 导出遥测的**文案**（纯函数，`node --test` 直接覆盖）。
 *
 * 为什么单独一层：任务条（64px 两行）、底栏胶囊、Dock 胶囊、悬停气泡四处都要
 * 「同一份读数、不同密度」。文案散在组件里必然漂移（「剩 8 分」和「0:08:12」
 * 同时出现），所以统一在这里产出，组件只负责摆位置。
 */

import type { ExportTelemetry } from './exportProgress.ts';
import type { ExportPipelineInfo } from './exportApi.ts';

/** `05:12` / `1:02:03`（超过 1 小时才带小时位）。 */
export function clockText(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds < 0) return '--:--';
  const total = Math.round(seconds);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  if (h > 0) return `${h}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
}

/** `412 MB` / `1.4 GB`（与 `exportDone` 的体积口径一致：1024 进制）。 */
export function bytesText(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '';
  const mb = bytes / 1024 ** 2;
  if (mb >= 1024) return `${(mb / 1024).toFixed(1)} GB`;
  if (mb >= 10) return `${Math.round(mb)} MB`;
  return `${mb.toFixed(1)} MB`;
}

/** `90.9%`（默认 1 位小数，与 Dock 胶囊一致）。 */
export function percentText(percent: number, digits = 1): string {
  const value = Number.isFinite(percent) ? Math.min(100, Math.max(0, percent)) : 0;
  return `${value.toFixed(digits)}%`;
}

/** `114.7 fps（均 130.7）`；没有帧率时返回空串。 */
export function fpsText(t: ExportTelemetry): string {
  if (!(t.fps > 0)) return '';
  if (!(t.avgFps > 0)) return `${t.fps.toFixed(1)} fps`;
  return `${t.fps.toFixed(1)} fps（均 ${t.avgFps.toFixed(1)}）`;
}

/** `4.8×`；未知返回空串。 */
export function speedText(t: ExportTelemetry): string {
  return t.speedX > 0 ? `${t.speedX.toFixed(1)}×` : '';
}

/** `05:12 / 12:26`；没有总时长时只给已编时长。 */
export function progressClockText(t: ExportTelemetry): string {
  if (!(t.outS > 0)) return '';
  if (!(t.totalS > 0)) return clockText(t.outS);
  return `${clockText(t.outS)} / ${clockText(t.totalS)}`;
}

/** `阶段 2/2 · 视频编码`；后端没给阶段时返回空串。 */
export function phaseText(t: ExportTelemetry): string {
  if (!(t.phaseIndex > 0) || !(t.phaseTotal > 0)) return '';
  const head = `阶段 ${t.phaseIndex}/${t.phaseTotal}`;
  return t.phaseLabel ? `${head} · ${t.phaseLabel}` : head;
}

/**
 * 任务条行 2 的遥测串：`114.7 fps（均 130.7）· 4.8× · 05:12 / 12:26 · 412 MB`。
 *
 * `level` 控制密度（窄窗时先丢体积，再丢已编时长）：
 * - `full`：全量；
 * - `compact`：丢掉体积；
 * - `minimal`：只留帧率 / 均帧 / 倍速。
 */
export function telemetryLine(t: ExportTelemetry, level: 'full' | 'compact' | 'minimal' = 'full'): string {
  const parts = [fpsText(t), speedText(t)];
  if (level === 'minimal') return parts.filter(Boolean).join(' · ');
  parts.push(progressClockText(t));
  if (level === 'full') parts.push(bytesText(t.writtenBytes));
  return parts.filter(Boolean).join(' · ');
}

/** 悬停气泡的全量明细（HandBrake 级）：逐行 `label: value`。 */
export function telemetryDetailRows(
  t: ExportTelemetry,
  extra: { stage?: string; target?: string; path?: string; pipeline?: string } = {},
): { label: string; value: string }[] {
  const rows: { label: string; value: string }[] = [];
  const target = extra.target || t.targetName;
  if (target) rows.push({ label: '目标文件', value: target });
  if (extra.path) rows.push({ label: '输出路径', value: extra.path });
  if (extra.stage) rows.push({ label: '当前阶段', value: extra.stage });
  const phase = phaseText(t);
  if (phase) rows.push({ label: '阶段', value: phase });
  rows.push({ label: '进度', value: percentText(t.percentFloat, 2) });
  if (t.fps > 0) rows.push({ label: '实时帧率', value: `${t.fps.toFixed(1)} fps` });
  if (t.avgFps > 0) rows.push({ label: '平均帧率', value: `${t.avgFps.toFixed(1)} fps` });
  if (t.speedX > 0) rows.push({ label: '倍速', value: `${t.speedX.toFixed(2)}×` });
  if (t.outS > 0) {
    rows.push({ label: '已编 / 总长', value: progressClockText(t) });
  }
  if (t.elapsedS > 0) rows.push({ label: '已耗时', value: clockText(t.elapsedS) });
  if (t.writtenBytes > 0) rows.push({ label: '已写入', value: bytesText(t.writtenBytes) });
  if (t.bitrateKbps > 0) rows.push({ label: '实时码率', value: `${Math.round(t.bitrateKbps)} kbps` });
  if (extra.pipeline) rows.push({ label: '编码管线', value: extra.pipeline });
  return rows;
}

/** 行 1 的剩余时间小胶囊：`剩 00:31`（未知返回空串）。 */
export function etaChipText(etaS: number | null): string {
  if (etaS === null || !Number.isFinite(etaS) || etaS <= 0) return '';
  return `剩 ${clockText(etaS)}`;
}

/** 悬停 `title` 用的多行明细（浏览器原生 tooltip 支持 `\n`）。 */
export function telemetryTooltip(
  t: ExportTelemetry,
  extra: { stage?: string; target?: string; path?: string; pipeline?: string } = {},
): string {
  return telemetryDetailRows(t, extra)
    .map((row) => `${row.label}：${row.value}`)
    .join('\n');
}

/** 真实管线的人话版：`hevc_videotoolbox · 零拷贝 · 音频直通`（E6）。 */
export function pipelineText(info: ExportPipelineInfo | null | undefined): string {
  if (!info) return '';
  const parts = [info.actual_encoder || '—'];
  if (info.zero_copy) parts.push('零拷贝');
  if (info.audio_copy) parts.push('音频直通');
  if (info.fallbacks > 0) parts.push(`回退 ${info.fallbacks} 次`);
  return parts.join(' · ');
}

/** 管线告警：回退过就是「为什么这次慢」，要能一眼看到（不是只写进日志）。 */
export function pipelineWarning(info: ExportPipelineInfo | null | undefined): string {
  if (!info || !(info.fallbacks > 0)) return '';
  return `硬编候选失败 ${info.fallbacks} 次，已回退到 ${info.actual_encoder || '软编'}`;
}
