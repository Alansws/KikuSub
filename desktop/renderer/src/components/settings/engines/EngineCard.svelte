<script lang="ts">
  /**
   * 单张转写引擎卡：--surface 卡片 + 阴影，能力指标 + 底部操作区。
   */
  import Icon from '../../Icon.svelte';
  import { Badge, InfoTooltip, MacButton, ToggleSwitch } from '../../ui';
  import ProgressBar from '../../ProgressBar.svelte';
  import CapabilityMeter from './CapabilityMeter.svelte';
  import EngineDetails from './EngineDetails.svelte';
  import type { EngineInfo } from '../../../lib/api';
  import { engineHighlights, engineMetrics } from '../../../lib/settings/engineMetrics';
  import { formatBytes } from '../../../lib/time';

  let {
    engine,
    active = false,
    download = null,
    busy = false,
    onToggle,
    onDownload,
    onOpenDir,
    onReveal,
  }: {
    engine: EngineInfo;
    active?: boolean;
    download?: { percent: number; stage: string; status: 'running' | 'done' | 'error' } | null;
    busy?: boolean;
    onToggle: () => void;
    onDownload: () => void;
    onOpenDir: () => void;
    onReveal: () => void;
  } = $props();

  let open = $state(false);

  const metrics = $derived(engineMetrics(engine.key));
  const highlights = $derived(engineHighlights(engine.key));
  const downloading = $derived(download?.status === 'running');
  const failed = $derived(download?.status === 'error');
  const sizeText = $derived(
    engine.installed ? `已安装 ${formatBytes(engine.size_bytes)}` : `未下载 · ${engine.approx_label}`,
  );
  const primaryDisabled = $derived(busy || !engine.downloadable || downloading);
</script>

