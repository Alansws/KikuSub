<script lang="ts">
  import { tick } from 'svelte';
  import { portal } from '../../lib/portal';
  import { computeTooltipPosition, type TooltipPlacement } from '../../lib/floatingPosition';

  let {
    text,
    placement = 'top',
    label = '说明',
  }: {
    text: string;
    placement?: TooltipPlacement;
    label?: string;
  } = $props();

  let open = $state(false);
  let btnEl = $state<HTMLButtonElement | null>(null);
  let tipEl = $state<HTMLSpanElement | null>(null);
  let coords = $state<{ left: number; top: number }>({ left: -9999, top: -9999 });
  let ready = $state(false);

  function updatePosition() {
    if (!btnEl || !tipEl) return;
    const anchor = btnEl.getBoundingClientRect();
    if (anchor.width === 0 && anchor.height === 0) {
      open = false;
      return;
    }
    const tipRect = tipEl.getBoundingClientRect();
    const pos = computeTooltipPosition(
      { left: anchor.left, top: anchor.top, width: anchor.width, height: anchor.height },
      { width: tipRect.width || 220, height: tipRect.height || 36 },
      { width: window.innerWidth, height: window.innerHeight },
      placement,
    );
    coords = { left: pos.left, top: pos.top };
    ready = true;
  }

  $effect(() => {
    if (!open || !text) {
      ready = false;
      return;
    }
    let disposed = false;
    void tick().then(() => {
      if (!disposed) updatePosition();
    });
    const onReflow = () => updatePosition();
    const ro = typeof ResizeObserver !== 'undefined' && tipEl ? new ResizeObserver(onReflow) : null;
    if (ro && tipEl) ro.observe(tipEl);
    window.addEventListener('resize', onReflow);
    window.addEventListener('scroll', onReflow, true);
    return () => {
      disposed = true;
      ro?.disconnect();
      window.removeEventListener('resize', onReflow);
      window.removeEventListener('scroll', onReflow, true);
    };
  });

  function onKeydown(e: KeyboardEvent) {
    if (e.key === 'Escape' && open) {
      e.stopPropagation();
      open = false;
    }
  }
</script>

<span
  class="ui-tip-wrap"
  role="presentation"
  onmouseenter={() => (open = true)}
  onmouseleave={() => (open = false)}
>
  <button
    bind:this={btnEl}
    type="button"
    class="ui-tip-btn"
    aria-label={label}
    onfocus={() => (open = true)}
    onblur={() => (open = false)}
    onclick={(e) => {
      e.stopPropagation();
      open = !open;
    }}
    onkeydown={onKeydown}
  >
    <svg viewBox="0 0 16 16" width="14" height="14" fill="none" aria-hidden="true">
      <circle cx="8" cy="8" r="6" stroke="currentColor" stroke-width="1.25" />
      <path d="M8 7.2v4" stroke="currentColor" stroke-width="1.35" stroke-linecap="round" />
      <circle cx="8" cy="4.9" r="0.85" fill="currentColor" />
    </svg>
  </button>

  {#if open && text}
    <span
      bind:this={tipEl}
      use:portal
      class="ui-tip"
      class:ready
      style:left="{coords.left}px"
      style:top="{coords.top}px"
      role="tooltip"
    >
      {text}
    </span>
  {/if}
</span>

<style>
  .ui-tip-wrap {
    position: relative;
    display: inline-flex;
    align-items: center;
    flex: 0 0 auto;
  }

  .ui-tip-btn {
    appearance: none;
    border: 0;
    background: transparent;
    padding: 0;
    width: 22px;
    height: 22px;
    border-radius: 50%;
    display: grid;
    place-items: center;
    color: var(--ink-3);
    cursor: default;
    transition: color var(--dur-fast) var(--ease), background var(--dur-fast) var(--ease);
  }
  .ui-tip-btn:hover,
  .ui-tip-btn:focus-visible {
    color: var(--ink);
    background: var(--fill);
  }
  .ui-tip-btn:focus-visible {
    outline: 2px solid var(--accent-ring);
    outline-offset: 1px;
  }

  .ui-tip {
    position: fixed;
    z-index: 320;
    width: max-content;
    max-width: min(300px, calc(100vw - var(--sp-5)));
    padding: 6px 10px;
    border-radius: var(--rad-control);
    background: var(--hud-bg);
    border: 1px solid var(--hud-border);
    color: var(--hud-ink);
    backdrop-filter: var(--hud-blur);
    -webkit-backdrop-filter: var(--hud-blur);
    box-shadow: var(--hud-shadow);
    font-size: 11.5px;
    line-height: 18px;
    font-weight: 400;
    white-space: pre-line;
    overflow-wrap: anywhere;
    pointer-events: none;
    opacity: 0;
    transition: opacity 110ms var(--ease);
  }
  .ui-tip.ready {
    opacity: 1;
  }
</style>
