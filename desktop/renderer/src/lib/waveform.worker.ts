/// <reference lib="webworker" />
import { renderWaveformFrame, type WaveformFramePayload } from './waveformPaint';

type WorkerMessage =
  | { type: 'init'; canvas: OffscreenCanvas }
  | { type: 'paint'; frame: WaveformFramePayload };

let offscreen: OffscreenCanvas | null = null;
let ctx: OffscreenCanvasRenderingContext2D | null = null;

self.addEventListener('message', (event: MessageEvent<WorkerMessage>) => {
  const msg = event.data;
  if (!msg) return;
  if (msg.type === 'init') {
    offscreen = msg.canvas;
    ctx = offscreen.getContext('2d');
    return;
  }
  if (msg.type === 'paint' && offscreen && ctx) {
    renderWaveformFrame(ctx, offscreen, msg.frame);
  }
});
