<script lang="ts">
  /**
   * 导出页波形入点 / 出点（In / Out）可视化裁切时间轴：
   * - 复用后端 `/api/media/{id}/peaks` 音频波形与 `waveformDraw.ts` 刻度绘制
   * - 直观显示选区高亮与选区外压暗，左右拖拽 IN / OUT 把手时实时驱动视频帧定位（scrub）
   * - 点击刻度/波形跳转播放头，滚轮（Ctrl/⌘ + 滚轮或缩放按钮）放大微调切口
   * - 顶部紧凑时间码支持精准手输，并双向同步到统一历史 `exporter.clip`
   */
  import { onDestroy } from 'svelte';
  import Icon from '../Icon.svelte';
  import { api, type ChapterMark, type Cue } from '../../lib/api';
  import {
    FULL_CLIP,
    MIN_CLIP_S,
    customScope,
    formatClock,
    isFullClip,
    normalizeClip,
    type ClipScope,
  } from '../../lib/clipRange';
  import { formatDuration, parseTimeInput, tcShort } from '../../lib/time';
  import { paintRuler } from '../../lib/waveformDraw';

  let {
    mediaId = '',
    duration = 0,
    cues = [],
    chapters = [],
    playTime = 0,
    clip = FULL_CLIP,
    disabled = false,
    onseek,
    onscrub,
    oncommitclip,
  }: {
    mediaId?: string;
    duration?: number;
    cues?: Cue[];
    chapters?: ChapterMark[];
    playTime?: number;
    clip?: ClipScope;
    disabled?: boolean;
    onseek?: (time: number) => void;
    onscrub?: (time: number) => void;
    oncommitclip?: (scope: ClipScope) => void;
  } = $props();

  const RULER_H = 18;
  const CUE_H = 10;

  let wrapEl = $state<HTMLDivElement | null>(null);
  let canvasEl = $state<HTMLCanvasElement | null>(null);
  let width = $state(0);
  let peaks = $state<number[]>([]);
  let loadingPeaks = $state(false);
  let peaksMediaId = '';

  // 视窗缩放与滚动
  let viewStart = $state(0);
  let viewSpan = $state(1);

  // 拖拽中的临时起止点（松手才写入统一历史，拖动过程只实时预览）
  let dragKind = $state<null | 'playhead' | 'in' | 'out'>(null);
  let draftIn = $state(0);
  let draftOut = $state(0);

  // 顶部手动输入框
  let inInput = $state('0:00');
  let outInput = $state('');
  let editingField = $state<null | 'in' | 'out'>(null);

  const scoped = $derived(!isFullClip(clip));
  const effIn = $derived(dragKind === 'in' || dragKind === 'out' ? draftIn : scoped ? clip.start : 0);
  const effOut = $derived(
    dragKind === 'in' || dragKind === 'out'
      ? draftOut
      : scoped
        ? clip.end
        : Math.max(0, duration),
  );
  const spanLen = $derived(Math.max(0, effOut - effIn));

  // 换片时重置视窗并拉取波形
  $effect(() => {
    const id = mediaId;
    const total = Math.max(0.01, duration || 0);
    if (!id) {
      peaks = [];
      peaksMediaId = '';
      viewStart = 0;
      viewSpan = 1;
      return;
    }
    if (id !== peaksMediaId) {
      peaksMediaId = id;
      viewStart = 0;
      viewSpan = total;
      void fetchPeaks(id);
    } else if (viewSpan <= 0 || viewSpan > total) {
      viewSpan = total;
      viewStart = 0;
    }
  });

  // 同步时间码输入框
  $effect(() => {
    if (editingField !== 'in') inInput = tcShort(effIn);
    if (editingField !== 'out') outInput = effOut > 0 ? tcShort(effOut) : '';
  });

  async function fetchPeaks(id: string) {
    loadingPeaks = true;
    try {
      const res = await api.peaks(id, { bins: 1800 });
      if (peaksMediaId === id) {
        peaks = res.peaks || [];
      }
    } catch {
      if (peaksMediaId === id) peaks = [];
    } finally {
      if (peaksMediaId === id) loadingPeaks = false;
    }
  }

  let ro: ResizeObserver | null = null;
  $effect(() => {
    ro?.disconnect();
    if (!wrapEl) return;
    width = wrapEl.clientWidth;
    ro = new ResizeObserver(() => {
      if (wrapEl) width = wrapEl.clientWidth;
    });
    ro.observe(wrapEl);
  });
  onDestroy(() => ro?.disconnect());

  function xOf(t: number): number {
    if (!(viewSpan > 0) || !(width > 0)) return 0;
    return ((t - viewStart) / viewSpan) * width;
  }

  function timeOf(clientX: number): number {
    if (!wrapEl || !(width > 0)) return 0;
    const rect = wrapEl.getBoundingClientRect();
    const ratio = Math.max(0, Math.min(1, (clientX - rect.left) / rect.width));
    return Math.max(0, Math.min(duration, viewStart + ratio * viewSpan));
  }

  function resolveToken(name: string, fallback: string): string {
    if (!wrapEl) return fallback;
    const raw = getComputedStyle(wrapEl).getPropertyValue(name).trim();
    if (!raw) return fallback;
    if (!/color-mix|var\(/i.test(raw)) return raw;
    const probe = document.createElement('span');
    probe.style.display = 'none';
    probe.style.color = raw;
    wrapEl.appendChild(probe);
    const computed = getComputedStyle(probe).color || fallback;
    probe.remove();
    return computed;
  }

  // 重绘画布（刻度 + 波形 + 字幕条 + 章节线）
  $effect(() => {
    const canvas = canvasEl;
    const w = width;
    const total = Math.max(0.01, duration);
    const vStart = viewStart;
    const vSpan = Math.max(0.2, viewSpan);
    const data = peaks;
    const cueList = cues;
    const markList = chapters;
    const phX = xOf(playTime);
    if (!canvas || w < 20) return;
    const h = canvas.clientHeight || 86;
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(h * dpr);
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);

    const sep = resolveToken('--line', 'rgba(128,128,128,0.22)');
    const sepStrong = resolveToken('--line-strong', 'rgba(128,128,128,0.45)');
    const ink3 = resolveToken('--ink-3', '#888');
    const waveCol = resolveToken('--wave-bar', 'rgba(100,150,240,0.55)');
    const cueCol = resolveToken('--accent-soft', 'rgba(59,130,246,0.24)');
    const accentCol = resolveToken('--accent', '#3b82f6');

    paintRuler(ctx, {
      viewStart: vStart,
      viewSpan: vSpan,
      width: w,
      rulerH: RULER_H,
      separator: sep,
      separatorStrong: sepStrong,
      text: ink3,
      xOf,
      avoid: [phX - 28, phX + 28],
    });

    // 波形柱
    const waveTop = RULER_H + 3;
    const waveBottom = h - CUE_H - 4;
    const waveH = Math.max(12, waveBottom - waveTop);
    const midY = waveTop + waveH / 2;
    if (data.length > 0) {
      ctx.fillStyle = waveCol;
      const barStep = 2;
      for (let px = 0; px < w; px += barStep) {
        const t0 = vStart + (px / w) * vSpan;
        const t1 = vStart + ((px + barStep) / w) * vSpan;
        const i0 = Math.max(0, Math.floor((t0 / total) * data.length));
        const i1 = Math.min(data.length - 1, Math.ceil((t1 / total) * data.length));
        let peak = 0;
        for (let i = i0; i <= i1; i++) {
          if (data[i] > peak) peak = data[i];
        }
        const barH = Math.max(1.5, peak * (waveH * 0.92));
        ctx.fillRect(px, midY - barH / 2, 1.5, barH);
      }
    } else {
      ctx.fillStyle = sep;
      ctx.fillRect(0, midY, w, 1);
    }

    // 底部字幕分布条
    const cueY = h - CUE_H - 1;
    ctx.fillStyle = cueCol;
    for (const c of cueList) {
      if (c.end < vStart || c.start > vStart + vSpan) continue;
      const x0 = Math.max(0, xOf(c.start));
      const x1 = Math.min(w, xOf(c.end));
      if (x1 - x0 < 0.8) continue;
      ctx.fillRect(x0, cueY, Math.max(1.5, x1 - x0), CUE_H - 2);
    }

    // 章节竖线
    ctx.fillStyle = accentCol;
    ctx.globalAlpha = 0.5;
    for (const m of markList) {
      if (m.start < vStart || m.start > vStart + vSpan) continue;
      const x = Math.round(xOf(m.start)) + 0.5;
      ctx.fillRect(x, RULER_H, 1, waveBottom - RULER_H);
    }
    ctx.globalAlpha = 1;
  });

  function beginDrag(kind: 'playhead' | 'in' | 'out', e: PointerEvent) {
    if (disabled && kind !== 'playhead') return;
    if (!(duration > 0)) return;
    e.preventDefault();
    e.stopPropagation();
    dragKind = kind;
    draftIn = scoped ? clip.start : 0;
    draftOut = scoped ? clip.end : duration;
    const target = e.currentTarget as HTMLElement;
    target.setPointerCapture(e.pointerId);

    const update = (ev: PointerEvent) => {
      const t = timeOf(ev.clientX);
      if (kind === 'playhead') {
        onscrub?.(t);
        onseek?.(t);
      } else if (kind === 'in') {
        draftIn = Math.max(0, Math.min(draftOut - MIN_CLIP_S, t));
        onscrub?.(draftIn);
      } else {
        draftOut = Math.min(duration, Math.max(draftIn + MIN_CLIP_S, t));
        onscrub?.(draftOut);
      }
    };

    if (kind === 'playhead') update(e);

    const finish = () => {
      target.removeEventListener('pointermove', update);
      target.removeEventListener('pointerup', finish);
      target.removeEventListener('pointercancel', finish);
      if (kind === 'in' || kind === 'out') {
        const isNearlyFull = draftIn <= 0.05 && draftOut >= duration - 0.05;
        const next = isNearlyFull
          ? FULL_CLIP
          : normalizeClip(customScope(draftIn, draftOut), duration);
        oncommitclip?.(next);
      }
      dragKind = null;
    };

    target.addEventListener('pointermove', update);
    target.addEventListener('pointerup', finish);
    target.addEventListener('pointercancel', finish);
  }

  function zoomBy(factor: number, anchorTime?: number) {
    if (!(duration > 0)) return;
    const anchor = anchorTime ?? playTime;
    const nextSpan = Math.max(Math.min(2, duration), Math.min(duration, viewSpan * factor));
    const ratio = viewSpan > 0 ? (anchor - viewStart) / viewSpan : 0.5;
    let nextStart = anchor - ratio * nextSpan;
    nextStart = Math.max(0, Math.min(duration - nextSpan, nextStart));
    viewSpan = nextSpan;
    viewStart = nextStart;
  }

  function onWheel(e: WheelEvent) {
    if (!(duration > 0)) return;
    if (e.ctrlKey || e.metaKey) {
      e.preventDefault();
      const anchor = timeOf(e.clientX);
      zoomBy(e.deltaY > 0 ? 1.25 : 0.8, anchor);
      return;
    }
    if (viewSpan < duration - 0.05) {
      const delta = Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY;
      if (Math.abs(delta) > 0) {
        e.preventDefault();
        const shift = (delta / Math.max(1, width)) * viewSpan * 0.7;
        viewStart = Math.max(0, Math.min(duration - viewSpan, viewStart + shift));
      }
    }
  }

  function commitManualTime(which: 'in' | 'out') {
    editingField = null;
    if (disabled || !(duration > 0)) return;
    const parsed = parseTimeInput(which === 'in' ? inInput : outInput);
    if (parsed === null) return;
    const start = which === 'in' ? parsed : effIn;
    const end = which === 'out' ? parsed : effOut || duration;
    if (end - start < MIN_CLIP_S) return;
    const isNearlyFull = start <= 0.05 && end >= duration - 0.05;
    oncommitclip?.(isNearlyFull ? FULL_CLIP : normalizeClip(customScope(start, end), duration));
    onseek?.(which === 'in' ? start : end);
  }

  const inX = $derived(xOf(effIn));
  const outX = $derived(xOf(effOut));
  const playX = $derived(xOf(playTime));
  const phShift = $derived(
    playX < 34 ? '0%' : playX > width - 34 ? '-100%' : '-50%',
  );
  const zoomRatio = $derived(duration > 0 ? Math.max(1, duration / Math.max(0.1, viewSpan)) : 1);
