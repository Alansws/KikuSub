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
  import { telemetryOf, type ExportTelemetry } from '../../lib/exportProgress';
  import {
    etaChipText,
    percentText,
    phaseText,
    telemetryLine,
    telemetryTooltip,
  } from '../../lib/exportTelemetryText';

  let {
    plan = null,
    specLabel = '',
    estimateLabel = '—',
    running = false,
    progress = 0,
    telemetry = null,
    pipelineInfo = '',
    stageText = '',
    etaText = '',
    etaS = null,
    batchText = '',
    done = null,
    error = '',
    outDir = '',
    warnings = [],
    onCancel = () => {},
    onLocate = () => {},
    onPause = () => {},
    onResume = () => {},
  }: {
    plan?: ExportPlan | null;
    specLabel?: string;
    estimateLabel?: string;
    running?: boolean;
    progress?: number;
    /** HandBrake 级遥测（fps / 均帧 / 倍速 / 已写体积 / 阶段 / 目标文件名）。 */
    telemetry?: ExportTelemetry | null;
    /** 实际编码管线（`hevc_videotoolbox · 音频直通`），悬停气泡用。 */
    pipelineInfo?: string;
    stageText?: string;
    etaText?: string;
    /** 剩余秒数（数值版）：行 1 的 `剩 00:31` 与 Dock 胶囊共用同一份。 */
    etaS?: number | null;
    batchText?: string;
    done?: ExportResult | null;
    error?: string;
    outDir?: string;
    /** `plan.warnings` + MKV 容器提示 + 分章降级提示，合并成一条 popover。 */
    warnings?: string[];
    onCancel?: () => void;
    onLocate?: () => void;
    /** 编码中暂停（SIGSTOP）：长片遇到临时重负载时让出算力，不废掉已编部分。 */
    onPause?: () => void;
    onResume?: () => void;
  } = $props();

  let sheetOpen = $state(false);
  let warnOpen = $state(false);
  const rows = $derived(done ? doneRows(done) : []);
  /** 四态：idle / running / done / error。名字不叫 `state`（会和 `$state` 撞）。 */
  const phase = $derived(error ? 'error' : done ? 'done' : running ? 'running' : 'idle');
  const warnCount = $derived(warnings.length);
  /** 遥测缺省时给一份空读数，模板里不用到处 `?.`；总时长首秒兜底 plan.duration。 */
  const t = $derived.by(() => {
    const base = telemetry ?? telemetryOf(null);
    return base.totalS <= 0 && (plan?.duration ?? 0) > 0
      ? { ...base, totalS: plan!.duration }
      : base;
  });
  const percentShown = $derived(t.percentFloat > 0 ? t.percentFloat : progress);
  const phaseShown = $derived(phaseText(t));
  const etaChip = $derived(etaChipText(etaS));
  const tele = $derived(telemetryLine(t));
  const hoverDetail = $derived(
    telemetryTooltip(t, {
      stage: stageText,
      target: t.targetName,
      path: outDir,
      pipeline: pipelineInfo,
    }),
  );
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
      {#if pipelineInfo}
        <!-- E6：真实管线（硬编 / 软编 / 零拷贝 / 音频直通 / 回退次数）一眼可见 -->
        <span class="status-k">编码管线</span>
        <span class="status-v mono" title={pipelineInfo}>{pipelineInfo}</span>
        <span class="status-spacer"></span>
        <span class="status-k">{specLabel}</span>
      {:else}
        <span class="status-k">{specLabel}</span>
        <span class="status-v mono">{estimateLabel}</span>
      {/if}
    </div>
  {:else if running}
    <!-- 行 1：阶段 · 状态 · 目标文件名 | 小数百分比 · 剩余 · [暂停] [取消] -->
    <div class="status-line">
      <span class="spin"></span>
      {#if phaseShown}<span class="status-k mono">{phaseShown}</span>{/if}
      <b class="run-title">{stageText || '正在导出…'}</b>
      {#if t.targetName}
        <span class="status-v mono run-name" title={t.targetName}>{t.targetName}</span>
      {/if}
      <span class="status-spacer"></span>
      {#if t.paused}
        <span class="status-k paused">已暂停</span>
      {:else}
        <span class="status-v mono pct" title={percentText(t.percentFloat, 2)}>
          {percentText(percentShown)}
        </span>
        {#if etaChip}<span class="status-k mono">{etaChip}</span>{/if}
      {/if}
      {#if batchText}<span class="status-k">{batchText}</span>{/if}
      {#if t.paused}
        <MacButton size="sm" variant="secondary" onclick={onResume} title="接着编码，已编好的部分不会重来">
          继续
        </MacButton>
      {:else}
        <MacButton size="sm" variant="ghost" onclick={onPause} title="暂停编码（可随时继续）">暂停</MacButton>
      {/if}
      <MacButton size="sm" variant="ghost" onclick={onCancel} disabled={stageText === '正在停止导出…'}>
        {stageText === '正在停止导出…' ? '停止中…' : '取消'}
      </MacButton>
    </div>
    <!-- 行 2：进度条 + HandBrake 级遥测（fps · 均帧 · 倍速 · 已编/总长 · 体积） -->
    <div class="status-line" title={hoverDetail}>
      <div class="run-bar"><i style="width:{Math.max(2, Math.min(100, percentShown))}%"></i></div>
      {#if tele}<span class="tele mono">{tele}</span>{/if}
    </div>
  {:else}
    <!-- Stage 4C：空闲态压成单行摘要（管线说明进 title）；卡片仍保持 64px 定高契约。 -->
    <div class="status-line" title={plan?.pipeline_hint ?? ''}>
      <span class="status-k">输出规格</span>
      <span class="status-v mono">{specLabel || '正在估算输出…'}</span>
      <span class="status-spacer"></span>
      {#if warnCount}
        <!-- 警告合并成一颗按钮，浮层走 portal（祖先 overflow:hidden 裁不到） -->
        <PopoverControl bind:open={warnOpen} align="right" width={320} ariaLabel="导出提示">
          {#snippet trigger({ toggle })}
            <button type="button" class="warn-chip" aria-expanded={warnOpen} onclick={toggle}>
              <Icon name="warn" size={11} />
              <span>{warnCount} 条提示</span>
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
      <span class="status-k">预计</span>
      <span class="status-v mono">{estimateLabel}</span>
    </div>
  {/if}
</div>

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
  /* 行 1 的目标文件名：占剩余空间、超长省略（`title` 给全文），绝不折行。 */
  .run-name {
    flex: 0 1 auto;
    max-width: 46%;
    color: var(--ink-2);
  }
  /* 小数百分比与剩余时间：等宽数字，跳动时不推挤相邻元素。 */
  .pct {
    flex: 0 0 auto;
    font-size: var(--fs-sm);
    font-weight: 600;
    color: var(--ink);
    font-variant-numeric: tabular-nums;
  }
  .paused {
    flex: 0 0 auto;
    color: var(--warn);
    font-weight: 600;
  }
  /* 行 2 遥测串：先省略体积/时长，保住 fps · 均帧 · 倍速。 */
  .tele {
    flex: 0 1 auto;
    min-width: 0;
    max-width: 58%;
    overflow: hidden;
    text-overflow: ellipsis;
    font-size: var(--fs-label);
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
  .run-bar {
    flex: 1 1 auto;
    min-width: 96px;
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
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    height: 24px;
    padding: 0 var(--sp-2);
    border: 0;
    border-radius: var(--rad-control);
    background: var(--warn-soft);
    color: var(--warn);
    font: inherit;
    font-size: var(--fs-label);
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
    grid-template-columns: 34px minmax(0, 1fr) auto 24px;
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
    font-size: var(--fs-label);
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
    font-size: var(--fs-label);
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
  .locate {
    appearance: none;
    border: 0;
    background: transparent;
    color: var(--accent);
    width: 24px;
    height: 24px;
    padding: 0;
    border-radius: var(--rad-control);
    display: inline-flex;
    align-items: center;
    justify-content: center;
    cursor: default;
  }
</style>
