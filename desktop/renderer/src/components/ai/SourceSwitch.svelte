<script lang="ts">
  import { MacButton, SegmentedControl } from '../ui';

  let {
    source,
    hasB,
    aCount,
    bCount,
    bLabel = '第二版',
    dualLabel = '双源',
    onchange,
    onimport,
  }: {
    source: 'single' | 'dual';
    hasB: boolean;
    aCount: number;
    bCount: number;
    bLabel?: string;
    dualLabel?: string;
    onchange: (next: 'single' | 'dual') => void;
    onimport?: () => void;
  } = $props();

  const options = $derived([
    { value: 'single', label: '单源', title: '只吃核对台当前版本' },
    {
      value: 'dual',
      label: dualLabel,
      disabled: !hasB,
      title: hasB ? `同时参考 B（${bLabel}，${bCount} 条）` : '还没有第二版字幕：可转写或导入一份',
    },
  ]);

  const countsTitle = $derived(
    hasB
      ? `A 核对台 ${aCount} 条 · B ${bLabel} ${bCount} 条`
      : `A 核对台 ${aCount} 条；还没有第二版字幕`,
  );
</script>

<div class="aiw-source">
  <SegmentedControl
    size="sm"
    {options}
    value={source}
    ariaLabel="底稿来源"
    onchange={(next) => onchange(next as 'single' | 'dual')}
  />
  <span class="aiw-count" title={countsTitle}>
    <b>A</b>&nbsp;{aCount}
    {#if hasB}
      <span class="aiw-count-sep">·</span>
      <b>B</b>&nbsp;{bCount}
    {/if}
  </span>
  {#if !hasB && onimport}
    <MacButton
      variant="ghost"
      size="sm"
      onclick={onimport}
      title="导入一份已经做好的 SRT / VTT 作为第二版"
    >
      导入 B
    </MacButton>
  {/if}
</div>
