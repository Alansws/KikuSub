/**
 * 波形帧渲染核心（主线程降级与 OffscreenCanvas Web Worker 共用同一份实现）。
 *
 * 零 DOM / window 依赖：所有尺寸、dpr 与 CSS 色彩令牌均由主线程显式传入。
 */
import {
  drawSnapGuide,
  paintCueBlocks,
  paintCueWash,
  paintPeakBars,
  paintRuler,
  paintSeamHandle,
  paintSelectedCueWash,
  type Waveform2DContext,
} from './waveformDraw';

export interface WaveformColorsPayload {
  sep: string;
  sepStrong: string;
  waveColor: string;
  accentUi: string;
  wavePlayed: string;
  text3: string;
  cueLane: string;
  cueWash: string;
  cueBlock: string;
  cueBlockHover: string;
  cueBlockActive: string;
  cueEdge: string;
}

export interface WaveformCueSlice {
  start: number;
  end: number;
}

export interface WaveformFramePayload {
  width: number;
  height: number;
  dpr: number;
  peaks: number[];
  peaksFrom: number;
  peaksSpan: number;
  viewStart: number;
  viewSpan: number;
  cues: WaveformCueSlice[];
  selectedIndex: number;
  playTime: number;
  activeKey: string;
  hoverKey: string;
  dragKey: string;
  laneSelection: string[];
  snapGuide: number | null;
  seamTime: number | null;
  seamActive: boolean;
  rulerH: number;
  laneH: number;
  resizeH: number;
  colors: WaveformColorsPayload;
}

export function renderWaveformFrame(
  ctx: Waveform2DContext,
  canvas: { width: number; height: number },
  frame: WaveformFramePayload,
): void {
  const { width: w, height: h, dpr, viewStart, viewSpan, rulerH, laneH, resizeH, colors } = frame;
  if (!w || !h) return;

  const pw = Math.round(w * dpr);
  const ph = Math.round(h * dpr);
  if (canvas.width !== pw || canvas.height !== ph) {
    canvas.width = pw;
    canvas.height = ph;
  }
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);

  const xOf = (time: number) => ((time - viewStart) / (viewSpan || 1)) * w;
  const laneTop = h - resizeH - laneH;
  const mid = rulerH + (laneTop - rulerH) / 2;
  const ampH = Math.max(8, (laneTop - rulerH) * 0.94);

  paintCueWash(ctx, frame.cues, viewStart, viewSpan, w, rulerH, laneTop, colors.cueWash, xOf);

  paintRuler(ctx, {
    viewStart,
    viewSpan,
    width: w,
    rulerH,
    separator: colors.sep,
    separatorStrong: colors.sepStrong,
    text: colors.text3,
    xOf,
    avoid: (() => {
      const avoidHalf = frame.playTime >= 3600 ? 46 : 36;
      return [xOf(frame.playTime) - avoidHalf, xOf(frame.playTime) + avoidHalf];
    })(),
  });

  if (!frame.peaks.length) {
    ctx.fillStyle = colors.sepStrong;
    ctx.fillRect(0, Math.round(mid), w, 1);
  } else {
    const base = {
      peaks: frame.peaks,
      peaksFrom: frame.peaksFrom,
      peaksSpan: frame.peaksSpan,
      viewStart,
      viewSpan,
      width: w,
      mid,
      ampH,
    };
    paintPeakBars(ctx, { ...base, color: colors.waveColor, alpha: 0.9, right: w });
    const playedX = xOf(frame.playTime);
    if (playedX > 0.5) {
      paintPeakBars(ctx, { ...base, color: colors.wavePlayed, alpha: 0.92, right: playedX });
    }
  }

  const selected = frame.selectedIndex >= 0 ? frame.cues[frame.selectedIndex] : null;
  if (selected) {
    paintSelectedCueWash(ctx, selected, viewStart, w, rulerH, laneTop, colors.sepStrong, xOf);
  }

  ctx.fillStyle = colors.cueLane;
  ctx.fillRect(0, laneTop, w, laneH - 1);

  paintCueBlocks(ctx, {
    cues: frame.cues,
    viewStart,
    viewSpan,
    width: w,
    laneTop,
    laneHeight: laneH,
    selectedKey: selected ? `${selected.start}:${selected.end}` : '',
    activeKey: frame.activeKey,
    hoverKey: frame.hoverKey,
    dragKey: frame.dragKey,
    laneSelection: frame.laneSelection,
    cueBlock: colors.cueBlock,
    cueBlockHover: colors.cueBlockHover,
    cueBlockActive: colors.cueBlockActive,
    cueEdge: colors.cueEdge,
    accent: colors.accentUi,
    xOf,
  });
  if (frame.seamTime !== null) {
    const sx = xOf(frame.seamTime);
    if (sx >= -4 && sx <= w + 4) {
      paintSeamHandle(ctx, sx, laneTop, laneH, colors.accentUi, frame.seamActive);
    }
  }
  if (frame.snapGuide !== null) drawSnapGuide(ctx, xOf(frame.snapGuide), h, colors.accentUi);
}
