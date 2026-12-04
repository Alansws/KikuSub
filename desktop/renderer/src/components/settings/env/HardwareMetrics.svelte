<script lang="ts">
  /**
   * 运行环境：硬件加速 / Python / ffmpeg（InsetGroup + 等宽截断 + 一键复制）。
   */
  import Icon from '../../Icon.svelte';
  import { InsetGroup, InsetRow, MacButton } from '../../ui';
  import { toast } from '../../../lib/store.svelte';
  import { diagnostics } from '../../../lib/settings/diagnostics.svelte';
  import {
    chipLabel,
    ffmpegVersion,
    hardware,
    memoryText,
  } from '../../../lib/settings/hardware.svelte';

  const runtime = $derived(diagnostics.data?.runtime ?? null);
  const ffmpeg = $derived(diagnostics.data?.ffmpeg ?? null);
  const device = $derived((runtime?.device ?? '').toLowerCase());
  const isMps = $derived(device === 'mps');
  const chip = $derived(chipLabel(hardware.info, runtime?.machine ?? ''));
  const memory = $derived(memoryText(hardware.info?.totalMemBytes ?? 0));

  let copied = $state(false);
  let copyTimer: ReturnType<typeof setTimeout> | null = null;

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
    <span class="metric-pill" class:ok={isMps}>
      <span class="dot-sm" class:ok={isMps}></span>
      {isMps ? 'MPS' : (runtime?.device ?? '—')}
    </span>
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
    {#if ffmpeg?.ok && ffmpeg.path}
      <span class="set-path ffmpeg-path" title={ffmpeg.path}>{ffmpeg.path}</span>
      <MacButton
        variant="ghost"
        size="sm"
        onclick={copyFfmpegPath}
        title="复制 ffmpeg 路径"
        ariaLabel="复制 ffmpeg 路径"
      >
        <Icon name={copied ? 'check' : 'copy'} size={11} />
        {copied ? '已复制' : '复制'}
      </MacButton>
    {:else}
      <span class="metric-pill warn">未找到</span>
    {/if}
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
  .ffmpeg-path {
    max-width: 240px;
    text-align: right;
  }
</style>
