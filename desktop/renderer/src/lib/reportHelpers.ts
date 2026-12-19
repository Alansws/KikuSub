export type ReadinessStatus = 'empty' | 'ready' | 'ready_with_notes' | 'needs_fix';

export interface ReadinessTone {
  tone: 'ok' | 'warn' | 'danger' | 'muted';
  icon: string;
  label: string;
}

export function readinessTone(status: string | null | undefined): ReadinessTone {
  switch (status) {
    case 'ready':
      return { tone: 'ok', icon: 'check', label: '可放心导出' };
    case 'ready_with_notes':
      return { tone: 'warn', icon: 'info', label: '可导出（建议复核）' };
    case 'needs_fix':
      return { tone: 'danger', icon: 'warn', label: '建议先修阻断项' };
    case 'empty':
    default:
      return { tone: 'muted', icon: 'report', label: '暂无字幕' };
  }
}

export function formatElapsedSeconds(elapsedS: number | null | undefined): string {
  if (elapsedS == null || !Number.isFinite(elapsedS) || elapsedS <= 0) return '—';
  const total = Math.round(elapsedS);
  const mins = Math.floor(total / 60);
  const secs = total % 60;
  if (mins >= 60) {
    const hrs = Math.floor(mins / 60);
    const remM = mins % 60;
    return `${hrs}小时${remM}分${secs}秒`;
  }
  if (mins > 0) return `${mins}分${secs}秒`;
  return `${secs}秒`;
}

export function formatRtfSpeed(
  speedX: number | null | undefined,
  elapsedS: number | null | undefined,
): string {
  const durText = formatElapsedSeconds(elapsedS);
  const hasSpeed = speedX != null && Number.isFinite(speedX) && speedX > 0;
  if (!hasSpeed) return durText;
  const spdText = `${Number(speedX).toFixed(1)}× 实时`;
  return durText === '—' ? spdText : `${durText} · ${spdText}`;
}

export function cpsHealthLabel(avgCps: number | null | undefined): string {
  if (avgCps == null || !Number.isFinite(avgCps) || avgCps <= 0) return '—';
  if (avgCps < 4.5) return '偏慢';
  if (avgCps <= 8.5) return '舒适';
  return '偏快';
}

export function formatPercent(ratio: number | null | undefined): string {
  if (ratio == null || !Number.isFinite(ratio)) return '—';
  const pct = Math.max(0, Math.min(100, ratio * 100));
  return `${pct.toFixed(1)}%`;
}
