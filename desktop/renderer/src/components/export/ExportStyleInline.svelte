<script lang="ts">
  /**
   * 内联字幕样式（清单 §4.4 第二组）。
   *
   * 只在「烧录硬字幕」或「ASS」时出现——它本来就是这两种目标的子配置，不再是
   * 与「导出成片 / 导出字幕」平级的死页签（D2）。
   *
   * 首层只放最高频的：6 个预设 2×3 网格 + 字号 / 边距两根滑杆；
   * 字体、字重、描边、位置、阴影、颜色、双语副行全部收进「展开详细样式」折叠区
   * （默认收起，偏好记住）。
   */
  import { InsetGroup, InsetRow, MacButton, SegmentedControl, SelectControl, ToggleSwitch, type SegmentOption } from '../ui';
  import type { SubtitleStylePayload } from '../../lib/api';
  import {
    applyExportStylePreset,
    exporter,
    resetExportStyle,
    updateExportStyle,
  } from '../../lib/store.svelte';

  let {
    scope = 'burn',
    showBilingual = false,
  }: {
    /** `burn` = 成片烧录；`ass` = 字幕文件。文案与提示随之变化。 */
    scope?: 'burn' | 'ass';
    showBilingual?: boolean;
  } = $props();

  const DETAIL_KEY = 'kikusub.exportStyleDetailOpen';
  let detailOpen = $state(
    typeof localStorage !== 'undefined' && localStorage.getItem(DETAIL_KEY) === '1',
  );
  let ranges = $derived(
    exporter.styles?.ranges ?? {
      size: [0.7, 1.6] as [number, number],
      outline: [0, 2.4] as [number, number],
      margin: [1, 14] as [number, number],
      secondary_scale: [0.55, 1.1] as [number, number],
    },
  );
  let presets = $derived(exporter.styles?.presets ?? []);
  let fonts = $derived(exporter.styles?.fonts ?? []);
  let weights = $derived(
    exporter.styles?.weights ?? [
      { key: 'regular', label: '常规' },
      { key: 'medium', label: '中等' },
      { key: 'bold', label: '粗体' },
    ],
  );
  let secRange = $derived(ranges.secondary_scale ?? ([0.55, 1.1] as [number, number]));

  let weightOptions = $derived<SegmentOption[]>(
    weights.map((w) => ({ value: w.key, label: w.label, disabled: exporter.running })),
  );
  let positionOptions = $derived<SegmentOption[]>([
    { value: 'bottom', label: '底部', disabled: exporter.running },
    { value: 'top', label: '顶部', disabled: exporter.running },
  ]);

  function toggleDetail() {
    detailOpen = !detailOpen;
    try {
      localStorage.setItem(DETAIL_KEY, detailOpen ? '1' : '0');
    } catch {
      /* 存储不可用时只影响偏好记忆 */
    }
  }

  function sameNumber(a: number, b: number): boolean {
    return Math.abs(a - b) < 0.005;
  }

  function styleMatches(style: SubtitleStylePayload): boolean {
    const current = exporter.style;
    return (
      current.font === style.font &&
      current.weight === style.weight &&
      sameNumber(current.size, style.size) &&
      sameNumber(current.outline, style.outline) &&
      current.shadow === style.shadow &&
      current.position === style.position &&
      sameNumber(current.margin, style.margin) &&
      current.fill.toUpperCase() === style.fill.toUpperCase() &&
      current.outline_color.toUpperCase() === style.outline_color.toUpperCase()
    );
  }

  let matchedPreset = $derived(presets.find((preset) => styleMatches(preset.style))?.key ?? '');
</script>

