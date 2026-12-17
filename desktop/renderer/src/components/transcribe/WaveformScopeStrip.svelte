<script lang="ts">
  import type { Snippet } from 'svelte';
  import { api } from '../../lib/api';
  import { formatDuration, tcShort } from '../../lib/time';

  const peakOverviewCache = new Map<string, number[]>();

  let {
    mediaId = '',
    duration = 0,
    connected = false,
    startSec = null,
    endSec = null,
    isRange = false,
    sourceText = '',
    actions = undefined,
    onSelectRange,
  }: {
    mediaId?: string;
    duration?: number;
    connected?: boolean;
    startSec?: number | null;
    endSec?: number | null;
    isRange?: boolean;
    sourceText?: string;
    /** 右上角的「整片 / 区间」切换（Stage 4B：与波形合并成同一组，不再单独占一行）。 */
    actions?: Snippet;
    onSelectRange?: (startText: string, endText: string) => void;
  } = $props();

  let peaks = $state<number[]>([]);
  let loading = $state(false);
  let trackEl = $state<HTMLDivElement | null>(null);
  let dragMode = $state<'new' | 'start' | 'end' | null>(null);
  let anchorSec = 0;

  const effectiveStart = $derived.by(() => {
    if (!isRange || duration <= 0) return 0;
    return Math.max(0, Math.min(duration, startSec ?? 0));
  });
  const effectiveEnd = $derived.by(() => {
    if (!isRange || duration <= 0) return duration;
    return Math.max(effectiveStart, Math.min(duration, endSec ?? duration));
  });
  const startPct = $derived(duration > 0 ? (effectiveStart / duration) * 100 : 0);
  const endPct = $derived(duration > 0 ? (effectiveEnd / duration) * 100 : 100);

  const selectionDuration = $derived(
    duration > 0 ? Math.max(0, effectiveEnd - effectiveStart) : 0,
  );

  // 合成兜底波形（无媒体或离线预览时保持细密节奏）
  const bars = $derived.by(() => {
    if (peaks.length) return peaks;
    const count = 160;
    const out: number[] = [];
    for (let i = 0; i < count; i += 1) {
      const wave =
        0.22 +
        0.24 * Math.abs(Math.sin(i * 0.23)) +
        0.16 * Math.abs(Math.cos(i * 0.57));
      out.push(Number(wave.toFixed(3)));
    }
    return out;
  });

  $effect(() => {
    const id = mediaId;
    const ok = connected;
    if (!id || !ok) {
      peaks = [];
      return;
    }
    const cached = peakOverviewCache.get(id);
    if (cached) {
      peaks = cached;
      return;
    }
    let cancelled = false;
    loading = true;
    void api
      .peaks(id, { lod: 'overview', bins: 240 })
      .then((res) => {
        if (cancelled) return;
        const list = Array.isArray(res.peaks) ? res.peaks : [];
        if (list.length) peakOverviewCache.set(id, list);
        peaks = list;
      })
      .catch(() => {
        if (!cancelled) peaks = [];
      })
      .finally(() => {
        if (!cancelled) loading = false;
      });
    return () => {
      cancelled = true;
    };
  });

  function secFromPointer(clientX: number): number {
    if (!trackEl || duration <= 0) return 0;
    const rect = trackEl.getBoundingClientRect();
    if (rect.width <= 0) return 0;
    const ratio = Math.max(0, Math.min(1, (clientX - rect.left) / rect.width));
    return ratio * duration;
  }

  function emitRange(a: number, b: number) {
    if (!onSelectRange || duration <= 0) return;
    const lo = Math.max(0, Math.min(a, b));
    const hi = Math.min(duration, Math.max(a, b));
    if (hi - lo < 0.2) return;
    onSelectRange(tcShort(lo), tcShort(hi));
  }

  function startDrag(mode: 'new' | 'start' | 'end', e: PointerEvent) {
    if (!onSelectRange || duration <= 0 || e.button !== 0) return;
    e.preventDefault();
    e.stopPropagation();
    dragMode = mode;
    if (mode === 'new') {
      anchorSec = secFromPointer(e.clientX);
    } else if (mode === 'start') {
      anchorSec = effectiveEnd;
    } else {
      anchorSec = effectiveStart;
    }
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
  }

  function onPointerMove(e: PointerEvent) {
    if (!dragMode || duration <= 0) return;
    const cur = secFromPointer(e.clientX);
    if (dragMode === 'new') {
      emitRange(anchorSec, cur);
    } else if (dragMode === 'start') {
      emitRange(Math.min(cur, anchorSec - 0.2), anchorSec);
    } else {
      emitRange(anchorSec, Math.max(cur, anchorSec + 0.2));
    }
  }

  function endDrag() {
    dragMode = null;
  }
</script>

