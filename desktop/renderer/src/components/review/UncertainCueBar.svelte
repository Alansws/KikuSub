<script lang="ts">
  /**
   * 疑难句的**零高度**入口（2026-12-09 重做）。
   *
   * 上一版把它做成表格上方一条 26px 的常驻横条，用户当场否掉了：疑难句是低频的
   * 个人待办，不该长期吃掉纵向空间（1360×838 下那等于少一整行字幕）。
   *
   * 现在它只活在**表头右端那一簇**里（断点徽章的左边），高度 0：
   *
   * - 没有疑难句：**什么都不渲染**（不是灰态、不是占位，是彻底不存在）；
   * - 有疑难句、没在筛选：一枚「⚑ 3」胶囊，点它进入筛选；
   * - 正在筛选：同一位置换成「3/3 ‹ › 只看 ✓」，再点「只看」退出。
   *
   * 筛选是**视图投影**（`lib/reviewFlagTable.ts`），不改字幕表、不进历史。
   * 组件自己读 store，不给父组件加行数（红线 11）。
   */
  import Icon from '../Icon.svelte';
  import { app, jumpToCue, play, toast } from '../../lib/store.svelte';
  import {
    acceptAllReviewedFlags,
    currentFlagCount,
    disableFlagFilter,
    enableFlagFilter,
    flagFilter,
    stepFlag,
    toggleFlagFilter,
  } from '../../lib/reviewFlags.svelte';
  import { flagForCue, flaggedRows, flagStatusOf, reviewedFlagCount } from '../../lib/reviewFlags';
  import { flagPosition } from '../../lib/reviewFlagTable';

  const count = $derived(currentFlagCount());
  const reviewedCount = $derived(reviewedFlagCount(app.cues, app.uncertain));
  const rows = $derived(flaggedRows(app.cues, app.uncertain));
  const position = $derived(flagPosition(rows, play.selected));
  /** 筛选态里的「第 k / N 条」；当前句不是疑难句时只显示总数。 */
  const posLabel = $derived(position >= 0 ? `${position + 1}/${count}` : `${count}`);

  function handleAcceptClick() {
    if (!flagFilter.only) {
      if (!enableFlagFilter()) return;
      const firstReviewedIdx = app.cues.findIndex(
        (cue) => flagStatusOf(flagForCue(cue, app.uncertain)) === 'reviewed',
      );
      if (firstReviewedIdx >= 0) jumpToCue(firstReviewedIdx);
      toast(`已筛选 ${reviewedCount} 条待验收疑难句，悬停绿旗核对后再点「确认销旗」`);
      return;
    }
    void acceptAllReviewedFlags();
  }
</script>

