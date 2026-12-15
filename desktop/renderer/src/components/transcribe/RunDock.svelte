<script lang="ts">
  import type { Snippet } from 'svelte';
  import Icon from '../Icon.svelte';
  import { MacButton } from '../ui';

  type RunState = 'idle' | 'running' | 'done' | 'error';

  let {
    summary = '',
    detail = '',
    blocked = '',
    buttonLabel = '开始转写',
    disabled = false,
    state = 'idle' as RunState,
    pct = 0,
    stage = '',
    statusText = '',
    statusNote = '',
    error = '',
    doneCta = null as null | { label: string; onclick: () => void },
    savedPath = '',
    extraActions = undefined as Snippet | undefined,
    onrun,
    oncancel,
    onreveal,
  }: {
    summary?: string;
    detail?: string;
    blocked?: string;
    buttonLabel?: string;
    disabled?: boolean;
    state?: RunState;
    pct?: number;
    stage?: string;
    statusText?: string;
    statusNote?: string;
    error?: string;
    doneCta?: null | { label: string; onclick: () => void };
    savedPath?: string;
    extraActions?: Snippet;
    onrun?: () => void;
    oncancel?: () => void;
    onreveal?: () => void;
  } = $props();

  const shownPct = $derived(Math.max(0, Math.min(100, Math.round(pct))));
</script>

<header class="dock" class:running={state === 'running'} aria-live="polite">
  <div class="dock-body">
    <div class="dock-copy">
      {#if state === 'running'}
        <div class="status">
          <span class="spin" aria-hidden="true"></span>
          <span class="status-text">{stage || '准备中…'}</span>
          <span class="pct">{shownPct}%</span>
        </div>
        <div
          class="meter"
          role="progressbar"
          aria-label="转写进度"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={shownPct}
        >
          <i style="width:{shownPct}%"></i>
        </div>
      {:else if state === 'done'}
        <div class="status done">
          <Icon name="check" size={12} />
          <span class="status-text">{statusText}</span>
          {#if statusNote}<span class="status-note">{statusNote}</span>{/if}
        </div>
      {:else if state === 'error'}
        <div class="status err" title={error}>
          <Icon name="warn" size={12} />
          <span class="status-text">{statusText || '转写引擎异常中断'}</span>
          <span class="status-note err">可在任务报告中查看详情</span>
        </div>
      {/if}

      <div class="plan">{summary}</div>
      <div class="detail" class:blocked={Boolean(blocked)}>{blocked || detail}</div>
    </div>

    <div class="dock-actions">
      {#if extraActions}
        {@render extraActions()}
      {/if}
      {#if state === 'running'}
        <MacButton variant="destructive" destructiveSolid size="md" onclick={oncancel}>
          <Icon name="stop" size={12} />中途打断
        </MacButton>
      {:else}
        {#if state === 'done' && savedPath}
          <MacButton variant="secondary" size="sm" onclick={onreveal}>在访达中显示</MacButton>
        {/if}
        {#if state === 'done' && doneCta}
          <MacButton variant="secondary" size="sm" onclick={doneCta.onclick}>{doneCta.label}</MacButton>
        {/if}
        <MacButton
          variant="primary"
          size="md"
          class="run-btn"
          onclick={onrun}
          disabled={disabled || Boolean(blocked)}
        >
          <Icon name="play" size={12} />{buttonLabel}
        </MacButton>
      {/if}
    </div>
  </div>
</header>

<style>
  .dock {
    flex: 0 0 auto;
    padding: var(--sp-3) 0;
    min-width: 0;
  }

  .dock-body {
    display: flex;
    align-items: center;
    gap: var(--sp-4);
    min-width: 0;
  }
  .dock-copy {
    flex: 1;
    min-width: 0;
  }

  .status {
    display: flex;
    align-items: center;
    gap: 6px;
    min-width: 0;
    font-size: 12px;
    line-height: 17px;
    color: var(--ink-2);
    margin-bottom: 5px;
  }
  .status.done {
    color: var(--success);
  }
  .status.err {
    color: var(--danger);
  }
  .status-text {
    font-weight: 600;
    white-space: nowrap;
    flex: 0 0 auto;
    max-width: 62%;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .status-note {
    min-width: 0;
    font-weight: 400;
    font-size: 11.5px;
    color: var(--ink-3);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .status-note.err {
    color: var(--danger);
    flex: 1 1 auto;
  }
  .pct {
    margin-left: auto;
    font-family: var(--font-mono);
    font-size: 11.5px;
    font-variant-numeric: tabular-nums;
    color: var(--ink-2);
    flex: 0 0 auto;
  }

  .meter {
    height: 4px;
    border-radius: 2px;
    background: var(--well);
    overflow: hidden;
    margin: 0 0 6px;
  }
  .meter > i {
    display: block;
    height: 100%;
    border-radius: 2px;
    background: var(--accent);
    transition: width 260ms var(--ease);
  }
  @media (prefers-reduced-motion: reduce) {
    .meter > i {
      transition: none;
    }
    .spin {
      animation: none;
    }
  }

  .plan {
    font-size: var(--fs-body);
    line-height: 18px;
    font-weight: 550;
    color: var(--ink);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .detail {
    margin-top: 2px;
    font-size: 11.5px;
    line-height: 16px;
    color: var(--ink-3);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .detail.blocked {
    color: var(--warn);
  }

  .dock-actions {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    flex: 0 0 auto;
  }
  .dock-actions :global(.run-btn) {
    min-width: 132px;
  }

  .spin {
    width: 11px;
    height: 11px;
    flex: 0 0 11px;
    border-radius: 50%;
    border: 1.5px solid var(--accent-soft);
    border-top-color: var(--accent);
    animation: spin 900ms linear infinite;
  }
  @keyframes spin {
    to {
      transform: rotate(360deg);
    }
  }

  @media (max-width: 900px) {
    .dock-body {
      gap: var(--sp-2);
      flex-wrap: wrap;
    }
    .status-note {
      display: none;
    }
  }
</style>
