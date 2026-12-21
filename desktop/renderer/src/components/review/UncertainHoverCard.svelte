<script lang="ts">
  /**
   * 疑难句悬停复核结论 / 人工备注 / Diff 卡片（portal 到 body + 视口夹紧）。
   */
  import { anchorPopover } from '../../lib/popoverAnchor';
  import { flagStatusOf } from '../../lib/reviewFlags';
  import {
    cancelUncertainHoverClose,
    clearUncertainHover,
    getUncertainHover,
    scheduleUncertainHoverClose,
  } from '../../lib/reviewFlags.svelte';
  import { stageFullscreen } from '../../lib/stageFullscreen.svelte';
  import { app } from '../../lib/store.svelte';

  const hover = $derived(getUncertainHover());

  let lastFs = stageFullscreen.active;

  $effect(() => {
    const view = app.view;
    const fs = stageFullscreen.active;
    if (view !== 'review' || fs !== lastFs) {
      lastFs = fs;
      clearUncertainHover();
    }
  });

  const anchorOpts = $derived.by(() => {
    const el = hover.anchorEl;
    void hover.flag?.id;
    return {
      anchor: () => el,
      align: 'left' as const,
      width: 288,
      z: 322,
      onOutside: clearUncertainHover,
      onDetach: clearUncertainHover,
      onEscape: clearUncertainHover,
    };
  });

  function statusBadgeLabel(st: 'open' | 'reviewed' | 'needs_human'): string {
    if (st === 'reviewed') return 'Agent 已复核';
    if (st === 'needs_human') return '需人工拍板';
    return '待复核';
  }
</script>

{#if app.view === 'review' && hover.flag && hover.anchorEl}
  {@const flag = hover.flag}
  {@const st = flagStatusOf(flag)}
  {@const diff = flag.diff}
  <div
    class="unc-hover-card"
    role="tooltip"
    use:anchorPopover={anchorOpts}
    onmouseenter={cancelUncertainHoverClose}
    onmouseleave={scheduleUncertainHoverClose}
    onpointerdown={(e) => e.stopPropagation()}
  >
    <div class="unc-hc-head">
      <span
        class="unc-hc-badge"
        class:reviewed={st === 'reviewed'}
        class:needs-human={st === 'needs_human'}
      >
        {statusBadgeLabel(st)}
      </span>
    </div>

    {#if flag.note}
      <div class="unc-hc-sec">
        <div class="unc-hc-label">人工备注</div>
        <div class="unc-hc-body">{flag.note}</div>
      </div>
    {/if}

    {#if flag.agent_note}
      <div class="unc-hc-sec">
        <div class="unc-hc-label">复核说明</div>
        <div class="unc-hc-body">{flag.agent_note}</div>
      </div>
    {/if}

    {#if diff && (diff.ja_before !== undefined || diff.ja_after !== undefined || diff.zh_before !== undefined || diff.zh_after !== undefined || diff.time_before !== undefined || diff.time_after !== undefined)}
      <div class="unc-hc-sec">
        <div class="unc-hc-label">修订对比</div>
        {#if diff.ja_before !== undefined || diff.ja_after !== undefined}
          <div class="unc-hc-diff">
            {#if diff.ja_before !== undefined}
              <div class="diff-del">{diff.ja_before}</div>
            {/if}
            {#if diff.ja_after !== undefined}
              <div class="diff-ins">{diff.ja_after}</div>
            {/if}
          </div>
        {/if}
        {#if diff.zh_before !== undefined || diff.zh_after !== undefined}
          <div class="unc-hc-diff">
            {#if diff.zh_before !== undefined}
              <div class="diff-del">{diff.zh_before}</div>
            {/if}
            {#if diff.zh_after !== undefined}
              <div class="diff-ins">{diff.zh_after}</div>
            {/if}
          </div>
        {/if}
        {#if diff.time_before !== undefined || diff.time_after !== undefined}
          <div class="unc-hc-diff unc-hc-diff-time">
            {#if diff.time_before !== undefined}
              <div class="diff-del">{diff.time_before}</div>
            {/if}
            {#if diff.time_after !== undefined}
              <div class="diff-ins">{diff.time_after}</div>
            {/if}
          </div>
        {/if}
      </div>
    {/if}
  </div>
{/if}

<style>
  .unc-hover-card {
    width: 288px;
    padding: var(--sp-2) var(--sp-3);
    border-radius: var(--rad-sheet, 12px);
    background: var(--raise);
    border: 1px solid var(--line);
    box-shadow: var(--shadow-pop);
    color: var(--ink);
    display: flex;
    flex-direction: column;
    gap: 7px;
    pointer-events: auto;
  }
  .unc-hc-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
  }
  .unc-hc-badge {
    display: inline-flex;
    align-items: center;
    height: 18px;
    padding: 0 7px;
    border-radius: var(--rad-pill, 999px);
    font-size: var(--fs-label, 11px);
    font-weight: 600;
    background: var(--warn-soft);
    color: var(--warn);
  }
  .unc-hc-badge.reviewed {
    background: var(--success-soft);
    color: var(--success);
  }
  .unc-hc-badge.needs-human {
    background: var(--danger-soft);
    color: var(--danger);
  }
  .unc-hc-sec {
    display: flex;
    flex-direction: column;
    gap: 2px;
  }
  .unc-hc-label {
    font-size: var(--fs-label, 11px);
    font-weight: 600;
    color: var(--ink-3);
  }
  .unc-hc-body {
    font-size: var(--fs-sm, 12px);
    line-height: 1.45;
    color: var(--ink-2);
    white-space: pre-wrap;
    word-break: break-word;
  }
  .unc-hc-diff {
    display: flex;
    flex-direction: column;
    gap: 1px;
    padding: var(--sp-1) var(--sp-2);
    border-radius: var(--rad-sm, 6px);
    background: var(--surface);
    font-size: var(--fs-sm, 12px);
    line-height: 1.4;
    word-break: break-word;
  }
  .diff-del {
    color: var(--diff-del-ink);
    text-decoration: line-through;
  }
  .diff-ins {
    color: var(--diff-ins-ink);
  }
  .unc-hc-diff-time {
    font-family: var(--font-mono);
    font-size: var(--fs-label, 11px);
    font-variant-numeric: tabular-nums;
  }
</style>
