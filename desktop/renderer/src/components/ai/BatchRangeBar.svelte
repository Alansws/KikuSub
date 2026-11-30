<script lang="ts">
  import { MacButton } from '../ui';
  import {
    DEFAULT_BATCH_SIZE,
    batchLabel,
    type CueRange,
  } from '../../lib/cueBatch';

  let {
    from = 1,
    to = 1,
    spanFrom = 1,
    spanTo = 1,
    count = 0,
    total = 0,
    size = DEFAULT_BATCH_SIZE,
    manual = false,
    disabled = false,
    onApply,
    onStep,
    onSize,
    onReset,
  }: {
    from?: number;
    to?: number;
    spanFrom?: number;
    spanTo?: number;
    count?: number;
    total?: number;
    size?: number;
    manual?: boolean;
    disabled?: boolean;
    onApply?: (from: number, to: number) => void;
    onStep?: (direction: 1 | -1) => void;
    onSize?: (size: number) => void;
    onReset?: () => void;
  } = $props();

  let fromText = $state('');
  let toText = $state('');
  let sizeText = $state('');
  let editing = $state(false);
  let sizeEditing = $state(false);

  $effect(() => {
    if (!editing) {
      fromText = String(from);
      toText = String(to);
    }
  });
  $effect(() => {
    if (!sizeEditing) sizeText = String(size);
  });

  const current = $derived<CueRange>({ from, to });
  const atStart = $derived(from <= spanFrom);
  const atEnd = $derived(to >= spanTo);

  function commitRange() {
    editing = false;
    const first = Number.parseInt(fromText, 10);
    const last = Number.parseInt(toText, 10);
    if (!Number.isFinite(first) || !Number.isFinite(last)) {
      fromText = String(from);
      toText = String(to);
      return;
    }
    onApply?.(first, last);
  }

  function commitSize() {
    sizeEditing = false;
    const next = Number.parseInt(sizeText, 10);
    if (!Number.isFinite(next) || next < 1) {
      sizeText = String(size);
      return;
    }
    onSize?.(Math.min(5000, next));
  }

  function onKey(event: KeyboardEvent, commit: () => void) {
    if (event.key === 'Enter') {
      event.preventDefault();
      commit();
      (event.currentTarget as HTMLInputElement).blur();
    } else if (event.key === 'Escape') {
      event.preventDefault();
      editing = false;
      sizeEditing = false;
      fromText = String(from);
      toText = String(to);
      sizeText = String(size);
    }
  }
</script>

<div class="cue-batch" class:manual aria-label="本次处理批次">
  <div class="batch-row">
    <input
      class="batch-no"
      type="text"
      inputmode="numeric"
      value={fromText}
      onfocus={() => (editing = true)}
      oninput={(event) => {
        editing = true;
        fromText = event.currentTarget.value;
      }}
      onblur={commitRange}
      onkeydown={(event) => onKey(event, commitRange)}
      title="本批起始条号（全片序号）"
      aria-label="本次批次起始条号"
      {disabled}
    />
    <span class="batch-tilde" aria-hidden="true">~</span>
    <input
      class="batch-no"
      type="text"
      inputmode="numeric"
      value={toText}
      onfocus={() => (editing = true)}
      oninput={(event) => {
        editing = true;
        toText = event.currentTarget.value;
      }}
      onblur={commitRange}
      onkeydown={(event) => onKey(event, commitRange)}
      title="本批结束条号（全片序号）"
      aria-label="本次批次结束条号"
      {disabled}
    />
    <span class="batch-count" title="本批命中条数 / 全片条数">
      {#if count > 0}<b>{batchLabel(current)}</b> · {count}/{total} 条{:else}范围内没有字幕{/if}
    </span>
    {#if manual}
      <MacButton
        variant="ghost"
        size="sm"
        class="batch-reset"
        onclick={() => onReset?.()}
        title="回到整个处理范围"
        {disabled}
      >
        整段
      </MacButton>
    {/if}
  </div>

  <div class="batch-row">
    <MacButton
      variant="secondary"
      size="sm"
      class="batch-step"
      onclick={() => onStep?.(-1)}
      disabled={disabled || atStart}
      title="上一批（按每批条数回退）"
    >
      ‹ 上一批
    </MacButton>
    <MacButton
      variant="secondary"
      size="sm"
      class="batch-step"
      onclick={() => onStep?.(1)}
      disabled={disabled || atEnd}
      title="下一批（从本批结束后继续）"
    >
      下一批 ›
    </MacButton>
    <label class="batch-size" title="每批条数：上一批 / 下一批按它步进">
      每批
      <input
        class="batch-size-no"
        type="text"
        inputmode="numeric"
        value={sizeText}
        onfocus={() => (sizeEditing = true)}
        oninput={(event) => {
          sizeEditing = true;
          sizeText = event.currentTarget.value;
        }}
        onblur={commitSize}
        onkeydown={(event) => onKey(event, commitSize)}
        aria-label="每批条数"
        {disabled}
      />
      条
    </label>
  </div>
</div>

<style>
  .cue-batch {
    display: flex;
    flex-direction: column;
    gap: 6px;
    min-width: 0;
    font-size: 12px;
    color: var(--ink-2);
  }

  .batch-row {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    flex-wrap: wrap;
    min-width: 0;
  }

  .batch-no,
  .batch-size-no {
    width: 54px;
    height: 26px;
    font: inherit;
    font-size: 12px;
    font-variant-numeric: tabular-nums;
    text-align: center;
    padding: 0 6px;
    border-radius: var(--rad-control);
    border: 1px solid var(--well-line);
    background: var(--well);
    color: var(--ink);
    outline: none;
    transition: border-color var(--dur-fast) var(--ease), background var(--dur-fast) var(--ease),
      box-shadow var(--dur-fast) var(--ease);
  }

  .batch-no:focus,
  .batch-size-no:focus {
    border-color: var(--accent);
    box-shadow: 0 0 0 2px var(--accent-soft);
    background: var(--well-focus);
  }

  .batch-size-no {
    width: 48px;
  }

  .batch-tilde {
    color: var(--ink-3);
  }

  .batch-count {
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
    margin-right: auto;
    color: var(--ink-2);
  }

  .batch-count b {
    color: var(--ink);
  }

  .batch-size {
    margin-left: auto;
    padding-right: 2px;
    display: inline-flex;
    align-items: center;
    gap: 6px;
    color: var(--ink-2);
    white-space: nowrap;
  }
</style>