<div class="wave-strip" class:has-media={Boolean(mediaId)}>
  <div class="wave-meta">
    <div class="wave-left">
      {#if sourceText}
        <span class="scope-source hint">{sourceText}</span>
      {:else}
        <span class="wave-hint">{isRange ? '拖动两端手柄可微调区间' : '在波形上拖动即可选择区间'}</span>
      {/if}
    </div>
    <div class="wave-right">
      <div class="wave-times">
        {#if duration > 0}
          <span>{tcShort(effectiveStart)}</span>
          <span aria-hidden="true">–</span>
          <span>{tcShort(effectiveEnd)}</span>
          <span class="wave-dur">({formatDuration(selectionDuration)} / {formatDuration(duration)})</span>
        {:else}
          <span>未导入媒体</span>
        {/if}
      </div>
      {#if actions}{@render actions()}{/if}
    </div>
  </div>

  <div
    class="wave-track"
    class:loading
    class:dragging={Boolean(dragMode)}
    bind:this={trackEl}
    role="region"
    aria-label="音频波形范围选区"
    onpointerdown={(e) => startDrag('new', e)}
    onpointermove={onPointerMove}
    onpointerup={endDrag}
    onpointercancel={endDrag}
  >
    <div class="wave-bars" aria-hidden="true">
      {#each bars as amp, idx (idx)}
        {@const pct = ((idx + 0.5) / bars.length) * 100}
        {@const inside = !isRange || (pct >= startPct && pct <= endPct)}
        <span
          class="bar"
          class:inside
          class:muted={!mediaId}
          style:height="{Math.max(12, Math.min(96, Math.round(amp * 92)))}%"
        ></span>
      {/each}
    </div>

    {#if duration > 0 && isRange}
      <div
        class="wave-dim left"
        style:width="{startPct}%"
        aria-hidden="true"
      ></div>
      <div
        class="wave-dim right"
        style:left="{endPct}%"
        aria-hidden="true"
      ></div>
      <div
        class="wave-sel"
        style:left="{startPct}%"
        style:width="{Math.max(0.5, endPct - startPct)}%"
      >
        <button
          type="button"
          class="handle left"
          aria-label="调整起始时间"
          onpointerdown={(e) => startDrag('start', e)}
        ></button>
        <button
          type="button"
          class="handle right"
          aria-label="调整结束时间"
          onpointerdown={(e) => startDrag('end', e)}
        ></button>
      </div>
    {/if}
  </div>
</div>

<style>
  .wave-strip {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    padding: var(--sp-3) var(--sp-4);
    border-bottom: 0.5px solid var(--line-2);
  }

  .wave-meta {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-3);
    flex-wrap: wrap;
    min-width: 0;
  }
  .wave-left {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    min-width: 0;
  }
  .scope-source,
  .wave-hint {
    font-size: 11px;
    color: var(--ink-3);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .wave-right {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-3);
    flex-wrap: wrap;
    justify-content: flex-end;
    min-width: 0;
  }
  .wave-times {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    font-family: var(--font-mono);
    font-size: 11px;
    color: var(--ink-2);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }
  .wave-dur {
    color: var(--ink-3);
  }

  .wave-track {
    position: relative;
    height: 54px;
    border-radius: var(--rad-seg);
    background: var(--canvas);
    box-shadow: inset 0 0 0 0.5px var(--line-2);
    overflow: hidden;
    user-select: none;
    touch-action: none;
    cursor: crosshair;
  }
  .wave-track:not(.has-media) {
    cursor: default;
  }
  .wave-track.loading {
    opacity: 0.75;
  }

  .wave-bars {
    position: absolute;
    inset: 6px var(--sp-2);
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 1.5px;
    pointer-events: none;
  }
  .bar {
    flex: 1 1 0;
    min-width: 1px;
    border-radius: 1px;
    background: color-mix(in srgb, var(--ink-3) 36%, transparent);
    transition: background var(--dur-fast) var(--ease);
  }
  .bar.inside {
    background: color-mix(in srgb, var(--accent) 68%, var(--ink-2));
  }
  .bar.muted {
    background: color-mix(in srgb, var(--ink-3) 20%, transparent);
  }

  .wave-dim {
    position: absolute;
    top: 0;
    bottom: 0;
    background: color-mix(in srgb, var(--canvas) 45%, transparent);
    pointer-events: none;
  }
  .wave-dim.left {
    left: 0;
  }
  .wave-dim.right {
    right: 0;
  }

  .wave-sel {
    position: absolute;
    top: 0;
    bottom: 0;
    background: color-mix(in srgb, var(--accent) 12%, transparent);
    box-shadow:
      inset 0 1px 0 color-mix(in srgb, var(--accent) 45%, transparent),
      inset 0 -1px 0 color-mix(in srgb, var(--accent) 45%, transparent);
    pointer-events: none;
  }

  .handle {
    appearance: none;
    border: 0;
    padding: 0;
    position: absolute;
    top: 0;
    bottom: 0;
    width: 10px;
    background: transparent;
    pointer-events: auto;
    cursor: ew-resize;
  }
  .handle.left {
    left: -5px;
  }
  .handle.right {
    right: -5px;
  }
  .handle::after {
    content: '';
    position: absolute;
    top: 4px;
    bottom: 4px;
    left: 4px;
    width: 2px;
    border-radius: 1px;
    background: var(--accent);
  }
</style>
