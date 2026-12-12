<script lang="ts">
  /**
   * 舞台任务条（2026-12-10 · 舞台定高）。
   *
   * **永远在、永远 64px**：空闲 / 进行中 / 完成 / 失败四态同高，两行不折。
   * 这是「黑框不随底部信息条上下跳」的结构解法——旧版底部是
   * 「规格卡 + 警告行 + 进度卡 + 完成卡」四块可增可减的内容，任何一块出现或
   * 变高都会把视频区挤压一次。
   *
   * 铁律：
   * 1. 每行 `white-space: nowrap`，可变部分（文件名、错误）`ellipsis` + `title`；
   * 2. 警告不再占一行，合并成「⚠ N 条提示」按钮，点开是 popover；
   * 3. 完成态的文件清单走 `ModalSheet`，不把舞台撑高；
   * 4. 只留一个定位入口：单文件「在访达中显示」，多文件「打开输出文件夹」。
   */
  import Icon from '../Icon.svelte';
  import { MacButton, ModalSheet, PopoverControl } from '../ui';
  import { doneHeadline, donePrimaryLabel, doneRows, doneSheetSubtitle } from '../../lib/exportDone';
  import type { ExportPlan, ExportResult } from '../../lib/api';

  let {
    plan = null,
    specLabel = '',
    estimateLabel = '—',
    running = false,
    progress = 0,
    stageText = '',
    etaText = '',
    batchText = '',
    done = null,
    error = '',
    outDir = '',
    warnings = [],
    onCancel = () => {},
    onLocate = () => {},
  }: {
    plan?: ExportPlan | null;
    specLabel?: string;
    estimateLabel?: string;
    running?: boolean;
    progress?: number;
    stageText?: string;
    etaText?: string;
    batchText?: string;
    done?: ExportResult | null;
    error?: string;
    outDir?: string;
    /** `plan.warnings` + MKV 容器提示 + 分章降级提示，合并成一条 popover。 */
    warnings?: string[];
    onCancel?: () => void;
    onLocate?: () => void;
  } = $props();

  let sheetOpen = $state(false);
  let warnOpen = $state(false);
  const rows = $derived(done ? doneRows(done) : []);
  /** 四态：idle / running / done / error。名字不叫 `state`（会和 `$state` 撞）。 */
  const phase = $derived(error ? 'error' : done ? 'done' : running ? 'running' : 'idle');
  const warnCount = $derived(warnings.length);
</script>

