<script lang="ts">
  import type { Snippet } from 'svelte';

  let {
    title = '',
    description = '',
    compact = false,
    headerAction = undefined,
    children,
  }: {
    title?: string;
    description?: string;
    compact?: boolean;
    headerAction?: Snippet;
    children?: Snippet;
  } = $props();
</script>

<section class="ui-group" class:ui-group-compact={compact}>
  {#if title || headerAction}
    <div class="ui-group-head">
      {#if title}
        <h3 class="ui-group-title">{title}</h3>
      {/if}
      {#if headerAction}
        <div class="ui-group-action">
          {@render headerAction()}
        </div>
      {/if}
    </div>
  {/if}

  <div class="ui-group-card">
    {@render children?.()}
  </div>

  {#if description}
    <p class="ui-group-desc">{description}</p>
  {/if}
</section>

<style>
  .ui-group {
    display: flex;
    flex-direction: column;
    gap: 6px;
  }

  .ui-group-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
    padding: 0 var(--sp-4);
  }
  .ui-group-title {
    margin: 0;
    font-size: 11.5px;
    font-weight: 600;
    line-height: 16px;
    letter-spacing: 0.01em;
    color: var(--ink-2);
  }
  .ui-group-action {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
  }

  .ui-group-card {
    background: var(--surface);
    border-radius: var(--rad-card);
    box-shadow: var(--shadow-card);
    overflow: visible;
  }
  .ui-group-card > :global(:first-child) {
    border-top-left-radius: var(--rad-card);
    border-top-right-radius: var(--rad-card);
  }
  .ui-group-card > :global(:last-child) {
    border-bottom-left-radius: var(--rad-card);
    border-bottom-right-radius: var(--rad-card);
  }
  .ui-group-card > :global(.ui-row + .ui-row)::before {
    content: '';
    position: absolute;
    top: 0;
    left: var(--sp-4);
    right: 0;
    height: 0.5px;
    background: var(--line-2);
    pointer-events: none;
  }

  .ui-group-desc {
    margin: 0;
    padding: 0 var(--sp-4);
    font-size: 11px;
    line-height: 16px;
    color: var(--ink-3);
  }
</style>
