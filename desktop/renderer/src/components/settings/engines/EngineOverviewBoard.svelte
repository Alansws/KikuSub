<script lang="ts">
  /**
   * 「引擎与模型」页顶部的本机总览看板（640px InsetGroup 质感）。
   */
  import Icon from '../../Icon.svelte';
  import { InsetGroup, MacButton } from '../../ui';
  import StorageMeter from './StorageMeter.svelte';
  import type { EngineInfo, SettingsPayload } from '../../../lib/api';
  import type { UsageSummary } from '../../../lib/settings/engineMetrics';
  import { chipLabel, ffmpegVersion, hardware, memoryText } from '../../../lib/settings/hardware.svelte';
  import { warmupKernel } from '../../../lib/settings/memory.svelte';
  import { deviceChipHint, deviceChipLabel, deviceHeadline, deviceState } from '../../../lib/settings/deviceState';

  let {
    engines,
    usage,
    runtime,
    ffmpeg,
    modelsDir,
    busy = false,
    onSetup,
    onRefresh,
    onOpenModels,
  }: {
    engines: EngineInfo[];
    usage: UsageSummary;
    runtime: SettingsPayload['runtime'] | null;
    ffmpeg: SettingsPayload['ffmpeg'] | null;
    modelsDir: string;
    busy?: boolean;
    onSetup: () => void;
    onRefresh: () => void;
    onOpenModels: () => void;
  } = $props();

  const installedCount = $derived(engines.filter((engine) => engine.installed).length);
  const enabledCount = $derived(engines.filter((engine) => engine.enabled).length);
  const chip = $derived(chipLabel(hardware.info, runtime?.machine ?? ''));
  const arch = $derived(runtime?.machine ?? '');
  const memory = $derived(memoryText(hardware.info?.totalMemBytes ?? 0));
  // 三态判定在 `lib/settings/deviceState.ts`：`unknown`（未预热 / 旧后端）必须显示
  // 中性文案 + 自愈入口，**不能**说成「无加速」（2026-12-12 现场误判过一次）。
  const devState = $derived(deviceState(runtime?.device));
  const isMps = $derived(devState === 'mps');
  const deviceUnknown = $derived(devState === 'unknown');
  let probing = $state(false);

  async function probeAccel() {
    if (probing) return;
    probing = true;
    try {
      await warmupKernel();
      onRefresh();
    } finally {
      probing = false;
    }
  }

  function shortPath(value: string): string {
    if (!value) return '—';
    const parts = value.split('/').filter(Boolean);
    return parts.length <= 2 ? value : `…/${parts.slice(-2).join('/')}`;
  }
</script>

