<script lang="ts">
  /**
   * 选区工具条：时间框选、轨道多选、以及「⇧ 连选」出来的两者同时存在。
   *
   * 从 `ReviewView.svelte` 抽出来的原因有两条：
   * - 那个文件有行数预算（只许变短），而这一块是一个完整的小界面单元；
   * - 批量复核入口已按产品决定删除（Q1/R1）；单句复核仍留在检查器与质检面板。
   *
   * 组件不拥有状态：选区归 ReviewView 管，这里只读 + 回调。
   * 两种选中同时存在时只出一根条：先报块数，再报时间范围，删除与转写一起给，
   * 否则 ⇧ 连选后时间选区会被「该不该显示」的条件藏掉。
   */
  import Icon from './Icon.svelte';
  import { CheckBox, MacButton, PopoverControl } from './ui';
  import { tcShort } from '../lib/time';
  import { vocalSeparation } from '../lib/vocalSeparation.svelte';
  import { audioRescue, rescueBar, rescueRange } from '../lib/audioRescue.svelte';
  import { insertCueAt } from '../lib/cueInsert.svelte';
  import { addRangeChapter } from '../lib/chapters.svelte';
  import { extractVisualTextRange, cancelVisualTextExtract, handoff } from '../lib/handoff.svelte';
  import { resplitPlanForSelection, triggerResplitAtPlayhead } from '../lib/cueResplit.svelte';

  let {
    selection = null,
    laneSelection = [],
    rangeBusy = false,
    onDelete,
    onTranscribe,
    onFocus,
    onSendSelection,
    onSeekSelection,
    onClearLane,
    onClearSelection,
  }: {
    selection?: { start: number; end: number } | null;
    laneSelection?: string[];
    rangeBusy?: boolean;
    onDelete: () => void;
    onTranscribe: () => void;
    onFocus: () => void;
    onSendSelection: () => void;
    onSeekSelection: () => void;
    onClearLane: () => void;
    onClearSelection: () => void;
  } = $props();

  const laneCount = $derived(laneSelection.length);
  const resplitPlan = $derived(resplitPlanForSelection(laneSelection, selection));
  let moreOpen = $state(false);

  $effect(() => {
    if (!selection) moreOpen = false;
  });

  /** 勾了「急救」时按同一个选区生成候选（只读，不写字幕）。 */
  function rescueSelection() {
    if (!selection) return;
    void rescueRange(selection.start, selection.end);
  }

  function clearAll() {
    onClearLane();
    if (selection) onClearSelection();
  }

  /** 识别进行中时按钮变成「取消」：长选区可能要跑几十秒，必须能中途放弃。 */
  const ocrBusyHere = $derived(handoff.ocrBusy && handoff.ocrBusyId === '__selection__');

  function extractSelectionOcr() {
    if (!selection) return;
    if (handoff.ocrBusy) {
      // 本次选区正在识别 → 取消；别的入口在跑 → 只提示，不打断它
      if (ocrBusyHere) cancelVisualTextExtract();
      return;
    }
    void extractVisualTextRange(selection.start, selection.end);
  }
</script>