{#if count > 0}
  <div class="fg" data-flag-bar>
    <div class="fg-group" class:filtering={flagFilter.only}>
      <button
        type="button"
        class="fg-count"
        class:on={flagFilter.only}
        onclick={toggleFlagFilter}
        title={flagFilter.only
          ? `正在只看疑难句（${count} 条）：点这里回到全量字幕列表`
          : `全片 ${count} 条疑难句：点这里只看它们`}
        aria-pressed={flagFilter.only}
        aria-label={flagFilter.only ? '退出疑难筛选' : '只看疑难句'}
        data-flag-filter
      >
        <Icon name="flag" size={10} />
        <span class="fg-num">{posLabel}</span>
      </button>
      {#if flagFilter.only}
        <button
          type="button"
          class="fg-step"
          onclick={() => stepFlag(-1)}
          title="上一条疑难句（⌥⌘↑）"
          aria-label="上一条疑难句"
        >
          <Icon name="chevron-left" size={10} />
        </button>
        <button
          type="button"
          class="fg-step"
          onclick={() => stepFlag(1)}
          title="下一条疑难句（⌥⌘↓）"
          aria-label="下一条疑难句"
        >
          <Icon name="chevron-right" size={10} />
        </button>
        <button
          type="button"
          class="fg-step"
          onclick={disableFlagFilter}
          title="退出疑难筛选，回到全量字幕列表"
          aria-label="退出疑难筛选"
        >
          <Icon name="close" size={9} />
        </button>
      {/if}
    </div>
    {#if reviewedCount > 0}
      <button
        type="button"
        class="fg-accept"
        onclick={handleAcceptClick}
        title={flagFilter.only
          ? '一键验收并清除所有已复核（绿旗）疑难句（⌘Z 可撤回）'
          : '筛选并查看已复核（绿旗）的疑难句，核对后再确认销旗'}
        aria-label={flagFilter.only ? '确认销旗已复核疑难句' : '筛选查看待验收疑难句'}
        data-flag-accept
      >
        <Icon name="check" size={10} />
        <span>{flagFilter.only ? `确认销旗 ${reviewedCount}` : `待验收 ${reviewedCount}`}</span>
      </button>
    {/if}
  </div>
{/if}

<style>
  /* 表头里的一簇，高度 = 表头行高，不额外占纵向空间。 */
  .fg {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    flex: 0 0 auto;
  }
  .fg-group {
    display: inline-flex;
    align-items: center;
  }
  .fg-group.filtering {
    height: 20px;
    border-radius: var(--rad-control);
    border: 1px solid color-mix(in srgb, var(--warn) 42%, transparent);
    background: var(--surface);
    overflow: hidden;
    align-items: stretch;
    gap: 0;
  }
  .fg-count {
    appearance: none;
    height: 20px;
    padding: 0 7px;
    border: 1px solid color-mix(in srgb, var(--warn) 28%, transparent);
    border-radius: var(--rad-control);
    background: var(--warn-soft);
    color: var(--warn);
    font: inherit;
    font-size: var(--fs-label);
    font-weight: 600;
    font-variant-numeric: tabular-nums;
    display: inline-flex;
    align-items: center;
    gap: 3px;
    cursor: default;
    white-space: nowrap;
    transition:
      background var(--dur-fast) var(--ease),
      border-color var(--dur-fast) var(--ease);
  }
  .fg-count:hover {
    background: color-mix(in srgb, var(--warn) 20%, transparent);
    border-color: color-mix(in srgb, var(--warn) 44%, transparent);
  }
  .fg-count:focus-visible {
    outline: 2px solid var(--accent-ring);
    outline-offset: 1px;
  }
  /* 筛选态：贴合 .fg-group.filtering 左端，去外框与圆角，底色更实一档。 */
  .fg-count.on {
    height: 100%;
    border: 0;
    border-radius: 0;
    background: color-mix(in srgb, var(--warn) 22%, transparent);
  }
  .fg-count.on:hover {
    background: color-mix(in srgb, var(--warn) 28%, transparent);
  }
  .fg-num {
    letter-spacing: 0;
  }
  .fg-step {
    appearance: none;
    width: 18px;
    height: 100%;
    padding: 0;
    border: 0;
    border-left: 1px solid var(--line);
    border-radius: 0;
    background: transparent;
    color: var(--ink-3);
    display: inline-flex;
    align-items: center;
    justify-content: center;
    cursor: pointer;
  }
  .fg-step:hover {
    background: var(--fill);
    color: var(--ink);
  }
  .fg-accept {
    appearance: none;
    height: 20px;
    padding: 0 7px;
    border: 1px solid color-mix(in srgb, var(--success) 32%, transparent);
    border-radius: var(--rad-control);
    background: var(--success-soft);
    color: var(--success);
    font: inherit;
    font-size: var(--fs-label);
    font-weight: 600;
    font-variant-numeric: tabular-nums;
    display: inline-flex;
    align-items: center;
    gap: 3px;
    cursor: pointer;
    white-space: nowrap;
    transition:
      background var(--dur-fast) var(--ease),
      border-color var(--dur-fast) var(--ease);
  }
  .fg-accept:hover {
    background: color-mix(in srgb, var(--success) 20%, transparent);
    border-color: color-mix(in srgb, var(--success) 50%, transparent);
  }
</style>
