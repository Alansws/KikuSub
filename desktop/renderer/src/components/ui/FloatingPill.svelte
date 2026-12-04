<script lang="ts">
  import type { Snippet } from 'svelte';

  type Position = 'bottom-center' | 'bottom-right' | 'top-center' | 'static';

  let {
    visible = true,
    position = 'static',
    ariaLabel = undefined,
    class: extraClass = '',
    children,
  }: {
    visible?: boolean;
    position?: Position;
    ariaLabel?: string;
    class?: string;
    children?: Snippet;
  } = $props();
</script>

{#if visible}
  <div
    class="ui-pill ui-pill-{position} {extraClass}"
    role={ariaLabel ? 'region' : undefined}
    aria-label={ariaLabel}
  >
    {@render children?.()}
  </div>
{/if}

<style>
  .ui-pill {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-2);
    min-height: 32px;
    padding: var(--sp-1) var(--sp-3);
    border-radius: var(--rad-pill);
    background: var(--hud-bg);
    border: 1px solid var(--hud-border);
    color: var(--hud-ink);
    backdrop-filter: var(--hud-blur);
    -webkit-backdrop-filter: var(--hud-blur);
    box-shadow: var(--hud-shadow);
    font-size: 12px;
    line-height: 1;
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
    animation: uiPillIn 180ms var(--ease);
  }

  .ui-pill-bottom-center {
    position: absolute;
    left: 50%;
    bottom: var(--sp-3);
    transform: translateX(-50%);
    z-index: 40;
  }
  .ui-pill-bottom-right {
    position: absolute;
    right: var(--sp-4);
    bottom: var(--sp-4);
    z-index: 40;
  }
  .ui-pill-top-center {
    position: absolute;
    left: 50%;
    top: var(--sp-3);
    transform: translateX(-50%);
    z-index: 40;
  }

  @keyframes uiPillIn {
    from {
      opacity: 0;
      transform: translateY(4px);
    }
  }
  .ui-pill-bottom-center,
  .ui-pill-top-center {
    animation-name: uiPillCenterIn;
  }
  @keyframes uiPillCenterIn {
    from {
      opacity: 0;
      transform: translate(-50%, 4px);
    }
  }
</style>
