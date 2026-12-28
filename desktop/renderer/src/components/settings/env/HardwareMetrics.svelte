<script lang="ts">
  /**
   * 运行环境：硬件加速 / Python / ffmpeg（InsetGroup + 等宽截断 + 一键复制）。
   */
  import Icon from '../../Icon.svelte';
  import { InsetGroup, InsetRow, MacButton, PathDisplay } from '../../ui';
  import { reveal } from '../../../lib/settings/paths.svelte';
  import { toast } from '../../../lib/store.svelte';
  import { diagnostics, loadDiagnostics } from '../../../lib/settings/diagnostics.svelte';
  import { deviceChipLabel, deviceState } from '../../../lib/settings/deviceState';
  import {
    chipLabel,
    ffmpegVersion,
    hardware,
    memoryText,
  } from '../../../lib/settings/hardware.svelte';
  import {
    formatMb,
    memoryState,
    memorySummary,
    refreshMemory,
    releaseMemory,
    warmupKernel,
  } from '../../../lib/settings/memory.svelte';
  import { onMount } from 'svelte';

  const runtime = $derived(diagnostics.data?.runtime ?? null);
  const ffmpeg = $derived(diagnostics.data?.ffmpeg ?? null);
  // 三态判定在 `lib/settings/deviceState.ts`：`unknown` **不等于**「没有硬件加速」。
  const devState = $derived(deviceState(runtime?.device));
  const isMps = $derived(devState === 'mps');
  const deviceUnknown = $derived(devState === 'unknown');
  const chip = $derived(chipLabel(hardware.info, runtime?.machine ?? ''));
  const memory = $derived(memoryText(hardware.info?.totalMemBytes ?? 0));
  const memSummary = $derived(memorySummary(memoryState.data));
  const idleNote = $derived.by(() => {
    const idle = memoryState.data?.idle;
    if (!idle) return '空闲超时后自动卸载';
    const llmLabel =
      !idle.local_llm_auto_unload || idle.local_llm_seconds <= 0
        ? '已关闭'
        : `${idle.local_llm_seconds}s`;
    return `空闲卸载：ASR ${idle.asr_seconds}s · TTS ${idle.tts_seconds}s · 本机模型 ${llmLabel}`;
  });

  let copied = $state(false);
  let copyTimer: ReturnType<typeof setTimeout> | null = null;

  let probing = $state(false);

  onMount(() => {
    void refreshMemory();
  });

  /** 「待检测」时的自愈入口：预热内核 → 让父级重拉诊断，拿到精确 device。 */
  async function probeAccel() {
    if (probing) return;
    probing = true;
    try {
      await warmupKernel();
      await loadDiagnostics(120);
      await refreshMemory();
    } finally {
      probing = false;
    }
  }

  async function releaseAll() {
    const result = await releaseMemory();
    if (!result) {
      toast(memoryState.error || '释放失败', 'warn');
      return;
    }
    toast(
      result.freed_mb > 0
        ? `已释放 ${formatMb(result.freed_mb)}（${formatMb(result.rss_before_mb)} → ${formatMb(result.rss_after_mb)}）`
        : `没有可释放的模型（sidecar ${formatMb(result.rss_after_mb)}）`,
      'info',
    );
  }

  async function copyFfmpegPath() {
    const p = ffmpeg?.path;
    if (!p) return;
    try {
      const ok = await window.kikusub.writeClipboard(p);
      if (ok) {
        copied = true;
        if (copyTimer) clearTimeout(copyTimer);
        copyTimer = setTimeout(() => (copied = false), 1600);
        toast('已复制 ffmpeg 路径', 'info');
      } else {
        toast('复制失败', 'warn');
      }
    } catch (err) {
      toast((err as Error).message, 'error');
    }
  }
</script>

<InsetGroup>
  <InsetRow
    label="硬件加速"
    sublabel={`${chip}${memory ? ` · ${memory}` : ''}${runtime?.machine ? ` · ${runtime.machine}` : ''}`}
  >
    {#if deviceUnknown}
      <MacButton variant="ghost" size="sm" onclick={probeAccel} disabled={probing} title="预热推理内核以拿到精确的加速状态">
        <Icon name="gauge" size={11} />
        {probing ? '检测中…' : '检测加速'}
      </MacButton>
    {:else}
      <span class="metric-pill" class:ok={isMps}>
        <span class="dot-sm" class:ok={isMps}></span>
        {deviceChipLabel(runtime?.device)}
      </span>
    {/if}
  </InsetRow>

  <InsetRow
    label="内存与模型"
    sublabel={memoryState.error ? `读取失败：${memoryState.error}` : memSummary}
  >
    <MacButton
      variant="ghost"
      size="sm"
      onclick={releaseAll}
      disabled={memoryState.releasing}
      title={`${idleNote}；点击立即释放空闲模型`}
      ariaLabel="释放模型内存"
    >
      <Icon name="gauge" size={11} />
      {memoryState.releasing ? '释放中…' : '释放模型内存'}
    </MacButton>
  </InsetRow>

  <InsetRow
    label="Python"
    sublabel={`${runtime?.frozen ? '打包运行' : '源码模式'} · v${runtime?.version ?? '—'}`}
  >
    <span class="metric-val">{runtime?.python ?? '—'}</span>
  </InsetRow>

  <InsetRow
    label="ffmpeg"
    sublabel={ffmpeg?.ok ? `版本 ${ffmpegVersion(ffmpeg.version)}` : '导入会失败：请先安装 ffmpeg'}
  >
    {#if !(ffmpeg?.ok && ffmpeg.path)}
      <span class="metric-pill warn">未找到</span>
    {/if}
    {#snippet below()}
      {#if ffmpeg?.ok && ffmpeg.path}
        <PathDisplay
          path={ffmpeg.path}
          kind="file"
          variant="well"
          copyable
          onOpen={() => reveal(ffmpeg.path)}
        />
      {/if}
    {/snippet}
  </InsetRow>
</InsetGroup>

<style>
  .metric-val {
    font-size: var(--fs-ui);
    font-weight: 550;
    color: var(--ink);
    font-variant-numeric: tabular-nums;
  }
  .metric-pill {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    height: 22px;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-control);
    background: var(--fill);
    color: var(--ink-2);
    font-size: 12px;
    font-weight: 550;
    font-variant-numeric: tabular-nums;
  }
  .metric-pill.ok {
    background: var(--success-soft);
    color: var(--success);
  }
  .metric-pill.warn {
    background: var(--warn-soft);
    color: var(--warn);
  }
  .dot-sm {
    width: 6px;
    height: 6px;
    border-radius: 50%;
    background: var(--warn);
  }
  .dot-sm.ok {
    background: var(--success);
  }
</style>
