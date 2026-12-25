<script lang="ts">
  /**
   * 双本地克隆引擎模型卡（ZONOS3-Mini 极速 + OmniVoice 高保真）：
   * 适配 640px 居中 InsetGroup 流，独立支持下载 / 校验 / 打开目录 / 卸载 / 设为默认。
   */
  import Icon from '../../Icon.svelte';
  import { Badge, InfoTooltip, InsetGroup, MacButton } from '../../ui';
  import ProgressBar from '../../ProgressBar.svelte';
  import { tts } from '../../../lib/store.svelte';
  import { cloneEngineInfo, type CloneEngineKey } from '../../../lib/ttsStore.svelte';
  import {
    onDownloadTts,
    onTtsCloneEngine,
    onUninstallTts,
    ttsBarState,
    ttsEngineUi,
    ttsPercent,
    ttsProgressVisible,
    ttsRightText,
    ttsStageLine,
  } from '../../../lib/settings/ttsPrefs.svelte';

  let { onOpenDir }: { onOpenDir: (dir: string) => void } = $props();

  interface EngineCardMeta {
    key: CloneEngineKey;
    title: string;
    icon: string;
    tagline: string;
    fallbackSize: string;
    tooltip: string;
    missingPkgHint: string;
  }

  const CARDS: readonly EngineCardMeta[] = [
    {
      key: 'zonos3',
      title: 'ZONOS3-Mini · 极速',
      icon: 'bolt',
      tagline: '~1 秒/句 · MLX · 逐句快速试听',
      fallbackSize: '约 1.1 GB',
      tooltip: '独立轻量进程按需启动，空闲 5 分钟或切换引擎立即关闭归零内存',
      missingPkgHint: '仅支持 Apple Silicon Mac 且需内置 MLX 运行时',
    },
    {
      key: 'omnivoice',
      title: 'OmniVoice · 高保真',
      icon: 'sparkle',
      tagline: '~7–8 秒/句 · MPS · 音色更自然',
      fallbackSize: '约 3.3 GB',
      tooltip: '首次合成加载权重，空闲 5 分钟或开始转写/导出时自动卸载',
      missingPkgHint: '当前构建缺少 omnivoice 依赖，只能使用其他引擎或系统语音',
    },
  ];
</script>