<article class="engine-card" class:inuse={active && engine.enabled} class:off={!engine.enabled}>
  <div class="card-body">
    <div class="card-top">
      <div class="card-id">
        <div class="card-name">
          <span class="state-dot" class:ready={engine.installed}></span>
          <span>{engine.label}</span>
          {#if engine.description}
            <InfoTooltip text={engine.description} placement="right" label={`${engine.label}说明`} />
          {/if}
        </div>
        <div class="card-purpose">{engine.purpose}</div>
        {#if engine.languages?.length}
          <div class="card-langs" aria-label="支持语种">
            {#each engine.languages as lang (lang)}
              <Badge tone="neutral">{lang}</Badge>
            {/each}
          </div>
        {/if}
      </div>
      <div class="card-badges">
        {#if active && engine.enabled}
          <Badge tone="info">在用</Badge>
        {/if}
        <ToggleSwitch
          checked={engine.enabled}
          label={`${engine.enabled ? '停用' : '启用'} ${engine.label}`}
          onclick={onToggle}
        />
      </div>
    </div>

    {#if metrics.length}
      <div class="caps">
        {#each metrics as metric (metric.key)}
          {#if metric.key === 'speed'}
            <CapabilityMeter
              label={metric.label}
              value={metric.value}
              bar={metric.bar}
              tone={metric.tone}
              detail={metric.detail}
            />
          {:else}
            <!-- 时间轴误差 / 内存是绝对量，不是「完成度」：用纯文本行，避免被读成进度条。 -->
            <div class="spec-row" title={metric.detail}>
              <span class="spec-k">{metric.label}</span>
              <span class="spec-v">{metric.value}</span>
            </div>
          {/if}
        {/each}
      </div>
    {:else if highlights.length}
      <div class="caps specs">
        {#each highlights as spec (spec.key)}
          <div class="spec-row">
            <span class="spec-k">{spec.label}</span>
            <span class="spec-v">{spec.value}</span>
          </div>
        {/each}
      </div>
    {/if}
  </div>

  {#if downloading}
    <div class="card-progress">
      <div class="progress-line">
        <span class="progress-stage">{download?.stage || '正在下载…'}</span>
        <b>{download?.percent ?? 0}%</b>
      </div>
      <ProgressBar percent={download?.percent ?? 0} state="running" label={`${engine.label} 下载进度`} />
    </div>
  {:else}
    <div class="card-foot">
      <span class="card-size" class:error={failed}>
        {#if failed}
          下载失败
        {:else}
          {sizeText}
        {/if}
      </span>
      <span class="foot-spacer"></span>
      <MacButton
        variant="ghost"
        size="sm"
        class="detail-btn"
        active={open}
        ariaExpanded={open}
        ariaControls={`eng-detail-${engine.key}`}        title={open ? '收起详情' : '展开详情（路径、HF 仓库、支持语种）'}
        onclick={() => (open = !open)}
      >
        详情
        <span class="chev" class:open><Icon name="chevron-down" size={11} /></span>
      </MacButton>
      {#if !engine.installed}
        <MacButton
          variant="secondary"
          size="sm"
          disabled={primaryDisabled}
          onclick={onDownload}
          title={engine.downloadable
            ? '下载缺失的模型权重（进度显示在卡内）'
            : '该引擎需要手动放置权重'}
        >
          <Icon name="export" size={11} />
          {engine.downloadable ? (failed ? '重试下载' : '下载模型') : '需手动安装'}
        </MacButton>
      {:else if failed}
        <MacButton variant="secondary" size="sm" disabled={primaryDisabled} onclick={onDownload}>
          <Icon name="refresh" size={11} />重试
        </MacButton>
      {/if}
    </div>
  {/if}

  <div id={`eng-detail-${engine.key}`}>
    <EngineDetails
      {engine}
      {open}
      {onOpenDir}
      {onReveal}
      onVerify={onDownload}
      verifying={downloading}
    />
  </div>
</article>

<style>
  .engine-card {
    position: relative;
    display: flex;
    flex-direction: column;
    border-radius: var(--rad-card);
    background: var(--surface);
    box-shadow: var(--shadow-card);
    overflow: visible;
    transition: box-shadow var(--dur) var(--ease);
  }
  .engine-card.inuse {
    box-shadow:
      inset 0 0 0 1px var(--accent-line),
      var(--shadow-card);
  }
  .engine-card.off {
    opacity: 0.88;
  }
  .card-body {
    display: flex;
    flex-direction: column;
    flex: 1;
    padding: var(--sp-3) var(--sp-4);
  }
  .card-top {
    display: flex;
    align-items: flex-start;
    gap: var(--sp-2);
  }
  .card-id {
    min-width: 0;
    flex: 1;
  }
  .card-name {
    display: flex;
    align-items: center;
    gap: 6px;
    font-size: var(--fs-heading);
    font-weight: 600;
    line-height: var(--lh-heading);
    color: var(--ink);
  }
  .card-purpose {
    margin-top: 2px;
    font-size: var(--fs-sm);
    line-height: var(--lh-sm);
    color: var(--ink-2);
  }
  .card-langs {
    display: flex;
    flex-wrap: wrap;
    gap: var(--sp-1);
    margin-top: var(--sp-2);
  }
  .state-dot {
    width: 6px;
    height: 6px;
    border-radius: 50%;
    background: var(--ink-3);
    flex: 0 0 6px;
  }
  .state-dot.ready {
    background: var(--success);
  }
  .card-badges {
    display: flex;
    align-items: center;
    gap: 6px;
    flex: 0 0 auto;
  }
  .caps {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    margin-top: var(--sp-3);
  }
  .specs {
    gap: 6px;
  }
  .spec-row {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: var(--sp-2);
    font-size: var(--fs-label);
    line-height: var(--lh-label);
  }
  .spec-k {
    color: var(--ink-3);
    white-space: nowrap;
  }
  .spec-v {
    color: var(--ink-2);
    text-align: right;
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }

  .card-foot {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    min-height: 40px;
    padding: var(--sp-2) var(--sp-4);
    border-top: 0.5px solid var(--line-2);
    margin-top: auto;
  }
  .card-size {
    font-size: var(--fs-label);
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }
  .card-size.error {
    color: var(--danger);
  }
  .foot-spacer {
    margin-left: auto;
  }
  /* 详情展开器：MacButton ghost + 现有 `.detail-btn` 钩子（布局脚本按它取元素）。 */
  .card-foot :global(.detail-btn) {
    font-size: var(--fs-label);
    color: var(--ink-2);
    gap: var(--sp-1);
  }
  .chev {
    display: grid;
    place-items: center;
    transition: transform var(--dur) var(--ease);
  }
  .chev.open {
    transform: rotate(180deg);
  }

  .card-progress {
    min-height: 40px;
    padding: var(--sp-2) var(--sp-4) var(--sp-3);
    border-top: 0.5px solid var(--line-2);
    margin-top: auto;
  }
  .progress-line {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: var(--sp-2);
    font-size: var(--fs-label);
    color: var(--ink-2);
    margin-bottom: var(--sp-1);
  }
  .progress-stage {
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .progress-line b {
    color: var(--ink);
    font-weight: 600;
    font-variant-numeric: tabular-nums;
  }
</style>
