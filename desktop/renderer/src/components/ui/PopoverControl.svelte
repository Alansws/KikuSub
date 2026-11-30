<script lang="ts">
  import { tick, type Snippet } from 'svelte';
  import { portal } from '../../lib/portal';
  import { computePopoverPosition, type PopoverAlign } from '../../lib/floatingPosition';

  let {
    open = $bindable(false),
    align = 'right',
    width = 280,
    ariaLabel = undefined,
    onclose = undefined,
    trigger,
    children,
  }: {
    open?: boolean;
    align?: PopoverAlign;
    width?: number | string;
    ariaLabel?: string;
    onclose?: () => void;
    trigger: Snippet<[{ open: boolean; toggle: () => void }]>;
    children: Snippet<[{ close: () => void }]>;
  } = $props();

  let wrapEl = $state<HTMLDivElement | null>(null);
  let popEl = $state<HTMLDivElement | null>(null);
  let coords = $state<{ left: number; top: number }>({ left: -9999, top: -9999 });
  let ready = $state(false);

  function close() {
    if (!open) return;
    open = false;
    onclose?.();
  }

  function toggle() {
    if (open) close();
    else open = true;
  }

  const widthCss = $derived(typeof width === 'number' ? `${width}px` : width);

  function updatePosition() {
    if (!wrapEl || !popEl) return;
    const anchor = wrapEl.getBoundingClientRect();
    if (anchor.width === 0 && anchor.height === 0) {
      close();
      return;
    }
    const popRect = popEl.getBoundingClientRect();
    const fallbackW = typeof width === 'number' ? width : 280;
    const pos = computePopoverPosition(
      { left: anchor.left, top: anchor.top, width: anchor.width, height: anchor.height },
      { width: popRect.width || fallbackW, height: popRect.height || 180 },
      { width: window.innerWidth, height: window.innerHeight },
      align,
    );
    coords = { left: pos.left, top: pos.top };
    ready = true;
  }

  $effect(() => {
    if (!open) {
      ready = false;
      return;
    }
    let disposed = false;
    void tick().then(() => {
      if (!disposed) updatePosition();
    });

    const onReflow = () => updatePosition();
    const ro = typeof ResizeObserver !== 'undefined' && popEl ? new ResizeObserver(onReflow) : null;
    if (ro && popEl) ro.observe(popEl);

    const onPointerDown = (e: PointerEvent) => {
      const target = e.target as Node | null;
      if (!target) return;
      if (wrapEl?.contains(target) || popEl?.contains(target)) return;
      if (target instanceof Element && target.closest('.ui-tip, .ui-pop')) return;
      close();
    };
    const onKeydown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.stopPropagation();
        close();
      }
    };

    window.addEventListener('resize', onReflow);
    window.addEventListener('scroll', onReflow, true);
    window.addEventListener('pointerdown', onPointerDown, true);
    window.addEventListener('keydown', onKeydown, true);
    return () => {
      disposed = true;
      ro?.disconnect();
      window.removeEventListener('resize', onReflow);
      window.removeEventListener('scroll', onReflow, true);
      window.removeEventListener('pointerdown', onPointerDown, true);
      window.removeEventListener('keydown', onKeydown, true);
    };
  });
</script>

<div class="ui-pop-wrap" bind:this={wrapEl}>
  {@render trigger({ open, toggle })}

  {#if open}
    <div
      bind:this={popEl}
      use:portal
      class="ui-pop"
      class:ready
      style:width={widthCss}
      style:left="{coords.left}px"
      style:top="{coords.top}px"
      role="dialog"
      aria-label={ariaLabel}
    >
      {@render children({ close })}
    </div>
  {/if}
</div>

<style>
  .ui-pop-wrap {
    position: relative;
    display: inline-flex;
    align-items: center;
  }

  .ui-pop {
    position: fixed;
    z-index: 280;
    max-width: calc(100vw - var(--sp-5));
    max-height: calc(100vh - var(--sp-5));
    overflow-y: auto;
    background: var(--raise);
    border: 1px solid var(--line);
    border-radius: var(--rad-sheet);
    box-shadow: var(--shadow-pop);
    padding: var(--sp-3) var(--sp-4);
    color: var(--ink);
    -webkit-app-region: no-drag;
    opacity: 0;
    transition: opacity 120ms var(--ease);
  }
  .ui-pop.ready {
    opacity: 1;
  }
</style>