<div class="clone-stack">
  {#each CARDS as card (card.key)}
    {@const info = cloneEngineInfo(card.key)}
    {@const slot = ttsEngineUi[card.key]}
    {@const installed = Boolean(info?.installed)}
    {@const packageReady = Boolean(info?.package_installed)}
    {@const running = (tts.downloads[card.key] ?? info?.download)?.status === 'running'}
    {@const isDefault = tts.cloneEngine === card.key}
    {@const showProgress = ttsProgressVisible(card.key)}
    <InsetGroup>
      <div class="feature-top">
        <div class="feature-id">
          <span class="feature-glyph" class:fast={card.key === 'zonos3'}>
            <Icon name={card.icon} size={15} />
          </span>
          <div class="feature-copy">
            <div class="feature-name">
              <span class="state-dot" class:ready={installed}></span>
              <span>{card.title}</span>
              {#if isDefault}
                <Badge tone="info">默认</Badge>
              {/if}
              <InfoTooltip
                text={packageReady ? card.tooltip : card.missingPkgHint}
                placement="right"
                label={`${card.title}说明`}
              />
            </div>
            <div class="feature-purpose">
              {card.tagline}
              <span class="feature-size">{info?.approx_label ?? card.fallbackSize}</span>
            </div>
          </div>
        </div>

        <div class="feature-act">
          <div class="feature-buttons">
            {#if installed}
              {#if !isDefault}
                <MacButton
                  variant="ghost"
                  size="sm"
                  onclick={() => onTtsCloneEngine(card.key)}
                  title={`把 ${card.title} 设为默认克隆引擎`}
                >
                  设为默认
                </MacButton>
              {/if}
              <MacButton
                variant="secondary"
                size="sm"
                onclick={() => onOpenDir(info?.model_dir ?? '')}
                disabled={!info?.model_dir}
              >
                <Icon name="folder" size={11} />目录
              </MacButton>
              <MacButton
                variant="secondary"
                size="sm"
                onclick={() => void onDownloadTts(card.key)}
                disabled={running || slot.checking || slot.uninstalling}
                title="只读校验权重文件，缺失时询问补齐"
              >
                {slot.checking ? '校验中…' : '校验'}
              </MacButton>
              <MacButton
                variant="ghost"
                size="sm"
                class="uninstall-btn"
                onclick={() => void onUninstallTts(card.key)}
                disabled={running || slot.checking || slot.uninstalling}
                title="卸载本地权重释放磁盘空间（音色库保留）"
              >
                {slot.uninstalling ? '卸载中…' : '卸载'}
              </MacButton>
            {:else}
              <MacButton
                variant="secondary"
                size="sm"
                onclick={() => void onDownloadTts(card.key)}
                disabled={running || !packageReady}
                title={packageReady ? `下载 ${card.title} 权重` : card.missingPkgHint}
              >
                <Icon name="export" size={11} />
                {running ? '下载中…' : packageReady ? '下载模型' : '不可用'}
              </MacButton>
            {/if}
          </div>
        </div>
      </div>

      {#if showProgress}
        <div class="feature-progress">
          <div class="progress-line">
            <span class="progress-stage">{ttsStageLine(card.key)}</span>
            <b>{ttsRightText(card.key)}</b>
          </div>
          <ProgressBar
            percent={ttsPercent(card.key)}
            state={ttsBarState(card.key)}
            label={`${card.title} 校验与下载进度`}
          />
        </div>
      {/if}
    </InsetGroup>
  {/each}

  <div class="feature-flow" aria-label="使用步骤">
    <span class="step"><span class="step-n">1</span>切 <b>3–10s</b> 干声</span>
    <span class="step-arrow" aria-hidden="true">→</span>
    <span class="step"><span class="step-n">2</span>建共用音色</span>
    <span class="step-arrow" aria-hidden="true">→</span>
    <span class="step"><span class="step-n">3</span>极速 / 高保真随时切换朗读</span>
  </div>
</div>

<style>
  .clone-stack {
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
  }
  .feature-top {
    display: flex;
    align-items: center;
    justify-content: space-between;
    flex-wrap: wrap;
    gap: var(--sp-3);
    padding: var(--sp-3) var(--sp-4);
  }
  .feature-id {
    display: flex;
    align-items: center;
    gap: var(--sp-3);
    min-width: 0;
    flex: 1 1 240px;
  }
  .feature-glyph {
    width: 32px;
    height: 32px;
    flex: 0 0 32px;
    border-radius: var(--rad-control);
    background: var(--accent-soft);
    color: var(--accent-text);
    display: grid;
    place-items: center;
  }
  .feature-copy {
    min-width: 0;
  }
  .feature-name {
    display: flex;
    align-items: center;
    gap: 6px;
    font-size: var(--fs-heading);
    font-weight: 600;
    line-height: var(--lh-heading);
    color: var(--ink);
  }
  .feature-purpose {
    margin-top: 2px;
    font-size: var(--fs-sm);
    color: var(--ink-3);
  }
  .feature-size {
    margin-left: var(--sp-2);
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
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
  .feature-act {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: var(--sp-2);
    margin-left: auto;
  }
  .feature-buttons {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 6px;
  }
  .feature-buttons :global(.uninstall-btn) {
    color: var(--ink-3);
  }
  .feature-buttons :global(.uninstall-btn:hover:not(:disabled)) {
    color: var(--danger);
    background: var(--danger-soft);
  }

  .feature-flow {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    flex-wrap: wrap;
    padding: 0 var(--sp-2);
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .step {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    white-space: nowrap;
  }
  .step b {
    color: var(--ink-2);
    font-weight: 600;
    font-variant-numeric: tabular-nums;
  }
  .step-n {
    width: 14px;
    height: 14px;
    border-radius: 50%;
    border: 1px solid var(--ink-3);
    display: grid;
    place-items: center;
    font-size: var(--fs-label);
    line-height: 1;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
  .step-arrow {
    color: var(--ink-3);
    flex: 0 0 auto;
  }
  .feature-progress {
    padding: var(--sp-2) var(--sp-4) var(--sp-3);
    border-top: 0.5px solid var(--line-2);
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
