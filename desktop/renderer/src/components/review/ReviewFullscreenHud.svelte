<script lang="ts">
  /**
   * 核对台全屏态悬浮控制条（2026-12-18）。
   *
   * 仅在 `stageFullscreen.active` 为真时挂载于 `.frame` 内底部居中，
   * 直接消费 store / transport / translations，不经由 `ReviewView.svelte` 透传 props。
   */
  import Icon from '../Icon.svelte';
  import { IconButton, MacButton } from '../ui';
  import { app, play, seekTo } from '../../lib/store.svelte';
  import { pausePlayback, setRate, togglePlayback, transport } from '../../lib/transport.svelte';
  import { speedLabel } from '../../lib/playbackRate';
  import { setTrackMode } from '../../lib/translations.svelte';
  import { tc } from '../../lib/time';
  import {
    exitStageFullscreen,
    holdFullscreenHud,
    pingFullscreenHud,
    releaseFullscreenHud,
    stageFullscreen,
    syncFullscreenPlayingState,
  } from '../../lib/stageFullscreen.svelte';
  import { resetCondensedTracking } from '../../lib/condensedState.svelte';
  import type { TrackMode } from '../../lib/api';

  const SPEED_CYCLE = [1, 1.25, 1.5, 2, 0.75] as const;
  const SCRUB_THROTTLE_MS = 110;
  const TRACK_MODES: { id: TrackMode; label: string }[] = [
    { id: 'source', label: '原文' },
    { id: 'target', label: '译文' },
    { id: 'both', label: '双语' },
  ];

  let scrubbing = $state(false);
  let scrubTrackEl = $state<HTMLDivElement | null>(null);
  let wasPlayingBeforeScrub = false;
  let lastScrubSeekAt = 0;
  let pendingScrubTime: number | null = null;
  let scrubThrottleTimer: ReturnType<typeof setTimeout> | null = null;
  let pointerInsideHud = false;

  const totalDuration = $derived(play.duration || app.media?.duration || 0);
  const progressPct = $derived(
    totalDuration > 0 ? Math.min(100, Math.max(0, (play.time / totalDuration) * 100)) : 0,
  );
  const hasTranslation = $derived(Object.keys(app.translations).length > 0);

  function clearScrubTimer(): void {
    if (scrubThrottleTimer !== null) {
      clearTimeout(scrubThrottleTimer);
      scrubThrottleTimer = null;
    }
  }

  function timeFromPointer(clientX: number): number | null {
    if (!scrubTrackEl || totalDuration <= 0) return null;
    const rect = scrubTrackEl.getBoundingClientRect();
    if (rect.width <= 0) return null;
    const ratio = Math.min(1, Math.max(0, (clientX - rect.left) / rect.width));
    return ratio * totalDuration;
  }

  function scheduleScrubPreview(target: number): void {
    pendingScrubTime = target;
    const now = performance.now();
    if (now - lastScrubSeekAt >= SCRUB_THROTTLE_MS && !transport.video?.seeking) {
      clearScrubTimer();
      lastScrubSeekAt = now;
      seekTo(target);
      return;
    }
    if (scrubThrottleTimer !== null) return;
    scrubThrottleTimer = setTimeout(() => {
      scrubThrottleTimer = null;
      if (!scrubbing || pendingScrubTime === null) return;
      if (transport.video?.seeking) {
        scheduleScrubPreview(pendingScrubTime);
        return;
      }
      lastScrubSeekAt = performance.now();
      seekTo(pendingScrubTime);
    }, SCRUB_THROTTLE_MS);
  }

  function onScrubDown(e: PointerEvent): void {
    if (e.button !== 0 || totalDuration <= 0) return;
    e.preventDefault();
    scrubbing = true;
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
    wasPlayingBeforeScrub = play.playing;
    if (wasPlayingBeforeScrub) pausePlayback();
    holdFullscreenHud();
    const target = timeFromPointer(e.clientX);
    if (target !== null) {
      play.time = target;
      pendingScrubTime = target;
      scheduleScrubPreview(target);
    }
  }

  function onScrubMove(e: PointerEvent): void {
    if (!scrubbing) return;
    const target = timeFromPointer(e.clientX);
    if (target !== null) {
      play.time = target;
      scheduleScrubPreview(target);
    }
  }

  function onScrubUp(e: PointerEvent): void {
    if (!scrubbing) return;
    scrubbing = false;
    clearScrubTimer();
    try {
      (e.currentTarget as HTMLElement).releasePointerCapture(e.pointerId);
    } catch {
      // 忽略已释放的 pointer
    }
    const finalTarget =
      e.type === 'pointercancel'
        ? (pendingScrubTime ?? play.time)
        : (timeFromPointer(e.clientX) ?? pendingScrubTime ?? play.time);
    pendingScrubTime = null;
    seekTo(finalTarget, { play: wasPlayingBeforeScrub });
    resetCondensedTracking(finalTarget);
    if (!pointerInsideHud) {
      releaseFullscreenHud(wasPlayingBeforeScrub);
    }
  }

  function cycleSpeed(): void {
    const idx = SPEED_CYCLE.findIndex((r) => Math.abs(r - transport.rate) < 0.01);
    const nextRate = SPEED_CYCLE[(idx + 1) % SPEED_CYCLE.length];
    setRate(nextRate);
    pingFullscreenHud(play.playing);
  }

  $effect(() => {
    if (!stageFullscreen.active) {
      pointerInsideHud = false;
      scrubbing = false;
      clearScrubTimer();
      return;
    }
    syncFullscreenPlayingState(play.playing);
  });

  $effect(() => {
    return () => {
      clearScrubTimer();
    };
  });
