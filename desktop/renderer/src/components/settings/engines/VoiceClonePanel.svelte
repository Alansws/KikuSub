<script lang="ts">
  /**
   * 音色克隆（OmniVoice）：适配 640px 居中 InsetGroup 流。
   */
  import Icon from '../../Icon.svelte';
  import { InfoTooltip, InsetGroup, MacButton } from '../../ui';
  import ProgressBar from '../../ProgressBar.svelte';
  import { tts } from '../../../lib/store.svelte';
  import {
    onDownloadTts,
    ttsBarState,
    ttsPercent,
    ttsPrefs,
    ttsProgressVisible,
    ttsRightText,
    ttsStageLine,
  } from '../../../lib/settings/ttsPrefs.svelte';

  let { onOpenDir }: { onOpenDir: () => void } = $props();

  const installed = $derived(Boolean(tts.engine?.installed));
  const packageReady = $derived(Boolean(tts.engine?.package_installed));
  const running = $derived(tts.download?.status === 'running');
  const percent = $derived(ttsPercent());
  const barState = $derived(ttsBarState());
  const rightText = $derived(ttsRightText());
  const stageLine = $derived(ttsStageLine());
  const showProgress = $derived(ttsProgressVisible());
  const hintText = $derived(
    tts.engine && !tts.engine.package_installed
      ? '当前构建缺少 omnivoice 依赖，只能使用系统语音'
      : '首次合成才加载权重，空闲 5 分钟卸载',
  );
</script>

<InsetGroup>
  <div class="feature-top">
    <div class="feature-id">
      <span class="feature-glyph"><Icon name="mic" size={16} /></span>
      <div class="feature-copy">
        <div class="feature-name">
          <span class="state-dot" class:ready={installed}></span>
          <span>OmniVoice</span>
          <InfoTooltip text={hintText} placement="right" label="音色克隆说明" />
        </div>
        <div class="feature-purpose">零样本克隆 · 可选</div>
      </div>
    </div>

    <div class="feature-act">
      <span class="status-chip" class:ok={installed}>
        {installed ? '已安装' : (tts.engine?.approx_label ?? '约 3.3 GB')}
      </span>
      <div class="feature-buttons">
        {#if installed}
          <MacButton variant="secondary" size="sm" onclick={onOpenDir}>
            <Icon name="folder" size={11} />打开模型目录
          </MacButton>
          <MacButton variant="ghost" size="sm" onclick={onDownloadTts} disabled={running || ttsPrefs.checking}>
            {ttsPrefs.checking ? '校验中…' : '校验 / 补齐'}
          </MacButton>
        {:else}
          <MacButton variant="primary" size="sm" onclick={onDownloadTts} disabled={running || !packageReady}>
            <Icon name="export" size={11} />
            {packageReady ? '下载模型' : '依赖缺失'}
          </MacButton>
        {/if}
      </div>
    </div>
  </div>

  <div class="feature-flow" aria-label="使用步骤">
    <span class="step"><span class="step-n">1</span>切 <b>3–10s</b> 音频</span>
    <span class="step-arrow"><Icon name="chevron-right" size={11} /></span>
    <span class="step"><span class="step-n">2</span>克隆声线</span>
    <span class="step-arrow"><Icon name="chevron-right" size={11} /></span>
    <span class="step"><span class="step-n">3</span>朗读日文</span>
  </div>

  {#if showProgress}
    <div class="feature-progress">
      <div class="progress-line">
        <span class="progress-stage">{stageLine}</span>
        <b>{rightText}</b>
      </div>
      <ProgressBar {percent} state={barState} label="OmniVoice 校验与下载进度" />
    </div>
  {/if}
</InsetGroup>

<style>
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
    font-size: 12px;
    color: var(--ink-3);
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
  .status-chip {
    display: inline-flex;
    align-items: center;
    height: 22px;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-control);
    background: var(--warn-soft);
    color: var(--warn);
    font-size: var(--fs-label);
    white-space: nowrap;
  }
  .status-chip.ok {
    background: var(--success-soft);
    color: var(--success);
  }
  .feature-buttons {
    display: flex;
    align-items: center;
    gap: 6px;
  }
  .feature-flow {
    display: flex;
    align-items: center;
    gap: 6px;
    flex-wrap: wrap;
    padding: var(--sp-2) var(--sp-4) var(--sp-3);
    border-top: 0.5px solid var(--line-2);
  }
  .step {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    height: 24px;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-control);
    background: var(--well);
    color: var(--ink-2);
    font-size: var(--fs-label);
    white-space: nowrap;
  }
  .step b {
    color: var(--ink);
    font-weight: 600;
  }
  .step-n {
    width: 14px;
    height: 14px;
    border-radius: 50%;
    background: var(--raise);
    box-shadow: inset 0 0 0 1px var(--line);
    display: grid;
    place-items: center;
    font-size: 10px;
    color: var(--ink-2);
  }
  .step-arrow {
    color: var(--ink-3);
    display: grid;
    place-items: center;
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
