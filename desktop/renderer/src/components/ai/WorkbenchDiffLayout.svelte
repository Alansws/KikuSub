<script lang="ts">
  import type { Snippet } from 'svelte';
  import AuditionMiniBar from './AuditionMiniBar.svelte';

  let {
    framed = true,
    progress = null,
    class: extraClass = '',
    left = undefined,
    center = undefined,
    right = undefined,
    rail = undefined,
    status = undefined,
    banners = undefined,
    children,
  }: {
    framed?: boolean;
    progress?: number | null;
    class?: string;
    left?: Snippet;
    center?: Snippet;
    right?: Snippet;
    rail?: Snippet;
    /** K-3：单槽状态条（StatusStrip），替代三页各自堆叠的 banners。 */
    status?: Snippet;
    /** 旧横幅槽，仅供尚未迁移的页面（Dual）使用。 */
    banners?: Snippet;
    children?: Snippet;
  } = $props();
</script>

<div class="aiw-page wdl-page {extraClass}">
  <header class="aiw-head wdl-head">
    <div class="wdl-bar">
      <div class="wdl-bar-left">
        {@render left?.()}
      </div>
      <div class="wdl-bar-center">
        {@render center?.()}
      </div>
      <div class="wdl-bar-right">
        {@render right?.()}
      </div>
    </div>

    {#if progress !== null}
      <div class="aiw-progress" aria-hidden="true">
        <i style={`width:${Math.max(2, Math.min(100, progress))}%`}></i>
      </div>
    {/if}

    {#if rail}
      <div class="wdl-rail">
        {@render rail()}
      </div>
    {/if}

    {#if status}
      <div class="wdl-status">
        {@render status()}
      </div>
    {/if}

    {#if banners}
      <div class="wdl-banners">
        {@render banners()}
      </div>
    {/if}
  </header>

  <div class="wdl-stage" class:wdl-stage-framed={framed}>
    {#if framed}
      <div class="wdl-surface">
        {@render children?.()}
      </div>
    {:else}
      {@render children?.()}
    {/if}
  </div>

  <AuditionMiniBar />
</div>

<style>
  .wdl-page {
    position: relative;
    flex: 1;
    min-height: 0;
    display: flex;
    flex-direction: column;
    background: var(--canvas);
  }

  .wdl-head {
    flex: 0 0 auto;
    background: var(--canvas);
    border-bottom: 0;
  }

  .wdl-bar {
    min-height: 40px;
    max-height: 44px;
    padding: 6px var(--sp-4);
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    border-bottom: 0.5px solid var(--line-2);
    min-width: 0;
  }

  .wdl-bar-left {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-2);
    flex: 0 0 auto;
    min-width: 0;
  }

  .wdl-bar-center {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    flex: 1 1 auto;
    min-width: 0;
  }

  .wdl-bar-right {
    display: inline-flex;
    align-items: center;
    justify-content: flex-end;
    gap: var(--sp-2);
    flex: 0 0 auto;
  }

  .wdl-rail {
    padding: var(--sp-2) var(--sp-4) 0;
  }

  .wdl-status {
    display: flex;
    flex-direction: column;
  }

  .wdl-banners {
    display: flex;
    flex-direction: column;
  }

  .wdl-stage {
    flex: 1;
    min-height: 0;
    display: flex;
    flex-direction: column;
  }

  .wdl-stage-framed {
    padding: var(--sp-3) var(--sp-4) var(--sp-4);
  }

  .wdl-surface {
    flex: 1;
    min-height: 0;
    display: flex;
    flex-direction: column;
    background: var(--surface);
    border-radius: var(--rad-card);
    box-shadow: var(--shadow-card);
    border: 0.5px solid var(--line-2);
    overflow: hidden;
  }
</style>
