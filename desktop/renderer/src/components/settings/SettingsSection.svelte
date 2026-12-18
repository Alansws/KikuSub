<script lang="ts">
  /**
   * 设置页分组外壳：左对齐卡片边缘的紧凑标题 + 极简副标 + 右侧统计。
   */
  import type { Snippet } from 'svelte';

  let {
    title,
    caption = '',
    meta = '',
    layout = 'block',
    settingId = '',
    children,
  }: {
    title: string;
    caption?: string;
    meta?: string;
    layout?: 'block' | 'grid2';
    settingId?: string;
    children: Snippet;
  } = $props();
</script>

<section class="set-section" data-setting-id={settingId || undefined}>
  <div class="set-section-head">
    <div class="set-section-title-wrap">
      <h2 class="set-section-title">{title}</h2>
      {#if caption}
        <span class="set-section-caption">{caption}</span>
      {/if}
    </div>
    {#if meta}
      <span class="set-section-meta">{meta}</span>
    {/if}
  </div>
  <div class="set-section-body" class:grid={layout === 'grid2'}>
    {@render children()}
  </div>
</section>

<style>
  .set-section {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
  .set-section-head {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: var(--sp-3);
    padding: 0 var(--sp-1);
  }
  .set-section-title-wrap {
    display: flex;
    align-items: baseline;
    flex-wrap: wrap;
    gap: var(--sp-2);
    min-width: 0;
  }
  .set-section-title {
    margin: 0;
    font-size: var(--fs-sm);
    line-height: 16px;
    font-weight: 600;
    color: var(--ink-2);
  }
  .set-section-caption {
    font-size: var(--fs-label);
    line-height: 15px;
    color: var(--ink-3);
  }
  .set-section-meta {
    margin-left: auto;
    font-size: var(--fs-label);
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
    flex: 0 0 auto;
  }
  .set-section-body {
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
    min-width: 0;
  }
</style>
