/** 时间格式化与解析。时间码一律等宽 + tabular-nums，避免逐帧跳动。 */

const pad = (n: number, w = 2) => String(n).padStart(w, '0');

export function tc(sec: number, withMs = true): string {
  const totalMs = Math.max(0, Math.round(sec * 1000));
  const totalSec = withMs ? Math.floor(totalMs / 1000) : Math.floor(Math.max(0, sec));
  const h = Math.floor(totalSec / 3600);
  const m = Math.floor((totalSec % 3600) / 60);
  const s = totalSec % 60;
  const base = `${pad(h)}:${pad(m)}:${pad(s)}`;
  return withMs ? `${base}.${pad(totalMs % 1000, 3)}` : base;
}

/** 表格里的紧凑时间码：`<1h` 为 MM:SS.mmm，`>=1h` 为 H:MM:SS.mmm（先整体取整到毫秒防进位溢出） */
export function tcShort(sec: number): string {
  const totalMs = Math.max(0, Math.round(sec * 1000));
  const h = Math.floor(totalMs / 3_600_000);
  const m = Math.floor((totalMs % 3_600_000) / 60_000);
  const s = Math.floor((totalMs % 60_000) / 1000);
  const ms = totalMs % 1000;
  return h > 0
    ? `${h}:${pad(m)}:${pad(s)}.${pad(ms, 3)}`
    : `${pad(m)}:${pad(s)}.${pad(ms, 3)}`;
}

export function formatBytes(n: number): string {
  if (!n) return '—';
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  let v = n;
  let i = 0;
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024;
    i += 1;
  }
  return `${v < 10 && i > 0 ? v.toFixed(1) : Math.round(v)} ${units[i]}`;
}

export function formatDuration(sec: number): string {
  if (!sec || !Number.isFinite(sec) || sec <= 0) return '—';
  const total = Math.round(sec);
  if (total < 60) return `${total}s`;
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  return h > 0 ? `${h}:${pad(m)}:${pad(s)}` : `${m}:${pad(s)}`;
}

/**
 * 解析用户输入的时间：`01:23`、`1:23.5`、`83.5`、`00:01:23` 都接受。
 * 返回 null 表示「留空」——留空即不限制，不是错误。
 */
export function parseTimeInput(raw: string): number | null {
  const text = (raw || '').trim();
  if (!text) return null;
  const parts = text.split(':');
  if (parts.length > 3) return null;
  let sec = 0;
  for (const part of parts) {
    const v = Number(part.replace(',', '.'));
    if (!Number.isFinite(v) || v < 0) return null;
    sec = sec * 60 + v;
  }
  return Number.isFinite(sec) ? sec : null;
}