<InsetGroup>
  <div class="hero-top">
    <div class="hero-id">
      <div class="hero-eyebrow">
        <span class="eyebrow-dot" class:ok={isMps}></span>
        {deviceHeadline(runtime?.device)}
      </div>
      <div class="hero-device">
        <b>{chip}</b>
        <span>{arch}{isMps ? ' · MPS 加速' : ''}</span>
      </div>
      <div class="hero-chips">
        {#if deviceUnknown}
          <button
            type="button"
            class="chip chip-btn"
            onclick={probeAccel}
            disabled={probing}
            title="预热推理内核，拿到精确的加速状态（首次转写也会快一步）"
          >
            <b>{probing ? '检测中…' : deviceChipLabel(runtime?.device)}</b>
            {probing ? '' : deviceChipHint(runtime?.device)}
          </button>
        {:else}
          <span class="chip" class:ok={isMps} class:warn={!isMps}>
            <b>{deviceChipLabel(runtime?.device)}</b>
            {deviceChipHint(runtime?.device)}
          </span>
        {/if}
        {#if memory}
          <span class="chip"><b>{memory}</b> 内存</span>
        {/if}
        {#if runtime?.python}
          <span class="chip">Python <b>{runtime.python}</b></span>
        {/if}
        {#if ffmpeg?.ok}
          <span class="chip">ffmpeg <b>{ffmpegVersion(ffmpeg.version)}</b></span>
        {:else}
          <span class="chip warn">ffmpeg 未找到</span>
        {/if}
        {#if runtime?.version}
          <span class="chip">v{runtime.version}</span>
        {/if}
      </div>
    </div>

    <div class="hero-stats">
      <div class="stat">
        <span class="stat-k">已就绪</span>
        <span class="stat-v">{installedCount} / {engines.length}</span>
      </div>
      <div class="stat">
        <span class="stat-k">已启用</span>
        <span class="stat-v">{enabledCount} 个</span>
      </div>
      <div class="stat">
        <span class="stat-k">模型目录</span>
        <span class="stat-v mono" title={modelsDir}>{shortPath(modelsDir)}</span>
      </div>
    </div>
  </div>

  <div class="hero-meter">
    <StorageMeter {usage} />
  </div>

  <div class="hero-foot">
    <MacButton variant="primary" size="sm" onclick={onSetup}>
      <Icon name="export" size={11} />运行首次配置
    </MacButton>
    <MacButton variant="secondary" size="sm" onclick={onRefresh} disabled={busy}>
      <Icon name="refresh" size={11} />{busy ? '检测中…' : '重新检测'}
    </MacButton>
    <MacButton variant="ghost" size="sm" onclick={onOpenModels} disabled={!modelsDir}>
      <Icon name="folder" size={11} />打开模型根目录
    </MacButton>
    <span class="foot-note">本地处理，不上传</span>
  </div>
</InsetGroup>

<style>
  .hero-top {
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
    padding: var(--sp-4);
  }
  .hero-id {
    min-width: 0;
  }
  .hero-eyebrow {
    display: flex;
    align-items: center;
    gap: 6px;
    font-size: 11px;
    font-weight: 600;
    letter-spacing: 0.04em;
    color: var(--ink-3);
  }
  .eyebrow-dot {
    width: 6px;
    height: 6px;
    border-radius: 50%;
    background: var(--warn);
  }
  .eyebrow-dot.ok {
    background: var(--success);
  }
  .hero-device {
    display: flex;
    align-items: baseline;
    gap: var(--sp-2);
    margin-top: var(--sp-1);
    min-width: 0;
    flex-wrap: wrap;
  }
  .hero-device b {
    font-size: var(--fs-display);
    line-height: var(--lh-display);
    font-weight: 650;
    letter-spacing: -0.02em;
    color: var(--ink);
  }
  .hero-device span {
    font-size: var(--fs-ui);
    color: var(--ink-2);
  }
  .hero-chips {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    margin-top: var(--sp-2);
  }
  /* 三态里的「待检测」是可点的：点一下预热内核拿精确值，所以外观仍像 chip。 */
  .chip-btn {
    border: 0;
    font: inherit;
    font-size: 12px;
    cursor: pointer;
    background: var(--fill-2, var(--fill));
  }
  .chip-btn:hover:not(:disabled) {
    background: var(--fill-3, var(--fill));
  }
  .chip-btn:disabled {
    cursor: progress;
    opacity: 0.7;
  }
  .hero-stats {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: var(--sp-3);
    padding-top: var(--sp-2);
    border-top: 0.5px solid var(--line-2);
  }
  .stat {
    display: flex;
    flex-direction: column;
    gap: 2px;
    min-width: 0;
  }
  .stat-k {
    font-size: 11px;
    color: var(--ink-3);
  }
  .stat-v {
    font-size: var(--fs-ui);
    font-weight: 500;
    color: var(--ink);
    font-variant-numeric: tabular-nums;
  }
  .stat-v.mono {
    font-family: var(--font-mono);
    font-size: 12px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .hero-meter {
    padding: var(--sp-3) var(--sp-4);
    border-top: 0.5px solid var(--line-2);
  }
  .hero-foot {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: var(--sp-2);
    padding: var(--sp-3) var(--sp-4);
    border-top: 0.5px solid var(--line-2);
  }
  .foot-note {
    margin-left: auto;
    font-size: 11px;
    color: var(--ink-3);
    white-space: nowrap;
  }
</style>
