<script lang="ts">
  import { InsetGroup, InsetRow } from '../ui';
  import { app } from '../../lib/store.svelte';

  let {
    estimatedRamGb = 0,
    ramWarn = '',
    engineInstalled = true,
    engineApproxLabel = '',
  }: {
    estimatedRamGb?: number;
    ramWarn?: string;
    engineInstalled?: boolean;
    engineApproxLabel?: string;
  } = $props();

  const deviceLabel = $derived.by(() => {
    const dev = (app.config?.device || '').toLowerCase();
    if (dev.includes('mps')) return 'MPS 加速';
    if (dev.includes('cuda')) return 'CUDA 加速';
    if (dev === 'cpu') return 'CPU';
    return app.config?.device || '检测中';
  });

  const totalRam = $derived(app.config?.total_ram_gb ?? 0);
  const ramValue = $derived.by(() => {
    if (estimatedRamGb > 0 && totalRam > 0) {
      return `~${estimatedRamGb.toFixed(1)} GB / ${totalRam} GB`;
    }
    if (estimatedRamGb > 0) return `~${estimatedRamGb.toFixed(1)} GB`;
    if (totalRam > 0) return `${totalRam} GB`;
    return '—';
  });
</script>

<InsetGroup title="运行就绪">
  <InsetRow label="推理设备" compact nowrap>
    <span class="ready-val">{deviceLabel}</span>
  </InsetRow>
  <InsetRow label="预计内存" compact nowrap>
    <span class="ready-val mono" class:warn={Boolean(ramWarn)}>{ramValue}</span>
  </InsetRow>
  {#if ramWarn}
    <p class="ready-note warn">{ramWarn}</p>
  {/if}
  {#if !engineInstalled && engineApproxLabel}
    <p class="ready-note">首次转写将自动下载 {engineApproxLabel}</p>
  {/if}
</InsetGroup>

<style>
  .ready-val {
    font-size: var(--fs-sm);
    font-weight: 500;
    color: var(--ink-2);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }
  .ready-val.mono {
    font-family: var(--font-mono);
  }
  .ready-val.warn {
    color: var(--warn);
    font-weight: 600;
  }
  .ready-note {
    margin: 0;
    padding: 0 var(--sp-4) var(--sp-2);
    font-size: var(--fs-label);
    line-height: 1.45;
    color: var(--ink-3);
  }
  .ready-note.warn {
    color: var(--warn);
  }
</style>
