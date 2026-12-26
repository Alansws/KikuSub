<script lang="ts">
  import Icon from './Icon.svelte';
  import { chapters } from '../lib/chapters.svelte';

  let lockedTitles = $derived(
    chapters.activeLeases
      .map((item) => item.chapter_title || item.chapter_id)
      .filter(Boolean)
      .join('、'),
  );
</script>

{#if chapters.activeLeases.length > 0}
  <div class="parallel-banner" role="status" aria-live="polite">
    <span class="parallel-icon" aria-hidden="true">
      <Icon name="lock" size={13} />
    </span>
    <span class="parallel-text">
      并行分章模式进行中，界面编辑已暂停（当前锁定：{lockedTitles}），全部章节释放后自动恢复
    </span>
  </div>
{/if}

<style>
  .parallel-banner {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding: var(--sp-2) var(--sp-4);
    background: color-mix(in srgb, var(--warn) 12%, var(--surface));
    border-bottom: 1px solid color-mix(in srgb, var(--warn) 28%, var(--line));
    color: var(--ink);
    font-size: var(--fs-ui);
    line-height: 1.4;
    flex-shrink: 0;
  }

  .parallel-icon {
    display: inline-flex;
    align-items: center;
    color: var(--warn);
    flex-shrink: 0;
  }

  .parallel-text {
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
</style>
