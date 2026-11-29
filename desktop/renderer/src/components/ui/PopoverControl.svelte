<script lang="ts">
  import type { Snippet } from 'svelte';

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
    align?: 'left' | 'right' | 'center';
    width?: number | string;
    ariaLabel?: string;
    onclose?: () => void;
    trigger: Snippet<[{ open: boolean; toggle: () => void }]>;
    children: Snippet<[{ close: () => void }]>;
  } = $props();

  let wrapEl = $state<HTMLDivElement | null>(null);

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

  $effect(() => {
    if (!open) return;
    const onPointerDown = (e: PointerEvent) => {
      if (!wrapEl?.contains(e.target as Node)) close();
    };
    const onKeydown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.stopPropagation();
        close();
      }
    };
    window.addEventListener('pointerdown', onPointerDown, true);
    window.addEventListener('keydown', onKeydown, true);
    return () => {
      window.removeEventListener('pointerdown', onPointerDown, true);
      window.removeEventListener('keydown', onKeydown, true);
    };
  });
</script>

<div class="ui-pop-wrap" bind:this={wrapEl}>
  {@render trigger({ open, toggle })}

  {#if open}
    <div
      class="ui-pop ui-pop-{align}"
      style:width={widthCss}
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
    position: absolute;
    top: calc(100% + 6px);
    z-index: 80;
    max-width: calc(100vw - var(--sp-6));
    background: var(--raise);
    border: 1px solid var(--line);
    border-radius: var(--rad-sheet);
    box-shadow: var(--shadow-pop);
    padding: var(--sp-3);
    color: var(--ink);
    -webkit-app-region: no-drag;
    animation: uiPopIn 180ms var(--ease);
  }
  .ui-pop-left {
    left: 0;
  }
  .ui-pop-right {
    right: 0;
  }
  .ui-pop-center {
    left: 50%;
    transform: translateX(-50%);
  }

  @keyframes uiPopIn {
    from {
      opacity: 0;
      transform: translateY(-4px);
    }
  }
</style>
