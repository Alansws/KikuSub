/**
 * 离屏波形 Worker 解析与安全回退：先构造 Worker 并挂好 onerror，再调用
 * `transferControlToOffscreen()`，避免 Worker 构造失败时永久剥离主线程 2D Context。
 */

export interface WorkerLike {
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  onerror: ((ev: any) => any) | null;
  postMessage(message: unknown, transfer?: Transferable[]): void;
}

export interface CanvasLike {
  transferControlToOffscreen?: () => OffscreenCanvas;
}

const canvasWorkers = new WeakMap<CanvasLike, WorkerLike | 'fallback'>();

export function resolveCanvasWorker<W extends WorkerLike>(
  canvas: CanvasLike,
  createWorker: () => W,
  hasWorkerSupport: boolean = typeof Worker !== 'undefined',
): W | null {
  const existing = canvasWorkers.get(canvas);
  if (existing === 'fallback') return null;
  if (existing) return existing as W;

  if (!hasWorkerSupport || typeof canvas.transferControlToOffscreen !== 'function') {
    canvasWorkers.set(canvas, 'fallback');
    return null;
  }

  let worker: W;
  try {
    worker = createWorker();
  } catch {
    canvasWorkers.set(canvas, 'fallback');
    return null;
  }

  worker.onerror = () => {
    canvasWorkers.set(canvas, 'fallback');
  };

  try {
    const offscreen = canvas.transferControlToOffscreen();
    worker.postMessage({ type: 'init', canvas: offscreen }, [offscreen]);
    canvasWorkers.set(canvas, worker);
    return worker;
  } catch {
    canvasWorkers.set(canvas, 'fallback');
    return null;
  }
}
