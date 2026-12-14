/**
 * Dock 双胶囊进度图的**离屏绘制**（1:1 对标 HandBrake）。
 *
 * 为什么在渲染进程画：主进程要拿到的是 `nativeImage`，而 Electron 45 的
 * `app.dock.setIcon` 接受 `createFromDataURL`。用 Canvas 画一张 256×256 PNG
 * （约 15–25KB）走一次 IPC，比引入任何原生模块都便宜，且零新依赖。
 *
 * 三条硬约束：
 *
 * 1. **绝不用 `requestAnimationFrame`**：导出时窗口常在后台 / 最小化，Chromium 会把
 *    rAF 挂起，Dock 就永远停在第一帧。驱动源只能是 SSE 进度事件 + 1s 节流。
 * 2. **无窗口模式不下发**：主进程 `dockProgress.cjs` 自己会 no-op，这里再省一次绘制。
 * 3. **文本变化才重绘**：签名相同直接复用上一张 dataURL（导出 1 小时也只画几百次）。
 */

import type { ExportTelemetry } from './exportProgress.ts';

export type DockBadgeState = 'running' | 'paused';

/** Dock 画布边长（256 = 128pt@2x，Retina 清晰、单帧 PNG 仍很小）。 */
export const DOCK_CANVAS_SIZE = 256;

/** 百分比文案：1 位小数（与 HandBrake Dock 截图一致）。 */
export function dockPercentText(percent: number): string {
  const value = Number.isFinite(percent) ? Math.min(100, Math.max(0, percent)) : 0;
  return `${value.toFixed(1)}%`;
}

/**
 * 剩余时间文案：`< 1 小时` 用 `M:SS`，`≥ 1 小时` 用 `H:MM`。
 * Dock 缩到 48px 时秒数已经看不清，多一位只会把字号挤小。
 */