<InsetGroup title="字幕样式">
  {#snippet headerAction()}
    <MacButton variant="ghost" size="sm" onclick={resetExportStyle} disabled={exporter.running}>
      恢复默认
    </MacButton>
  {/snippet}

  <div class="preset-grid">
    {#each presets as preset (preset.key)}
      <button
        type="button"
        class="style-preset"
        class:on={matchedPreset === preset.key}
        onclick={() => applyExportStylePreset(preset.key)}
        disabled={exporter.running}
        title={preset.hint}
      >
        {preset.label}
      </button>
    {/each}
  </div>

  <InsetRow label="字号" compact>
    <input
      class="slider"
      type="range"
      min={ranges.size[0]}
      max={ranges.size[1]}
      step="0.02"
      value={exporter.style.size}
      oninput={(e) => updateExportStyle({ size: Number(e.currentTarget.value) })}
      disabled={exporter.running}
      aria-label="字幕字号"
    />
    <span class="num mono">{Math.round(exporter.style.size * 100)}%</span>
  </InsetRow>

  <InsetRow label="边距" compact>
    <input
      class="slider"
      type="range"
      min={ranges.margin[0]}
      max={ranges.margin[1]}
      step="0.1"
      value={exporter.style.margin}
      oninput={(e) => updateExportStyle({ margin: Number(e.currentTarget.value) })}
      disabled={exporter.running}
      aria-label="字幕边距"
    />
    <span class="num mono">{exporter.style.margin.toFixed(1)}%</span>
  </InsetRow>

  <InsetRow label="颜色" nowrap>
    <label class="swatch" title="主行文字色">
      <span class="swatch-label">主行</span>
      <input
        class="color"
        type="color"
        aria-label="主行文字色"
        value={exporter.style.fill}
        oninput={(e) => updateExportStyle({ fill: e.currentTarget.value.toUpperCase() })}
        disabled={exporter.running}
      />
      <span class="hex mono">{exporter.style.fill}</span>
    </label>
    <label class="swatch" title="描边色">
      <span class="swatch-label">描边</span>
      <input
        class="color"
        type="color"
        aria-label="描边色"
        value={exporter.style.outline_color}
        oninput={(e) => updateExportStyle({ outline_color: e.currentTarget.value.toUpperCase() })}
        disabled={exporter.running}
      />
      <span class="hex mono">{exporter.style.outline_color}</span>
    </label>
  </InsetRow>

  <button type="button" class="detail-toggle" aria-expanded={detailOpen} onclick={toggleDetail}>
    <span class="chev" class:open={detailOpen}>▸</span>
    {detailOpen ? '收起详细样式' : '字体 / 字重 / 描边 / 位置'}
  </button>

  {#if detailOpen}
    <InsetRow label="字体" compact nowrap>
      <SelectControl
        selectClass="insp-select"
        value={exporter.style.font}
        onchange={(e) => updateExportStyle({ font: (e.currentTarget as HTMLSelectElement).value })}
        disabled={exporter.running}
        ariaLabel="字幕字体"
      >
        {#each fonts as font (font.key)}
          <option value={font.key} disabled={!font.available}>
            {font.label}{font.available ? '' : '（不可用）'}
          </option>
        {/each}
      </SelectControl>
    </InsetRow>

    <InsetRow label="字重" compact>
      <SegmentedControl
        size="sm"
        value={exporter.style.weight}
        options={weightOptions}
        ariaLabel="字重"
        onchange={(v) => updateExportStyle({ weight: v as SubtitleStylePayload['weight'] })}
      />
    </InsetRow>

    <InsetRow label="描边" compact>
      <input
        class="slider"
        type="range"
        min={ranges.outline[0]}
        max={ranges.outline[1]}
        step="0.05"
        value={exporter.style.outline}
        oninput={(e) => updateExportStyle({ outline: Number(e.currentTarget.value) })}
        disabled={exporter.running}
        aria-label="字幕描边"
      />
      <span class="num mono">{Math.round(exporter.style.outline * 100)}%</span>
    </InsetRow>

    <InsetRow label="位置" compact>
      <SegmentedControl
        size="sm"
        value={exporter.style.position}
        options={positionOptions}
        ariaLabel="字幕位置"
        onchange={(v) => updateExportStyle({ position: v as 'bottom' | 'top' })}
      />
    </InsetRow>

    <InsetRow label="阴影" compact>
      <ToggleSwitch
        size="sm"
        checked={exporter.style.shadow}
        ariaLabel="字幕阴影"
        onclick={() => updateExportStyle({ shadow: !exporter.style.shadow })}
      />
    </InsetRow>

    {#if showBilingual}
      <InsetRow label="原文比例" compact>
        <input
          class="slider"
          type="range"
          min={secRange[0]}
          max={secRange[1]}
          step="0.02"
          value={exporter.style.secondary_scale ?? 0.78}
          oninput={(e) => updateExportStyle({ secondary_scale: Number(e.currentTarget.value) })}
          disabled={exporter.running}
          aria-label="双语原文比例"
        />
        <span class="num mono">{Math.round((exporter.style.secondary_scale ?? 0.78) * 100)}%</span>
      </InsetRow>

      <InsetRow label="原文颜色" compact>
        <input
          class="color"
          type="color"
          aria-label="原文颜色"
          value={exporter.style.secondary_fill ?? '#E6E6E6'}
          oninput={(e) => updateExportStyle({ secondary_fill: e.currentTarget.value.toUpperCase() })}
          disabled={exporter.running}
        />
      </InsetRow>
    {/if}
  {/if}

  {#if exporter.styles && !exporter.styles.fonts_ok}
    <div class="warn-text">{exporter.styles.font_error}</div>
  {:else if exporter.styleError}
    <div class="warn-text">{exporter.styleError}</div>
  {/if}
</InsetGroup>

<style>
  .preset-grid {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: var(--sp-1);
    padding: var(--sp-1) 0;
  }
  .style-preset {
    appearance: none;
    height: 30px;
    padding: 0 6px;
    border: 1px solid var(--btn-line);
    border-radius: var(--rad-control);
    background: var(--raise);
    color: var(--ink-2);
    font: inherit;
    font-size: 11.5px;
    cursor: default;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .style-preset:hover:not(:disabled) {
    border-color: var(--btn-line-hover);
    color: var(--ink);
  }
  .style-preset.on {
    border-color: var(--accent);
    background: var(--accent-soft);
    color: var(--accent-text);
  }
  .style-preset:disabled {
    opacity: 0.5;
  }
  .detail-toggle {
    appearance: none;
    display: flex;
    align-items: center;
    gap: 5px;
    width: 100%;
    padding: var(--sp-1) 2px;
    border: 0;
    background: transparent;
    color: var(--ink-2);
    font: inherit;
    font-size: 11.5px;
    text-align: left;
    cursor: default;
  }
  .detail-toggle:hover {
    color: var(--ink);
  }
  .chev {
    display: inline-block;
    font-size: 9px;
    transition: transform 120ms ease;
  }
  .chev.open {
    transform: rotate(90deg);
  }
  .slider {
    flex: 1 1 auto;
    min-width: 0;
    accent-color: var(--accent);
  }
  .num {
    min-width: 38px;
    text-align: right;
    font-size: 11px;
    color: var(--ink-2);
  }
  .color {
    width: 26px;
    height: 22px;
    padding: 0;
    border: 1px solid var(--btn-line);
    border-radius: 5px;
    background: var(--raise);
  }
  .swatch {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    cursor: default;
  }
  .hex {
    font-size: 10px;
    color: var(--ink-3);
    letter-spacing: 0.02em;
  }
  .swatch-label {
    font-size: 11px;
    color: var(--ink-2);
  }
  .warn-text {
    padding: var(--sp-1) 2px;
    color: var(--warn);
    font-size: 11px;
  }
</style>
