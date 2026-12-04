<script lang="ts">
  import type { Snippet } from 'svelte';

  let {
    title,
    subtitle = '',
    children,
  }: { title: string; subtitle?: string; children?: Snippet } = $props();
</script>

<header class="page-head">
  <div class="page-head-row">
    <div class="page-head-copy">
      <h1 class="page-title">{title}</h1>
      {#if subtitle}
        <p class="page-sub">{subtitle}</p>
      {/if}
    </div>
    {#if children}
      <div class="page-actions">{@render children()}</div>
    {/if}
  </div>
</header>

<style>
  .page-head {
    margin: 0 0 var(--sp-6);
  }
  .page-head-row {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: var(--sp-5);
  }
  .page-head-copy {
    min-width: 0;
  }
  .page-title {
    margin: 0;
    font-size: 20px;
    line-height: 28px;
    font-weight: 650;
    letter-spacing: -0.02em;
    color: var(--ink);
  }
  .page-sub {
    margin: var(--sp-1) 0 0;
    max-width: 680px;
    font-size: var(--fs-body);
    line-height: var(--lh-body);
    color: var(--ink-2);
  }
  .page-actions {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    flex: 0 0 auto;
    padding-top: 2px;
  }
</style>
