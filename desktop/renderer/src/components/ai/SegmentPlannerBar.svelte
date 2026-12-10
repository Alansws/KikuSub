<script lang="ts">
  /**
   * 「分批处理」开关 + 时间锚定分段胶囊（K-2a）。
   *
   * 设计上有意与旧的 `BatchRangeBar` 划清界限：
   *
   * - **开关即生效**：打开就切好段、落在第 1 段，不需要在任何输入框里敲回车。
   * - **胶囊而不是条号输入框**：`1 ✓  2 ●  3` —— 点哪段看哪段，用户看得懂
   *   「我做到第几段了」，也不需要理解「第 451–600 条」这种坐标。
   * - **段是时刻，不是条号**：段标签写 `05:12–10:40`，与时间轴上的空白对得上。
   *
   * 手填条号仍然存在，但收进折叠的「高级」里——它是少数场景（我要跳过某一段），
   * 不该是唯一入口（旧版最反直觉的地方）。
   */
  import { MacButton } from '../ui';
  import { DEFAULT_BATCH_SIZE } from '../../lib/cueBatch';
  import { segmentClockLabel, type SegmentPlan } from '../../lib/segmentPlan';

  let {
    enabled = false,
    plan,
    index = 0,
    size = DEFAULT_BATCH_SIZE,
    disabled = false,
    compact = false,
    doneIndexes = undefined,
    fmt,
    onToggle,
    onSelect,
    onStep,
    onSize,
    onRebuild,
  }: {
    enabled?: boolean;
    plan: SegmentPlan;
    index?: number;
    size?: number;
    disabled?: boolean;
    compact?: boolean;
    doneIndexes?: number[];
    fmt: (sec: number) => string;
    onToggle?: (on: boolean) => void;
    onSelect?: (index: number) => void;
    onStep?: (direction: 1 | -1) => void;
    onSize?: (size: number) => void;
    onRebuild?: () => void;
  } = $props();

  let advanced = $state(false);
  let sizeText = $state('');
  let sizeEditing = $state(false);

  $effect(() => {
    if (!sizeEditing) sizeText = String(size);
  });

  const segments = $derived(plan.segments);
  const total = $derived(segments.length);
  const current = $derived(segments.find((seg) => seg.index === index) ?? segments[0] ?? null);
  const doneSet = $derived(new Set(doneIndexes ?? []));
  const doneCount = $derived(
    doneIndexes !== undefined
      ? doneIndexes.length
      : Math.min(Math.max(index - 1, 0), Math.max(total - 1, 0)),
  );
  function isDone(segIndex: number): boolean {
    return doneIndexes !== undefined ? doneSet.has(segIndex) : segIndex < index;
  }

  function commitSize() {
    sizeEditing = false;
    const value = Number.parseInt(sizeText, 10);
    if (!Number.isFinite(value) || value < 1) {
      sizeText = String(size);
      return;
    }
    onSize?.(value);
    onRebuild?.();
  }
</script>