export function dockEtaText(etaS: number | null): string {
  if (etaS === null || etaS === undefined || !Number.isFinite(etaS) || etaS < 0) return '--:--';
  const total = Math.round(etaS);
  if (total >= 3600) {
    return `${Math.floor(total / 3600)}:${String(Math.floor((total % 3600) / 60)).padStart(2, '0')}`;
  }
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, '0')}`;
}

/** 双胶囊文案 + 状态：`{ percentText, etaText, state }`。 */
export function dockBadgePayload(
  t: ExportTelemetry,
  etaS: number | null,
  paused = false,
): { percentText: string; etaText: string; state: DockBadgeState } {
  return {
    percentText: paused ? '已暂停' : dockPercentText(t.percentFloat),
    etaText: paused ? '' : dockEtaText(etaS),
    state: paused ? 'paused' : 'running',
  };
}

/** 文本签名：只有它变了才值得重绘 + 发 IPC。 */
export function dockBadgeSignature(payload: {
  percentText: string;
  etaText: string;
  state: string;
}): string {
  return `${payload.percentText}|${payload.etaText}|${payload.state}`;
}

interface CapsuleSpec {
  text: string;
  top: number;
  height: number;
  fill: [string, string];
  stroke: string;
}

/** 视觉规范（与 `docs/contracts/export-and-prompt.md` §3.8.2 的 Dock 段一致）。 */
export function capsuleSpecs(
  payload: { percentText: string; etaText: string; state: DockBadgeState },
  size = DOCK_CANVAS_SIZE,
): CapsuleSpec[] {
  const paused = payload.state === 'paused';
  const specs: CapsuleSpec[] = [
    {
      text: payload.percentText,
      top: Math.round(size * 0.43),
      height: Math.round(size * 0.25),
      fill: paused
        ? ['rgba(196, 132, 24, 0.92)', 'rgba(168, 108, 16, 0.94)']
        : ['rgba(46, 134, 68, 0.90)', 'rgba(34, 108, 54, 0.92)'],
      stroke: 'rgba(255, 255, 255, 0.22)',
    },
  ];
  if (payload.etaText) {
    specs.push({
      text: payload.etaText,
      top: Math.round(size * 0.71),
      height: Math.round(size * 0.25),
      fill: ['rgba(128, 68, 72, 0.90)', 'rgba(102, 50, 54, 0.92)'],
      stroke: 'rgba(255, 255, 255, 0.22)',
    });
  }
  return specs;
}

/**
 * 字号自适应：量出来比可用内宽还宽就按比例收缩，绝不撞胶囊左右圆弧。
 *
 * 纯函数（不碰 ctx）：`node --test` 可以直接锁「100.0% / 已暂停」这类最长文案。
 */
export function fitFontSize(base: number, measured: number, maxWidth: number): number {
  if (!(base > 0) || !(measured > 0) || !(maxWidth > 0)) return Math.max(0, base);
  if (measured <= maxWidth) return base;
  return Math.max(8, Math.floor(base * (maxWidth / measured)));
}

type Ctx = CanvasRenderingContext2D;

function roundRect(ctx: Ctx, x: number, y: number, w: number, h: number, r: number): void {
  const radius = Math.min(r, h / 2, w / 2);
  ctx.beginPath();
  ctx.moveTo(x + radius, y);
  ctx.lineTo(x + w - radius, y);
  ctx.quadraticCurveTo(x + w, y, x + w, y + radius);
  ctx.lineTo(x + w, y + h - radius);
  ctx.quadraticCurveTo(x + w, y + h, x + w - radius, y + h);
  ctx.lineTo(x + radius, y + h);
  ctx.quadraticCurveTo(x, y + h, x, y + h - radius);
  ctx.lineTo(x, y + radius);
  ctx.quadraticCurveTo(x, y, x + radius, y);
  ctx.closePath();
}

/**
 * 把底图 + 双胶囊画进给定 2D 上下文（纯绘制，不碰 DOM 之外的东西，便于截图比对）。
 *
 * 胶囊贴图标下半部，上半部留给 KikuSub 图标主体，保留 Dock 里的辨识度。
 */
export function drawDockBadge(
  ctx: Ctx,
  base: CanvasImageSource | null,
  payload: { percentText: string; etaText: string; state: DockBadgeState },
  size = DOCK_CANVAS_SIZE,
): void {
  ctx.clearRect(0, 0, size, size);
  if (base) {
    ctx.drawImage(base, 0, 0, size, size);
  } else {
    ctx.fillStyle = '#1c1c1e';
    roundRect(ctx, 0, 0, size, size, size * 0.22);
    ctx.fill();
  }
  // 胶囊几乎铺满图标宽（略微跨出 squircle 边缘，与 HandBrake 比例一致）。
  const inset = Math.round(size * 0.025);
  const width = size - inset * 2;
  for (const spec of capsuleSpecs(payload, size)) {
    const gradient = ctx.createLinearGradient(0, spec.top, 0, spec.top + spec.height);
    gradient.addColorStop(0, spec.fill[0]);
    gradient.addColorStop(1, spec.fill[1]);
    ctx.save();
    ctx.shadowColor = 'rgba(0, 0, 0, 0.45)';
    ctx.shadowBlur = size * 0.02;
    ctx.shadowOffsetY = size * 0.006;
    ctx.fillStyle = gradient;
    roundRect(ctx, inset, spec.top, width, spec.height, spec.height / 2);
    ctx.fill();
    ctx.restore();
    ctx.strokeStyle = spec.stroke;
    ctx.lineWidth = Math.max(1, size * 0.006);
    roundRect(ctx, inset, spec.top, width, spec.height, spec.height / 2);
    ctx.stroke();

    // 字号按胶囊高度的 92% 起算（旧值 62% 让数字只占胶囊 44%，Dock 缩到 64px
    // 就看不清了）；量出来太宽再按比例收缩，保证不撞左右圆弧。
    const baseFontSize = Math.round(spec.height * 0.92);
    const fontStack = '-apple-system, "SF Pro Display", "Helvetica Neue", sans-serif';
    ctx.font = `800 ${baseFontSize}px ${fontStack}`;
    const measured = ctx.measureText(spec.text).width;
    const fontSize = fitFontSize(baseFontSize, measured, width - spec.height * 0.42);
    if (fontSize !== baseFontSize) ctx.font = `800 ${fontSize}px ${fontStack}`;

    // 光学垂直居中：纯数字用 `middle` 基线会偏下 ~4%，按墨迹上下沿算真实几何中心。
    const metrics = ctx.measureText(spec.text);
    const ascent = metrics.actualBoundingBoxAscent;
    const descent = metrics.actualBoundingBoxDescent;
    const hasInk = Number.isFinite(ascent) && Number.isFinite(descent) && ascent > 0;
    const centerY = spec.top + spec.height / 2;
    ctx.textAlign = 'center';
    ctx.textBaseline = hasInk ? 'alphabetic' : 'middle';
    const baselineY = hasInk ? centerY + (ascent - descent) / 2 : centerY + fontSize * 0.04;
    ctx.save();
    // 柔和投影（替代旧实现「复制一遍黑字往下挪」的生硬描影）。
    ctx.shadowColor = 'rgba(0, 0, 0, 0.50)';
    ctx.shadowBlur = size * 0.02;
    ctx.shadowOffsetY = size * 0.01;
    ctx.fillStyle = '#FFFFFF';
    ctx.fillText(spec.text, size / 2, baselineY);
    ctx.restore();
  }
}

/**
 * 画到离屏 canvas 并返回 PNG dataURL；没有 DOM（`node --test`）时返回 null。
 *
 * `cache` 由调用方持有（模块级 Map）：底图解码一次就够，导出 1 小时不该反复解码。
 */
export function composeDockBadge(
  base: CanvasImageSource | null,
  payload: { percentText: string; etaText: string; state: DockBadgeState },
  size = DOCK_CANVAS_SIZE,
): string | null {
  if (typeof document === 'undefined') return null;
  const canvas = document.createElement('canvas');
  canvas.width = size;
  canvas.height = size;
  const ctx = canvas.getContext('2d');
  if (!ctx) return null;
  drawDockBadge(ctx, base, payload, size);
  try {
    return canvas.toDataURL('image/png');
  } catch {
    return null;
  }
}
