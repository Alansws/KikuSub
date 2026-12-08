<script lang="ts">
  /**
   * 疑难句筛选条（2026-12-08）。
   *
   * 一条 28px 的安静横条，只在有标记时出现：计数 + 上一条 / 下一条 + 只看疑难 +
   * 清除全部。它挂在字幕表上方（表格自己管滚动，筛选条不能跟着虚拟列表滚）。
   *
   * 筛选是**视图投影**（`lib/reviewFlagTable.ts`），不改字幕表、不新增历史：
   * 关掉筛选就回到全量列表，标记本身不受影响。
   */
  import Icon from '../Icon.svelte';
  import { MacButton } from '../ui';
  import { app, play } from '../../lib/store.svelte';
  import { exportCueAudioClip, clipBusy } from '../../lib/audioClip.svelte';
  import {
    clearAllFlags,
    currentFlagCount,
    flagFilter,
    stepFlag,
    toggleFlagFilter,
  } from '../../lib/reviewFlags.svelte';
  import { flagCountLabel, flaggedRows } from '../../lib/reviewFlags';
  import { flagPosition } from '../../lib/reviewFlagTable';

  const count = $derived(currentFlagCount());
  const rows = $derived(flaggedRows(app.cues, app.uncertain));
  const position = $derived(flagPosition(rows, play.selected));
</script>

{#if count > 0}
  <div class="flag-bar" data-flag-bar>
    <span class="fb-label">{flagCountLabel(count, position)}</span>
    <div class="fb-sep"></div>
    <MacButton
      variant="ghost"
      size="sm"
      icon
      onclick={() => stepFlag(-1)}
      title="上一条疑难句"
      ariaLabel="上一条疑难句"
    >
      <Icon name="chevron-left" size={11} />
    </MacButton>
    <MacButton
      variant="ghost"
      size="sm"
      icon
      onclick={() => stepFlag(1)}
      title="下一条疑难句"
      ariaLabel="下一条疑难句"
    >
      <Icon name="chevron-right" size={11} />
    </MacButton>
    <MacButton
      variant={flagFilter.only ? 'secondary' : 'ghost'}
      size="sm"
      active={flagFilter.only}
      ariaPressed={flagFilter.only}
      onclick={toggleFlagFilter}
      title={
        flagFilter.only
          ? '回到全量字幕列表（标记仍在）'
          : '只看被标记的疑难句'
      }
    >
      {flagFilter.only ? '退出筛选' : '只看疑难'}
    </MacButton>
    <div class="fb-spacer"></div>
    <MacButton
      variant="ghost"
      size="sm"
      class="fb-export"
      onclick={() => void exportCueAudioClip(play.selected)}
      disabled={position < 0 || clipBusy.index >= 0}
      title="导出当前疑难句的音频片段（无损 WAV，前后各留 0.5 秒）"
    >
      {clipBusy.index >= 0 ? '导出中…' : '导出片段'}
    </MacButton>
    <MacButton
      variant="ghost"
      size="sm"
      icon
      onclick={() => void clearAllFlags()}
      title="清除全部疑难标记（一次 ⌘Z 可撤回）"
      ariaLabel="清除全部疑难标记"
    >
      <Icon name="close" size={10} />
    </MacButton>
  </div>
{/if}

<style>
  .flag-bar {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    min-height: 26px;
    padding: 0 var(--sp-3);
    border-bottom: 0.5px solid var(--line-2);
    background: var(--warn-soft);
    color: var(--ink-2);
    font-size: 10.5px;
    line-height: 1;
    flex: 0 0 auto;
  }
  .fb-label {
    color: var(--warn);
    font-weight: 600;
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }
  .fb-sep {
    width: 1px;
    height: 12px;
    background: var(--line-2);
    margin: 0 2px;
  }
  .fb-spacer {
    flex: 1 1 auto;
  }
  .flag-bar :global(.fb-export) {
    font-size: 10.5px;
    white-space: nowrap;
  }
</style>
