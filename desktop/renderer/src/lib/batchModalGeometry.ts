export interface ModalRect {
  x: number;
  y: number;
  width: number;
  height: number;
}

export type ResizeEdge = 'e' | 's' | 'se';

export type BatchPresetKey = 'transcribe_only' | 'transcribe_polish' | 'full_bilingual';

export interface BatchPresetSpec {
  key: BatchPresetKey;
  label: string;
  shortLabel: string;
  steps: readonly ('transcribe' | 'polish' | 'translate' | 'export')[];
}

export const DEFAULT_MODAL_SIZE = { width: 860, height: 620 } as const;
export const MIN_MODAL_SIZE = { width: 640, height: 460 } as const;
export const VIEWPORT_MARGIN = 16;

export const BATCH_PRESETS: readonly BatchPresetSpec[] = [
  {
    key: 'transcribe_only',
    label: '仅转写（留待核对）',
    shortLabel: '仅转写',
    steps: ['transcribe'],
  },
  {
    key: 'transcribe_polish',
    label: '转写 + AI 润色',
    shortLabel: '转写 + 润色',
    steps: ['transcribe', 'polish'],
  },
  {
    key: 'full_bilingual',
    label: '全流程（转写 → 润色 → 翻译 → 双语导出）',
    shortLabel: '全流程双语',
    steps: ['transcribe', 'polish', 'translate', 'export'],
  },
] as const;

function safeViewport(vw: number, vh: number): { vw: number; vh: number } {
  return {
    vw: Number.isFinite(vw) && vw > 0 ? vw : 1280,
    vh: Number.isFinite(vh) && vh > 0 ? vh : 800,
  };
}

export function computeInitialRect(vw: number, vh: number): ModalRect {
  const vp = safeViewport(vw, vh);
  const maxW = Math.max(240, vp.vw - VIEWPORT_MARGIN * 2);
  const maxH = Math.max(240, vp.vh - VIEWPORT_MARGIN * 2);
  const minW = Math.min(MIN_MODAL_SIZE.width, maxW);
  const minH = Math.min(MIN_MODAL_SIZE.height, maxH);
  const width = Math.max(minW, Math.min(DEFAULT_MODAL_SIZE.width, maxW));
  const height = Math.max(minH, Math.min(DEFAULT_MODAL_SIZE.height, maxH));
  return {
    x: Math.round((vp.vw - width) / 2),
    y: Math.round((vp.vh - height) / 2),
    width: Math.round(width),
    height: Math.round(height),
  };
}

export function clampModalRect(rect: ModalRect, vw: number, vh: number): ModalRect {
  const vp = safeViewport(vw, vh);
  const maxW = Math.max(240, vp.vw - VIEWPORT_MARGIN * 2);
  const maxH = Math.max(240, vp.vh - VIEWPORT_MARGIN * 2);
  const minW = Math.min(MIN_MODAL_SIZE.width, maxW);
  const minH = Math.min(MIN_MODAL_SIZE.height, maxH);

  const width = Math.round(Math.max(minW, Math.min(rect.width, maxW)));
  const height = Math.round(Math.max(minH, Math.min(rect.height, maxH)));

  const maxX = Math.max(VIEWPORT_MARGIN, vp.vw - width - VIEWPORT_MARGIN);
  const maxY = Math.max(VIEWPORT_MARGIN, vp.vh - height - VIEWPORT_MARGIN);
  const x = Math.round(Math.max(VIEWPORT_MARGIN, Math.min(rect.x, maxX)));
  const y = Math.round(Math.max(VIEWPORT_MARGIN, Math.min(rect.y, maxY)));

  return { x, y, width, height };
}

export function resizeModalRect(
  startRect: ModalRect,
  dx: number,
  dy: number,
  edge: ResizeEdge,
  vw: number,
  vh: number,
): ModalRect {
  const vp = safeViewport(vw, vh);
  const maxAvailW = Math.max(240, vp.vw - startRect.x - VIEWPORT_MARGIN);
  const maxAvailH = Math.max(240, vp.vh - startRect.y - VIEWPORT_MARGIN);
  const minW = Math.min(MIN_MODAL_SIZE.width, maxAvailW);
  const minH = Math.min(MIN_MODAL_SIZE.height, maxAvailH);

  let width = startRect.width;
  let height = startRect.height;

  if (edge === 'e' || edge === 'se') {
    width = Math.max(minW, Math.min(startRect.width + dx, maxAvailW));
  }
  if (edge === 's' || edge === 'se') {
    height = Math.max(minH, Math.min(startRect.height + dy, maxAvailH));
  }

  return clampModalRect(
    {
      x: startRect.x,
      y: startRect.y,
      width: Math.round(width),
      height: Math.round(height),
    },
    vp.vw,
    vp.vh,
  );
}
