<script lang="ts">
  /**
   * 可选 VAD 切分器权重卡（InsetGroup 风格）。
   */
  import Icon from '../../Icon.svelte';
  import { InfoTooltip, MacButton } from '../../ui';
  import ProgressBar from '../../ProgressBar.svelte';
  import type { VadAsset } from '../../../lib/api';
  import { formatBytes } from '../../../lib/time';

  let {
    asset,
    download = null,
    busy = false,
    onDownload,
    onOpenDir,
  }: {
    asset: VadAsset;
    download?: { percent: number; stage: string; status: 'running' | 'done' | 'error' | 'cancelled' } | null;
    busy?: boolean;
    onDownload: () => void;
    onOpenDir: () => void;
  } = $props();

  const downloading = $derived(download?.status === 'running');
  const failed = $derived(download?.status === 'error');
  const sizeText = $derived(
    asset.installed
      ? `已就绪 · ${formatBytes(asset.size_bytes)}`
      : `未下载 · 约 ${formatBytes(asset.approx_bytes)}`,
  );
</script>

<article class="vad-card" class:ready={asset.installed}>
  <div class="head">
    <div class="id">
      <div class="name">
        <span class="state-dot" class:ready={asset.installed}></span>
        <span>{asset.label}</span>
        {#if asset.description}
          <InfoTooltip text={asset.description} placement="right" label={`${asset.label}说明`} />
        {/if}
      </div>
    </div>
    <span class="badge" class:ready={asset.installed}>
      {asset.installed ? '已就绪' : '可选'}
    </span>
  </div>

  {#if downloading}
    <div class="progress-block">
      <div class="progress-line">
        <span class="stage">{download?.stage || '正在下载…'}</span>
        <span class="pct">{download?.percent ?? 0}%</span>
      </div>
      <ProgressBar percent={download?.percent ?? 0} state="running" label={`下载 ${asset.label}`} />
    </div>
  {:else}
    <div class="foot">
      <span class="size" class:error={failed}>{failed ? '下载失败' : sizeText}</span>
      <MacButton variant="ghost" size="sm" onclick={onOpenDir} title={asset.model_dir}>
        <Icon name="folder" size={11} />目录
      </MacButton>
      <span class="spacer"></span>
      {#if failed}
        <MacButton variant="secondary" size="sm" disabled={busy} onclick={onDownload}>
          <Icon name="refresh" size={11} />重试
        </MacButton>
      {:else if asset.installed}
        <span class="done-hint">转写时自动使用</span>
      {:else}
        <MacButton variant="secondary" size="sm" disabled={busy} onclick={onDownload}>
          <Icon name="tray" size={11} />下载
        </MacButton>
      {/if}
    </div>
  {/if}
</article>

<style>
  .vad-card {
    display: flex;
    flex-direction: column;
    border-radius: var(--rad-card);
    background: var(--surface);
    box-shadow: var(--shadow-card);
    overflow: visible;
  }
  .head {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding: var(--sp-3) var(--sp-4);
  }
  .id {
    min-width: 0;
    flex: 1;
  }
  .name {
    display: flex;
    align-items: center;
    gap: 6px;
    font-size: var(--fs-control);
    font-weight: 600;
    color: var(--ink);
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
  .badge {
    flex: 0 0 auto;
    padding: 2px 7px;
    border-radius: var(--rad-control);
    background: var(--fill);
    color: var(--ink-3);
    font-size: 11px;
  }
  .badge.ready {
    background: var(--success-soft);
    color: var(--success);
  }
  .foot {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    min-height: 40px;
    padding: var(--sp-2) var(--sp-4);
    border-top: 0.5px solid var(--line-2);
  }
  .size {
    font-size: var(--fs-label);
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
  .size.error {
    color: var(--danger);
  }
  .spacer {
    margin-left: auto;
  }
  .done-hint {
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .progress-block {
    min-height: 40px;
    padding: var(--sp-2) var(--sp-4) var(--sp-3);
    border-top: 0.5px solid var(--line-2);
  }
  .progress-line {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: var(--sp-2);
    margin-bottom: 6px;
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .stage {
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .pct {
    flex: 0 0 auto;
    font-variant-numeric: tabular-nums;
  }
</style>