</script>

{#if stageFullscreen.active}
  <div
    class="fs-hud"
    class:visible={stageFullscreen.hudVisible}
    role="region"
    aria-label="全屏播放控制"
    onpointerdown={(e) => {
      if ((e.target as HTMLElement | null)?.closest('button')) e.preventDefault();
    }}
    onpointerenter={() => {
      pointerInsideHud = true;
      holdFullscreenHud();
    }}
    onpointerleave={() => {
      pointerInsideHud = false;
      if (!scrubbing) releaseFullscreenHud(play.playing);
    }}
  >
    <IconButton
      label={play.playing ? '暂停' : '播放'}
      hint="空格"
      class="fs-btn"
      onclick={() => {
        togglePlayback();
        pingFullscreenHud(play.playing);
      }}
    >
      <Icon name={play.playing ? 'pause' : 'play'} size={14} />
    </IconButton>

    <span class="fs-tc">{tc(play.time, false)}</span>

    <div
      class="fs-scrub"
      class:scrubbing
      bind:this={scrubTrackEl}
      role="slider"
      tabindex="-1"
      aria-label="播放进度"
      aria-valuemin={0}
      aria-valuemax={totalDuration}
      aria-valuenow={Math.round(play.time)}
      onpointerdown={onScrubDown}
      onpointermove={onScrubMove}
      onpointerup={onScrubUp}
      onpointercancel={onScrubUp}
    >
      <div class="fs-scrub-track">
        <div class="fs-scrub-fill" style="width:{progressPct}%"></div>
        <div class="fs-scrub-thumb" style="left:{progressPct}%"></div>
      </div>
    </div>

    <span class="fs-tc">{tc(totalDuration, false)}</span>

    <div class="fs-modes" role="tablist" aria-label="字幕显示模式">
      {#each TRACK_MODES as mode (mode.id)}
        {@const disabled = mode.id !== 'source' && !hasTranslation}
        <button
          type="button"
          class="fs-mode-tab"
          class:on={app.track === mode.id}
          role="tab"
          aria-selected={app.track === mode.id}
          {disabled}
          onclick={() => {
            setTrackMode(mode.id);
            pingFullscreenHud(play.playing);
          }}
        >
          {mode.label}
        </button>
      {/each}
    </div>

    <MacButton
      variant="ghost"
      size="sm"
      class="fs-speed"
      title="切换播放倍速"
      onclick={cycleSpeed}
    >
      {speedLabel(transport.rate)}
    </MacButton>

    <IconButton
      label="退出全屏"
      hint="Esc"
      class="fs-btn"
      onclick={() => void exitStageFullscreen()}
    >
      <Icon name="compress" size={13} />
    </IconButton>
  </div>
{/if}

<style>
  .fs-hud {
    position: absolute;
    left: 50%;
    bottom: clamp(44px, 5.5vh, 64px);
    transform: translateX(-50%);
    z-index: 4;
    width: min(680px, calc(100vw - 48px));
    height: 42px;
    padding: 0 var(--sp-2);
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    border-radius: var(--rad-pill);
    border: 1px solid var(--hud-border);
    background: var(--hud-bg);
    color: var(--hud-ink);
    backdrop-filter: var(--hud-blur);
    -webkit-backdrop-filter: var(--hud-blur);
    box-shadow: var(--hud-shadow);
    opacity: 0;
    pointer-events: none;
    transition: opacity var(--dur-fast) var(--ease);
  }

  .fs-hud.visible {
    opacity: 1;
    pointer-events: auto;
  }

  .fs-hud :global(.fs-btn),
  .fs-hud :global(.fs-speed) {
    color: var(--hud-ink);
    flex-shrink: 0;
  }

  .fs-hud :global(.fs-btn:hover:not(:disabled)),
  .fs-hud :global(.fs-speed:hover:not(:disabled)) {
    background: var(--stage-tint-2);
    color: var(--hud-ink);
  }

  .fs-hud :global(.fs-speed) {
    font-family: var(--font-mono);
    font-size: var(--fs-label);
    font-variant-numeric: tabular-nums;
    padding: 0 var(--sp-2);
  }

  .fs-tc {
    font-family: var(--font-mono);
    font-size: var(--fs-mono);
    font-variant-numeric: tabular-nums;
    color: var(--hud-ink-2);
    flex-shrink: 0;
    user-select: none;
  }

  .fs-scrub {
    flex: 1;
    min-width: 64px;
    height: 28px;
    display: flex;
    align-items: center;
    cursor: pointer;
    touch-action: none;
  }

  .fs-scrub-track {
    position: relative;
    width: 100%;
    height: 4px;
    border-radius: var(--rad-pill);
    background: var(--stage-tint-2);
  }

  .fs-scrub-fill {
    position: absolute;
    left: 0;
    top: 0;
    bottom: 0;
    border-radius: var(--rad-pill);
    background: var(--hud-ink);
  }

  .fs-scrub-thumb {
    position: absolute;
    top: 50%;
    width: 10px;
    height: 10px;
    border-radius: var(--rad-pill);
    background: var(--hud-ink);
    transform: translate(-50%, -50%);
    opacity: 0;
    transition: opacity var(--dur-fast) var(--ease);
  }

  .fs-scrub:hover .fs-scrub-thumb,
  .fs-scrub.scrubbing .fs-scrub-thumb {
    opacity: 1;
    transform: translate(-50%, -50%) scale(1.15);
  }

  .fs-modes {
    display: inline-flex;
    align-items: center;
    padding: 2px;
    border-radius: var(--rad-seg);
    background: var(--stage-tint-1);
    flex-shrink: 0;
  }

  .fs-mode-tab {
    appearance: none;
    border: 0;
    background: transparent;
    color: var(--hud-ink-2);
    font-family: var(--font-sans);
    font-size: var(--fs-label);
    line-height: 1;
    padding: var(--sp-1) var(--sp-2);
    border-radius: var(--rad-tab);
    cursor: default;
    transition:
      background var(--dur-fast) var(--ease),
      color var(--dur-fast) var(--ease);
  }

  .fs-mode-tab.on {
    background: var(--stage-tint-2);
    color: var(--hud-ink);
  }

  .fs-mode-tab:disabled {
    opacity: 0.4;
  }
</style>