<div class="stage-status" data-state={phase}>
  {#if error}
    <div class="status-line">
      <Icon name="warn" size={12} />
      <b class="err">导出失败</b>
      <span class="status-v" title={error}>{error}</span>
    </div>
    <div class="status-line">
      <span class="status-k">输出目录</span>
      <span class="status-v mono" title={outDir}>{outDir || '—'}</span>
    </div>
  {:else if done}
    <div class="status-line">
      <span class="status-ok"><Icon name="check" size={11} /></span>
      <b class="done-title">导出完成</b>
      <span class="status-v mono">{doneHeadline(done)}</span>
      <span class="status-spacer"></span>
      <MacButton size="sm" variant="secondary" onclick={onLocate}>{donePrimaryLabel(done)}</MacButton>
      <MacButton size="sm" variant="secondary" onclick={() => (sheetOpen = true)}>文件清单</MacButton>
    </div>
    <div class="status-line">
      <span class="status-k">{specLabel}</span>
      <span class="status-v mono">{estimateLabel}</span>
    </div>
  {:else if running}
    <div class="status-line">
      <span class="spin"></span>
      <b class="run-title">{stageText || '正在导出…'}</b>
      <span class="status-v mono">{progress}%</span>
      {#if etaText}<span class="status-k">{etaText}</span>{/if}
      {#if batchText}<span class="status-k">{batchText}</span>{/if}
      <span class="status-spacer"></span>
      <MacButton size="sm" variant="ghost" onclick={onCancel} disabled={stageText === '正在停止导出…'}>
        {stageText === '正在停止导出…' ? '停止中…' : '取消'}
      </MacButton>
    </div>
    <div class="status-line">
      <div class="run-bar"><i style="width:{Math.max(2, progress)}%"></i></div>
    </div>
  {:else}
    <div class="status-line">
      <span class="status-k">输出规格</span>
      <span class="status-v mono">{specLabel || '正在估算输出…'}</span>
      <span class="status-spacer"></span>
      <span class="status-k">预计</span>
      <span class="status-v mono">{estimateLabel}</span>
    </div>
    <div class="status-line">
      <span class="status-k hint" title={plan?.pipeline_hint ?? ''}>{plan?.pipeline_hint ?? ''}</span>
      {#if warnCount}
        <span class="status-spacer"></span>
        <!-- 警告不再占一行：合并成一颗按钮，浮层走 portal（祖先 overflow:hidden 裁不到） -->
        <PopoverControl bind:open={warnOpen} align="right" width={320} ariaLabel="导出提示">
          {#snippet trigger({ toggle })}
            <button type="button" class="warn-chip" aria-expanded={warnOpen} onclick={toggle}>
              ⚠ {warnCount} 条提示
            </button>
          {/snippet}
          {#snippet children()}
            <div class="warn-list">
              {#each warnings as warning (warning)}
                <p>{warning}</p>
              {/each}
            </div>
          {/snippet}
        </PopoverControl>
      {/if}
    </div>
  {/if}
</div>

{#if warnOpen && warnCount && !running && !done && !error}
  <div class="warn-pop" role="note">
    {#each warnings as warning (warning)}
      <p>{warning}</p>
    {/each}
  </div>
{/if}

<ModalSheet bind:open={sheetOpen} title="本次导出产物" subtitle={doneSheetSubtitle(done)} width={520}>
  <div class="rows">
    {#each rows as row (row.path)}
      <div class="row">
        <span class="kind" class:srt={row.kind === 'SRT'}>{row.kind}</span>
        <span class="name mono" title={row.path}>{row.name}</span>
        <span class="meta mono">{row.sizeText}{row.durationText ? ` · ${row.durationText}` : ''}</span>
        <button
          type="button"
          class="locate"
          title={`在访达中显示 ${row.name}`}
          aria-label={`在访达中显示 ${row.name}`}
          onclick={() => window.kikusub.revealInFinder(row.path)}
        >
          <Icon name="folder" size={11} />
        </button>
      </div>
    {/each}
  </div>
</ModalSheet>

<style>
  /* 定高：四态同高，两行（18 + 5 + 18），永远 64px */
  .stage-status {
    flex: 0 0 64px;
    height: 64px;
    display: flex;
    flex-direction: column;
    justify-content: center;
    gap: 5px;
    padding: 0 var(--sp-4);
    border-radius: var(--rad-card);
    background: var(--surface);
    box-shadow: var(--shadow-card);
    overflow: hidden;
  }
  .status-line {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    min-width: 0;
    height: 18px;
    white-space: nowrap;
  }
  .status-k {
    flex: 0 0 auto;
    font-size: 11px;
    color: var(--ink-3);
  }
  .status-k.hint {
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    flex: 0 1 auto;
  }
  .status-v {
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    font-size: 12px;
    color: var(--ink);
    font-variant-numeric: tabular-nums;
  }
  .status-spacer {
    margin-left: auto;
  }
  .status-ok {
    width: 16px;
    height: 16px;
    border-radius: 50%;
    display: grid;
    place-items: center;
    background: var(--success);
    color: var(--on-accent);
    flex: 0 0 auto;
  }
  .done-title,
  .run-title {
    flex: 0 0 auto;
    font-size: 12px;
    color: var(--ink);
  }
  .err {
    color: var(--danger);
    flex: 0 0 auto;
    font-size: 12px;
  }
  .run-bar {
    flex: 1 1 auto;
    height: 4px;
    border-radius: 2px;
    background: var(--well);
    overflow: hidden;
  }
  .run-bar i {
    display: block;
    height: 100%;
    background: var(--accent);
    transition: width 160ms linear;
  }
  .spin {
    width: 11px;
    height: 11px;
    flex: 0 0 auto;
    border-radius: 50%;
    border: 1.5px solid var(--line);
    border-top-color: var(--accent);
    animation: spin 900ms linear infinite;
  }
  @keyframes spin {
    to {
      transform: rotate(360deg);
    }
  }
  .warn-chip {
    height: 18px;
    padding: 0 6px;
    border: 0;
    border-radius: var(--rad-xs);
    background: var(--warn-soft);
    color: var(--warn);
    font: inherit;
    font-size: 10.5px;
    cursor: default;
  }
  .warn-chip:hover {
    filter: brightness(0.97);
  }
  /* 提示浮层由 PopoverControl 渲染到 body，这里只放内容样式 */
  .warn-list p {
    margin: 0 0 6px;
    font-size: 11.5px;
    line-height: 17px;
    color: var(--warn);
    white-space: normal;
  }
  .warn-list p:last-child {
    margin-bottom: 0;
  }
  .rows {
    display: flex;
    flex-direction: column;
    gap: 2px;
  }
  .row {
    display: grid;
    grid-template-columns: 34px minmax(0, 1fr) auto 20px;
    align-items: center;
    gap: var(--sp-2);
    height: 28px;
    padding: 0 var(--sp-1);
    border-radius: var(--rad-xs);
  }
  .row:hover {
    background: var(--row-hover);
  }
  .kind {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    height: 16px;
    border-radius: 3px;
    background: var(--accent-soft);
    color: var(--accent-text);
    font-size: 9px;
    font-weight: 700;
    letter-spacing: 0.02em;
  }
  .kind.srt {
    background: var(--well);
    color: var(--ink-2);
  }
  .name {
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    font-size: 11.5px;
    color: var(--ink);
  }
  .meta {
    font-size: 10.5px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
  .locate {
    appearance: none;
    border: 0;
    background: transparent;
    color: var(--accent);
    padding: 0;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    cursor: default;
  }
</style>