{#if laneCount > 1 || selection}
  <div class="sel-hud-anchor">
    <div class="sel-bar" role="region" aria-label="选区操作">
      <div class="sel-info">
        {#if laneCount > 1}
          <span class="sel-count">已选 {laneCount} 块</span>
        {/if}
        {#if selection}
          <span class="sel-range">{tcShort(selection.start)} → {tcShort(selection.end)}</span>
          <b class="sel-dur">{(selection.end - selection.start).toFixed(2)}s</b>
        {:else}
          <b class="sel-dur">可批量删除</b>
        {/if}
      </div>

      <span class="sel-vsep" aria-hidden="true"></span>

      <div class="sel-actions">
        {#if laneCount > 1}
          <MacButton
            variant="destructive"
            size="sm"
            class="sel-danger"
            onclick={onDelete}
            title="删除选中字幕（⌘Z 可撤回）"
          >
            <Icon name="trash" size={11} />删除
          </MacButton>
        {/if}

        {#if resplitPlan.ok}
          <MacButton
            variant="ghost"
            size="sm"
            onclick={() =>
              void triggerResplitAtPlayhead(
                laneSelection,
                selection,
                clearAll,
                resplitPlan.ok && resplitPlan.first === resplitPlan.last
                  ? resplitPlan.first
                  : undefined,
              )}
            title="在播放头重断为两句（⇧W）"
          >
            <Icon name="split" size={11} />重断为两句
          </MacButton>
        {/if}

        {#if selection}
          <MacButton variant="ghost" size="sm" onclick={onSeekSelection} title="播放当前选区">
            <Icon name="play" size={10} />试听
          </MacButton>
          <MacButton variant="ghost" size="sm" onclick={onFocus} title="波形聚焦到选区">
            <Icon name="target" size={11} />聚焦
          </MacButton>

          <span class="sel-vsep" aria-hidden="true"></span>

          <label
            class="sel-sep"
            class:is-on={vocalSeparation.enabled}
            title={vocalSeparation.mode === 'to_asr'
              ? '人声分离（送识别模式）'
              : '人声分离（仅 VAD 切分）'}
          >
            <CheckBox bind:checked={vocalSeparation.enabled} ariaLabel="人声分离" />
            <span>分离</span>
          </label>
          <label
            class="sel-sep sel-rescue"
            class:is-on={audioRescue.enabled}
            title="生成 4 轨候选试听，采纳才写字幕"
          >
            <CheckBox bind:checked={audioRescue.enabled} ariaLabel="音频急救" />
            <span>急救</span>
          </label>

          <MacButton
            variant="ghost"
            size="sm"
            onclick={extractSelectionOcr}
            disabled={rangeBusy || (handoff.ocrBusy && !ocrBusyHere)}
            title={ocrBusyHere ? '取消画面文字识别' : '使用 Apple Vision 极速提取选区内的画面文字'}
          >
            {#if ocrBusyHere}
              <span class="spin"></span>取消
            {:else}
              <Icon name="sparkle" size={11} />画面文字
            {/if}
          </MacButton>

          <MacButton
            variant="primary"
            size="sm"
            class="hud-primary"
            onclick={audioRescue.enabled ? rescueSelection : onTranscribe}
            disabled={rangeBusy || rescueBar.running}
            title={audioRescue.enabled ? '生成 4 轨候选供试听' : '按当前参数转写选区'}
          >
            {#if rangeBusy || rescueBar.running}
              <span class="spin"></span>{audioRescue.enabled ? '生成中' : '转写中'}
            {:else}
              <Icon name="wave" size={11} />{audioRescue.enabled ? '生成候选' : '转写选区'}
            {/if}
          </MacButton>

          <PopoverControl
            bind:open={moreOpen}
            align="right"
            width={200}
            variant="menu"
            panelClass="sel-more-menu"
            ariaLabel="更多选区操作"
            onclose={() => (moreOpen = false)}
          >
            {#snippet trigger({ open, toggle })}
              <MacButton
                variant="ghost"
                size="sm"
                icon
                active={open}
                ariaLabel="更多选区操作"
                ariaExpanded={open}
                title="更多选区操作"
                onclick={toggle}
              >
                <Icon name="more" size={12} />
              </MacButton>
            {/snippet}
            {#snippet children()}
              <div class="sel-more-inner" role="menu" aria-label="更多选区操作">
                <button
                  type="button"
                  class="sel-menu-item"
                  role="menuitem"
                  onclick={() => {
                    moreOpen = false;
                    onSendSelection();
                  }}
                >
                  <Icon name="range" size={12} /><span>同步到转写页</span>
                </button>
                <button
                  type="button"
                  class="sel-menu-item"
                  role="menuitem"
                  onclick={() => {
                    moreOpen = false;
                    if (selection) void insertCueAt(selection.start, selection);
                  }}
                >
                  <Icon name="plus" size={12} /><span>按选区插入空字幕</span>
                </button>
                <button
                  type="button"
                  class="sel-menu-item"
                  role="menuitem"
                  onclick={() => {
                    moreOpen = false;
                    if (selection) void addRangeChapter(selection);
                  }}
                >
                  <Icon name="chapters" size={12} /><span>按选区新建章节</span>
                </button>
              </div>
            {/snippet}
          </PopoverControl>
        {/if}

        <MacButton
          variant="ghost"
          size="sm"
          icon
          class="sel-close"
          onclick={clearAll}
          title="取消选择（Esc）"
          ariaLabel="取消选择"
        >
          <Icon name="close" size={10} />
        </MacButton>
      </div>
    </div>
  </div>
{/if}

<style>
  /* 悬浮于走带条下方 / 波形区顶部内侧：零垂直占位，双主题原生抬升胶囊 */
  .sel-hud-anchor {
    position: absolute;
    left: 50%;
    top: calc(100% + 4px);
    transform: translateX(-50%);
    z-index: 30;
    max-width: calc(100% - var(--sp-4));
    pointer-events: none;
  }
  .sel-bar {
    pointer-events: auto;
    display: inline-flex;
    align-items: center;
    gap: 6px;
    height: 30px;
    max-width: 100%;
    padding: 0 6px 0 10px;
    border-radius: var(--rad-pill);
    background: var(--surface);
    border: 1px solid var(--line);
    box-shadow: var(--shadow-pop);
    overflow-x: auto;
    scrollbar-width: none;
  }
  .sel-bar::-webkit-scrollbar {
    display: none;
  }

  .sel-info {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-size: var(--fs-mono);
    line-height: 16px;
    color: var(--ink-2);
    font-variant-numeric: tabular-nums;
    font-family: var(--font-mono);
    white-space: nowrap;
  }
  .sel-dur {
    color: var(--ink);
    font-weight: 600;
  }
  .sel-count {
    font-family: var(--font-sans);
    color: var(--ink);
    font-weight: 500;
  }

  .sel-vsep {
    width: 1px;
    height: 14px;
    flex: 0 0 1px;
    background: var(--line);
  }

  .sel-actions {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    flex: 0 0 auto;
  }

  .sel-hud-anchor :global(.hud-primary) {
    border-radius: var(--rad-pill);
  }
  .sel-hud-anchor :global(.sel-danger) {
    border-radius: var(--rad-pill);
  }
  .sel-hud-anchor :global(.sel-close) {
    color: var(--ink-2);
  }

  .sel-sep {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    height: var(--row-h, 24px);
    padding: 0 6px;
    border-radius: var(--rad-pill);
    font-size: var(--fs-label);
    color: var(--ink-2);
    white-space: nowrap;
    cursor: default;
  }
  .sel-sep:hover {
    background: var(--raise-hover);
    color: var(--ink);
  }
  .sel-sep.is-on {
    background: var(--accent-soft);
    color: var(--accent-text);
  }

  .sel-more-inner {
    display: flex;
    flex-direction: column;
    gap: 1px;
  }
  .sel-menu-item {
    appearance: none;
    border: 0;
    background: transparent;
    color: var(--ink);
    font: inherit;
    font-size: var(--fs-sm);
    width: 100%;
    height: var(--row-h);
    padding: 0 var(--sp-2);
    border-radius: 4px;
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    text-align: left;
    cursor: default;
  }
  .sel-menu-item:hover:not(:disabled) {
    background: var(--accent-soft);
    color: var(--accent-text);
  }

  .spin {
    width: 9px;
    height: 9px;
    border-radius: 50%;
    border: 1.5px solid currentColor;
    border-top-color: transparent;
    animation: spin 650ms linear infinite;
  }
  @keyframes spin {
    to {
      transform: rotate(360deg);
    }
  }
  @media (max-width: 1220px) {
    .sel-range {
      display: none;
    }
  }
</style>