</script>

<div class="trim-panel" aria-label="波形入点与出点裁切时间轴">
  <div class="trim-head">
    <div class="io-inputs">
      <label class="io-field">
        <span class="tag in">IN</span>
        <input
          type="text"
          class="mono"
          bind:value={inInput}
          {disabled}
          onfocus={() => (editingField = 'in')}
          onblur={() => commitManualTime('in')}
          onkeydown={(e) => e.key === 'Enter' && commitManualTime('in')}
          title="入点时间（支持 mm:ss 或秒数，回车生效）"
          aria-label="导出入点时间"
        />
      </label>
      <span class="arrow">→</span>
      <label class="io-field">
        <span class="tag out">OUT</span>
        <input
          type="text"
          class="mono"
          bind:value={outInput}
          {disabled}
          onfocus={() => (editingField = 'out')}
          onblur={() => commitManualTime('out')}
          onkeydown={(e) => e.key === 'Enter' && commitManualTime('out')}
          title="出点时间（支持 mm:ss 或秒数，回车生效）"
          aria-label="导出出点时间"
        />
      </label>
      <span class="trim-len mono">
        {scoped ? `裁切 ${formatDuration(spanLen)}` : `全片 ${formatDuration(duration)}`}
      </span>
    </div>

    <div class="zoom-tools">
      <button
        type="button"
        class="z-btn"
        onclick={() => zoomBy(1.5)}
        disabled={zoomRatio <= 1.01}
        title="缩小波形"
        aria-label="缩小波形"
      >
        <Icon name="minus" size={11} />
      </button>
      <button
        type="button"
        class="z-btn text mono"
        onclick={() => {
          viewStart = 0;
          viewSpan = Math.max(0.1, duration);
        }}
        disabled={zoomRatio <= 1.01}
        title="适配全片"
      >
        {zoomRatio > 1.05 ? `${zoomRatio.toFixed(1)}×` : '全片'}
      </button>
      <button
        type="button"
        class="z-btn"
        onclick={() => zoomBy(0.65)}
        disabled={!(duration > 2)}
        title="放大波形（精细微调入/出点）"
        aria-label="放大波形"
      >
        <Icon name="plus" size={11} />
      </button>
    </div>
  </div>

  <div
    class="wave-track"
    bind:this={wrapEl}
    role="slider"
    tabindex="0"
    aria-label="拖动定位播放头或入/出点"
    aria-valuemin={0}
    aria-valuemax={Math.round(duration)}
    aria-valuenow={Math.round(playTime)}
    onpointerdown={(e) => beginDrag('playhead', e)}
    onwheel={onWheel}
  >
    <canvas bind:this={canvasEl}></canvas>

    <!-- 选区外半透明暗幕 -->
    {#if duration > 0 && inX > 0}
      <div class="shade left" style={`width:${Math.min(width, Math.max(0, inX))}px`}></div>
    {/if}
    {#if duration > 0 && outX < width}
      <div
        class="shade right"
        style={`left:${Math.max(0, Math.min(width, outX))}px;right:0`}
      ></div>
    {/if}

    <!-- 高亮选区框 + 可拖拽入/出点把手 -->
    {#if duration > 0 && outX > 0 && inX < width}
      <div
        class="trim-box"
        class:active={scoped || dragKind === 'in' || dragKind === 'out'}
        style={`left:${Math.max(0, inX)}px;width:${Math.max(2, Math.min(width, outX) - Math.max(0, inX))}px`}
      ></div>

      {#if inX >= -8 && inX <= width + 8}
        <button
          type="button"
          class="trim-handle in"
          class:dragging={dragKind === 'in'}
          style={`left:${inX}px`}
          onpointerdown={(e) => beginDrag('in', e)}
          {disabled}
          title={`拖动调整入点（${formatClock(effIn)}）`}
          aria-label="拖动入点把手"
        >
          <span></span>
        </button>
      {/if}

      {#if outX >= -8 && outX <= width + 8}
        <button
          type="button"
          class="trim-handle out"
          class:dragging={dragKind === 'out'}
          style={`left:${outX}px`}
          onpointerdown={(e) => beginDrag('out', e)}
          {disabled}
          title={`拖动调整出点（${formatClock(effOut)}）`}
          aria-label="拖动出点把手"
        >
          <span></span>
        </button>
      {/if}
    {/if}

    <!-- 播放头 -->
    {#if playX >= 0 && playX <= width}
      <div class="playhead" style={`left:${playX}px`}>
        <div class="ph-pill mono" style={`transform:translateX(${phShift})`}>{tcShort(playTime)}</div>
      </div>
    {/if}

    {#if loadingPeaks && !peaks.length}
      <div class="wave-hint">正在加载波形…</div>
    {/if}
  </div>
</div>

<style>
  .trim-panel {
    display: flex;
    flex-direction: column;
    gap: 6px;
    padding: var(--sp-2) 10px 10px;
    border-radius: var(--rad-card);
    background: var(--surface);
    box-shadow: var(--shadow-card);
    flex: 0 0 auto;
  }
  .trim-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
    flex-wrap: wrap;
  }
  .io-inputs {
    display: flex;
    align-items: center;
    gap: 6px;
    flex-wrap: wrap;
  }
  .io-field {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    background: var(--well);
    border: 1px solid var(--well-line);
    border-radius: var(--rad-control);
    padding: 0 6px 0 var(--sp-1);
    height: 24px;
  }
  .io-field .tag {
    font-family: var(--font-mono);
    font-size: 9.5px;
    font-weight: 700;
    padding: 1px var(--sp-1);
    border-radius: 3px;
    letter-spacing: 0.03em;
  }
  .io-field .tag.in {
    background: var(--accent-soft);
    color: var(--accent-text);
  }
  .io-field .tag.out {
    background: var(--warn-soft);
    color: var(--warn);
  }
  .io-field input {
    width: 66px;
    border: 0;
    background: transparent;
    color: var(--ink);
    font-size: 11.5px;
    outline: none;
    font-variant-numeric: tabular-nums;
  }
  .arrow {
    color: var(--ink-3);
    font-size: 11px;
  }
  .trim-len {
    font-size: 11.5px;
    color: var(--ink-2);
    font-variant-numeric: tabular-nums;
    margin-left: 2px;
  }

  .zoom-tools {
    display: inline-flex;
    align-items: center;
    gap: 3px;
  }
  .z-btn {
    appearance: none;
    height: 22px;
    min-width: 22px;
    padding: 0 5px;
    border: 1px solid var(--btn-line);
    border-radius: var(--rad-control);
    background: var(--raise);
    color: var(--ink-2);
    font: inherit;
    font-size: 11px;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    cursor: default;
  }
  .z-btn:hover:not(:disabled) {
    color: var(--ink);
    border-color: var(--btn-line-hover);
  }
  .z-btn:disabled {
    opacity: 0.4;
  }

  .wave-track {
    position: relative;
    height: 82px;
    border-radius: var(--rad-control);
    background: var(--well);
    border: 1px solid var(--well-line);
    overflow: hidden;
    user-select: none;
    -webkit-user-select: none;
    touch-action: none;
    cursor: crosshair;
  }
  canvas {
    display: block;
    width: 100%;
    height: 100%;
  }

  .shade {
    position: absolute;
    top: 18px;
    bottom: 0;
    background: rgba(0, 0, 0, 0.36);
    pointer-events: none;
  }
  .shade.left {
    left: 0;
  }

  .trim-box {
    position: absolute;
    top: 18px;
    bottom: 0;
    border-top: 2px solid transparent;
    border-bottom: 2px solid transparent;
    pointer-events: none;
  }
  .trim-box.active {
    border-top-color: var(--accent);
    border-bottom-color: var(--accent);
    background: color-mix(in srgb, var(--accent) 7%, transparent);
  }

  .trim-handle {
    appearance: none;
    position: absolute;
    top: 18px;
    bottom: 0;
    width: 12px;
    margin-left: -6px;
    padding: 0;
    border: 0;
    background: transparent;
    cursor: ew-resize;
    z-index: 4;
    display: flex;
    align-items: center;
    justify-content: center;
  }
  .trim-handle span {
    width: 4px;
    height: 100%;
    border-radius: 2px;
    background: var(--accent);
    box-shadow: 0 0 0 1px rgba(0, 0, 0, 0.35);
    transition: width 120ms ease;
  }
  .trim-handle.out span {
    background: var(--warn);
  }
  .trim-handle:hover span,
  .trim-handle.dragging span {
    width: 6px;
  }

  .playhead {
    position: absolute;
    top: 0;
    bottom: 0;
    width: 1.5px;
    background: var(--ink);
    pointer-events: none;
    z-index: 3;
  }
  .ph-pill {
    position: absolute;
    top: 1px;
    left: 50%;
    transform: translateX(-50%);
    background: var(--ink);
    color: var(--canvas);
    font-size: 10px;
    line-height: 14px;
    height: 14px;
    padding: 0 var(--sp-1);
    border-radius: 3px;
    white-space: nowrap;
    font-variant-numeric: tabular-nums;
  }
  .wave-hint {
    position: absolute;
    inset: 0;
    display: grid;
    place-items: center;
    font-size: 11.5px;
    color: var(--ink-3);
    pointer-events: none;
  }
  .mono {
    font-family: var(--font-mono);
  }
</style>
