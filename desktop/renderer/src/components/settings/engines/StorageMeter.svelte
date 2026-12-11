<script lang="ts">
  /**
   * 「模型占用」分段条：日语 / 中文 / 音色克隆三类。
   *
   * 已知体积的两段按字节比宽；音色克隆现在拿不到字节数（侧车状态没有 size_bytes），
   * 所以它永远是一个斜纹占位段 + 图例里的「未安装 / 已安装（未计量）」——
   * 不给它编一个假体积，也不让它从条上消失。
   */
  import { formatBytes } from '../../../lib/time';
  import { segmentFlex, segmentLegend, type UsageSummary } from '../../../lib/settings/engineMetrics';

  let { usage }: { usage: UsageSummary } = $props();

  const flex = $derived(segmentFlex(usage));
  const ariaLabel = $derived(
    usage.segments
      .map((segment) => segmentLegend(segment, formatBytes))
      .join('，'),
  );
</script>

<div class="usage">
  <div class="usage-top">
    <span class="usage-k">模型占用</span>
    <span class="usage-v">{formatBytes(usage.totalBytes)}</span>
  </div>

  <div class="meter" role="img" aria-label={`模型占用：${ariaLabel}`}>
    {#each usage.segments as segment, index (segment.id)}
      <span
        class="meter-bar"
        class:known={segment.known}
        class:ja={segment.id === 'ja'}
        class:zh={segment.id === 'zh'}
        class:en={segment.id === 'en'}
        class:clone={segment.id === 'clone'}
        class:vacant={!segment.known || segment.bytes === 0}
        style={`flex:${flex[index]}`}
      ></span>
    {/each}
  </div>

  <div class="legend">
    {#each usage.segments as segment (segment.id)}
      <span class="legend-item" class:muted={!segment.known || segment.bytes === 0}>
        <i
          class="legend-swatch"
          class:ja={segment.id === 'ja'}
          class:zh={segment.id === 'zh'}
          class:en={segment.id === 'en'}
          class:clone={segment.id === 'clone'}
          class:none={!segment.known || segment.bytes === 0}
        ></i>
        {segmentLegend(segment, formatBytes)}
      </span>
    {/each}
  </div>
</div>

<style>
  .usage {
    min-width: 0;
    display: flex;
    flex-direction: column;
  }
  .usage-top {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: var(--sp-2);
  }
  .usage-k {
    font-size: var(--fs-label);
    color: var(--ink-2);
  }
  .usage-v {
    font-size: var(--fs-heading);
    font-weight: 600;
    color: var(--ink);
    font-variant-numeric: tabular-nums;
    letter-spacing: -0.01em;
  }
  .meter {
    display: flex;
    gap: 2px;
    height: 9px;
    margin-top: var(--sp-3);
  }
  .meter-bar {
    display: block;
    height: 100%;
    border-radius: 2px;
    min-width: 2px;
  }
  .meter-bar.ja {
    background: var(--meter-a);
  }
  .meter-bar.zh {
    background: var(--meter-b);
  }
  .meter-bar.en {
    background: var(--meter-d);
  }
  .meter-bar.clone.known {
    background: var(--meter-c);
  }
  /* 「空槽」不叫 .empty：.empty 是跨页面的共享块（见 desktop/test/style-drift.test.cjs），
     这里是条形图段自己的状态修饰符，叫 vacant 免得被样式漂移守卫当成第二份共享块。 */
  .meter-bar.vacant {
    background: var(--meter-track);
  }
  /* 「音量克隆权重未安装 / 未知」= 空槽，不是斜纹装饰：平铺轨道色 + 一圈内发丝线，
     与已占用段靠明度区分（斜纹是上一套皮肤的签名，读起来像占位骨架）。 */
  .meter-bar.clone.vacant {
    background: var(--meter-track);
    box-shadow: inset 0 0 0 1px var(--line);
  }
  .legend {
    display: flex;
    flex-wrap: wrap;
    gap: var(--sp-3);
    margin-top: var(--sp-3);
  }
  .legend-item {
    display: flex;
    align-items: center;
    gap: 6px;
    font-size: var(--fs-label);
    color: var(--ink-2);
    font-variant-numeric: tabular-nums;
  }
  .legend-item.muted {
    color: var(--ink-3);
  }
  .legend-swatch {
    width: 7px;
    height: 7px;
    border-radius: 2px;
    flex: 0 0 auto;
  }
  .legend-swatch.ja {
    background: var(--meter-a);
  }
  .legend-swatch.zh {
    background: var(--meter-b);
  }
  .legend-swatch.en {
    background: var(--meter-d);
  }
  .legend-swatch.clone {
    background: var(--meter-c);
  }
  .legend-swatch.none {
    background: transparent;
    box-shadow: inset 0 0 0 1px var(--separator);
  }
</style>