{#if compact}
  {#if enabled && segments.length > 1}
    <div class="compact-rail" role="tablist" aria-label="分段胶囊">
      <span class="compact-meta">
        分段 {index || 1}/{total}{#if current} · {segmentClockLabel(current, fmt)} · {current.count} 条{/if}
      </span>
      <div class="compact-pills">
        {#each segments as seg (seg.index)}
          {@const active = seg.index === index}
          {@const done = isDone(seg.index)}
          <button
            type="button"
            role="tab"
            aria-selected={active}
            class="pill compact-pill"
            class:active
            class:done
            disabled={disabled}
            onclick={() => onSelect?.(seg.index)}
            title={`第 ${seg.index} 段 · ${segmentClockLabel(seg, fmt)} · ${seg.count} 条`}
          >
            {seg.index}{#if done} ✓{:else if active} ●{/if}
          </button>
        {/each}
      </div>
    </div>
  {/if}
{:else}
<div class="seg-bar" class:off={!enabled}>
  <label class="toggle" title="开启后按时间段切成固定的几段，前面怎么改都不会让后面的段错位">
    <input
      type="checkbox"
      checked={enabled}
      disabled={disabled}
      onchange={(e) => onToggle?.((e.currentTarget as HTMLInputElement).checked)}
    />
    <span>分批处理</span>
  </label>

  {#if enabled}
    <div class="nav">
      <MacButton
        variant="ghost"
        size="sm"
        disabled={index <= 1}
        onclick={() => onStep?.(-1)}
        title="上一段"
        aria-label="上一段"
      >‹</MacButton>
      <span class="pos">
        第 {index || 1} / {total || 1} 段
        {#if total > 1}<em>· 已过 {doneCount} 段</em>{/if}
      </span>
      <MacButton
        variant="ghost"
        size="sm"
        disabled={index >= total}
        onclick={() => onStep?.(1)}
        title="下一段"
        aria-label="下一段"
      >›</MacButton>
    </div>

    {#if current}
      <span class="clock" title="这一段的起止时刻：前面重排改了多少条，这个边界都不变">
        {segmentClockLabel(current, fmt)} · {current.count} 条
      </span>
    {/if}

    <button
      type="button"
      class="advanced-toggle"
      aria-expanded={advanced}
      onclick={() => (advanced = !advanced)}
    >高级</button>

    {#if advanced}
      <span class="size">
        每段
        <input
          class="size-input"
          inputmode="numeric"
          value={sizeText}
          oninput={(e) => {
            sizeEditing = true;
            sizeText = (e.currentTarget as HTMLInputElement).value;
          }}
          onblur={commitSize}
          onkeydown={(e) => {
            if (e.key === 'Enter') {
              e.preventDefault();
              commitSize();
            }
          }}
        />
        条
      </span>
      <MacButton variant="ghost" size="sm" onclick={() => onRebuild?.()} title="按当前条数重新切段">
        重切
      </MacButton>
    {/if}
  {:else}
    <span class="hint">默认处理整段；条目多时打开它按时间段分几次做</span>
  {/if}
</div>

{#if enabled && segments.length > 1}
  <div class="rail" role="tablist" aria-label="分段">
    {#each segments as seg (seg.index)}
      <button
        type="button"
        role="tab"
        aria-selected={seg.index === index}
        class="pill"
        class:active={seg.index === index}
        class:past={isDone(seg.index)}
        onclick={() => onSelect?.(seg.index)}
        title={`第 ${seg.index} 段 · ${segmentClockLabel(seg, fmt)} · ${seg.count} 条`}
      >
        {seg.index}{#if isDone(seg.index)} ✓{/if}
      </button>
    {/each}
  </div>
{/if}
{/if}

<style>
  .seg-bar {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: var(--sp-1) var(--sp-2);
    min-height: 28px;
    font-size: var(--fs-sm);
    color: var(--ink-2);
    /* 424px 浮层里一行放不下时必须换行，绝不撑出横向滚动条 */
    min-width: 0;
  }
  .toggle {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    cursor: pointer;
    color: var(--ink-2);
    white-space: nowrap;
  }
  .toggle input {
    margin: 0;
    accent-color: var(--accent);
  }
  .nav {
    display: inline-flex;
    align-items: center;
    gap: 2px;
  }
  .pos {
    font-variant-numeric: tabular-nums;
    color: var(--ink);
    white-space: nowrap;
  }
  .pos em {
    font-style: normal;
    color: var(--ink-3);
  }
  .clock {
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .hint {
    color: var(--ink-3);
  }
  .advanced-toggle {
    margin-left: auto;
    flex: 0 0 auto;
    border: 0;
    background: none;
    padding: 0 2px;
    color: var(--ink-3);
    font-size: var(--fs-sm);
    cursor: pointer;
  }
  .advanced-toggle:hover {
    color: var(--ink);
  }
  .size {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    color: var(--ink-3);
  }
  .size-input {
    width: 46px;
    text-align: right;
    font-variant-numeric: tabular-nums;
  }
  .rail {
    display: flex;
    flex-wrap: wrap;
    gap: var(--sp-1);
    padding: 2px var(--sp-3) 6px;
  }
  .pill {
    flex: 0 0 auto;
    min-width: 24px;
    height: 20px;
    padding: 0 6px;
    border: 1px solid var(--line);
    border-radius: 5px;
    background: var(--raise);
    color: var(--ink-2);
    font-size: var(--fs-label);
    font-variant-numeric: tabular-nums;
    cursor: pointer;
  }
  .pill:hover {
    border-color: var(--accent-line);
    color: var(--ink);
  }
  .pill.past {
    color: var(--ink-2);
  }
  .pill.active {
    border-color: var(--accent);
    color: var(--ink);
    background: var(--accent-soft);
  }
  .compact-rail {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    flex-wrap: wrap;
    min-width: 0;
  }
  .compact-meta {
    font-size: var(--fs-label);
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }
  .compact-pills {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: var(--sp-1);
    min-width: 0;
  }
  .compact-pill.done:not(.active) {
    color: var(--success);
    border-color: color-mix(in srgb, var(--success) 35%, var(--line));
  }
</style>
