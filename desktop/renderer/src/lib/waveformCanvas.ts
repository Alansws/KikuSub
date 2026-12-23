/**
 * 核对台波形画布调度器：优先使用 `OffscreenCanvas` + 内联 Web Worker 离屏绘制，
 * 不支持时自动回退到主线程 2D Context（共用 `waveformPaint.ts`）。
 *
 * 为什么用 `?worker&inline`：打包后的 `.app` 以 `file://` 加载资源且开启了
 * `sandbox: true`，内联 Blob URL Worker 可避免跨文件加载限制。
 */

import type { Cue } from './api';
import { renderWaveformFrame, type WaveformFramePayload } from './waveformPaint';
import { createFrameScheduler, getWaveformColors } from './waveformTheme';
import { resolveCanvasWorker } from './waveformWorkerResolve';
import WaveformWorker from './waveform.worker?worker&inline';

export { createFrameScheduler };

export interface WaveformPaintInput {
  canvas: HTMLCanvasElement;
  waveWrap: HTMLDivElement;
  peaks: number[];
  peaksFrom: number;
  peaksSpan: number;
  viewStart: number;
  viewSpan: number;
  cues: Cue[];
  /** 当前选中行；-1 表示没有。 */
  selectedIndex: number;
  playTime: number;
  /** 底部字幕轨道三态高亮（块 key，双语同区间共用一个）。 */
  activeKey: string;
  hoverKey: string;
  dragKey: string;
  laneSelection: string[];
  snapGuide: number | null;
  seamTime?: number | null;
  seamActive?: boolean;
  /** 顶部刻度条高度；底部轨道高度。由组件持有（命中判定共用同一组常量）。 */
  rulerH: number;
  laneH: number;
  /** 最底部波形高度把手高度：轨道上沿 = h - resizeH - laneH。 */
  resizeH: number;
}

function resolveWorker(canvas: HTMLCanvasElement): Worker | null {
  return resolveCanvasWorker(canvas, () => new WaveformWorker());
}

/**
 * 波形包络的采样点数：按像素的 3 倍取，放大到 1 秒视窗时仍有足够包络，
 * 不会退化成一排可数的柱子。服务端只读这一小段样本，成本可忽略。
 */
export function binsForWidth(width: number): number {
  return Math.max(512, Math.min(12000, Math.round(width * 3)));
}

let pendingFullscreenPaint: WaveformPaintInput | null = null;

export function paintReviewCanvas(input: WaveformPaintInput): void {
  if (typeof document !== 'undefined' && document.documentElement.dataset.stageFullscreen === '1') {
    pendingFullscreenPaint = input;
    return;
  }
  pendingFullscreenPaint = null;

  const { canvas, waveWrap } = input;
  const w = waveWrap.clientWidth;
  const h = waveWrap.clientHeight;
  if (!w || !h) return;
  const dpr = window.devicePixelRatio || 1;
  const colors = getWaveformColors();

  // 剥离 Svelte 5 `$state` Proxy，确保 `postMessage` 结构化克隆安全。
  const frame: WaveformFramePayload = {
    width: w,
    height: h,
    dpr,
    peaks: Array.from(input.peaks),
    peaksFrom: input.peaksFrom,
    peaksSpan: input.peaksSpan,
    viewStart: input.viewStart,
    viewSpan: input.viewSpan,
    cues: input.cues.map((c) => ({ start: c.start, end: c.end })),
    selectedIndex: input.selectedIndex,
    playTime: input.playTime,
    activeKey: input.activeKey,
    hoverKey: input.hoverKey,
    dragKey: input.dragKey,
    laneSelection: Array.from(input.laneSelection),
    snapGuide: input.snapGuide,
    seamTime: input.seamTime ?? null,
    seamActive: Boolean(input.seamActive),
    rulerH: input.rulerH,
    laneH: input.laneH,
    resizeH: input.resizeH,
    colors: { ...colors },
  };

  const worker = resolveWorker(canvas);
  if (worker) {
    worker.postMessage({ type: 'paint', frame });
    return;
  }

  const ctx = canvas.getContext('2d');
  if (!ctx) return;
  renderWaveformFrame(ctx, canvas, frame);
}

/**
 * 退出全屏后立刻补绘被短路缓存的最新一帧波形，保证暂停态退出时播放头与画面同步。
 */
export function flushDeferredWaveformPaint(): void {
  if (!pendingFullscreenPaint) return;
  if (typeof document !== 'undefined' && document.documentElement.dataset.stageFullscreen === '1') return;
  const next = pendingFullscreenPaint;
  pendingFullscreenPaint = null;
  paintReviewCanvas(next);
}
