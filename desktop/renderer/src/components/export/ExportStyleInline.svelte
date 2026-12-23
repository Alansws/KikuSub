<script lang="ts">
  /**
   * 内联字幕样式（清单 §4.4 第二组）。
   *
   * 只在「烧录硬字幕」或「ASS」时出现——它本来就是这两种目标的子配置，不再是
   * 与「导出成片 / 导出字幕」平级的死页签（D2）。
   *
   * 无折叠三分组结构：样式预设 / 字体与配色 / 版式与双语，全部单行不折行。
   */
  import { InsetGroup, InsetRow, MacButton, SegmentedControl, SelectControl, ToggleSwitch, type SegmentOption } from '../ui';
  import type { SubtitleStylePayload } from '../../lib/api';
  import {
    applyExportStylePreset,
    exporter,
    resetExportStyle,
    updateExportStyle,
  } from '../../lib/store.svelte';
  import { styleMatches } from '../../lib/exportStyleRender';

  let {
    scope = 'burn',
    showBilingual = false,
  }: {
    /** `burn` = 成片烧录；`ass` = 字幕文件。文案与提示随之变化。 */
    scope?: 'burn' | 'ass';
    showBilingual?: boolean;
  } = $props();

  let ranges = $derived(
    exporter.styles?.ranges ?? {
      size: [0.7, 1.6] as [number, number],
      outline: [0, 2.4] as [number, number],
      margin: [1, 14] as [number, number],
      secondary_scale: [0.55, 1.1] as [number, number],
      glow_radius: [0, 2.4] as [number, number],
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
  let glowRange = $derived(ranges.glow_radius ?? ([0, 2.4] as [number, number]));

  /** 字体下拉的分组顺序与标题都由后端下发（`group` / `group_label`），不在这里另立一份。 */
  const FONT_GROUP_ORDER = ['full', 'japanese', 'user'] as const;
  let fontGroups = $derived(
    FONT_GROUP_ORDER.map((key) => ({
      key,
      label: fonts.find((font) => font.group === key)?.group_label ?? key,
      items: fonts.filter((font) => font.group === key),
    })).filter((group) => group.items.length > 0),
  );
  /** 当前主字体的覆盖口径：选了日式特化字体时要明确告诉用户中文靠谁补。 */
  let activeFont = $derived(fonts.find((font) => font.key === exporter.style.font));
  let fontNote = $derived(
    activeFont && activeFont.group === 'japanese'
      ? `中文缺字将自动以同字重的中文字体补全，无方框乱码${activeFont.fallback_label ? `（${activeFont.fallback_label.replace('缺字自动补全：', '')}）` : ''}`
      : '',
  );
  /** 双语副行可选字体：跳过没有本机文件的，避免选了之后静默回落。 */
  let secondaryOptions = $derived(fonts.filter((font) => font.available));

  let weightOptions = $derived<SegmentOption[]>(
    weights.map((w) => ({ value: w.key, label: w.label, disabled: exporter.running })),
  );
  let positionOptions = $derived<SegmentOption[]>([
    { value: 'bottom', label: '底部', disabled: exporter.running },
    { value: 'top', label: '顶部', disabled: exporter.running },
  ]);

  let matchedPreset = $derived(
    presets.find((preset) => styleMatches(exporter.style, preset.style))?.key ?? '',
  );
</script>

<div class="style-stack" data-scope={scope}>
  <InsetGroup title="样式预设">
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
  </InsetGroup>

  <InsetGroup title="字体与配色">
    <InsetRow label="字体" compact nowrap>
      <div class="select-cap">
        <SelectControl
          selectClass="insp-select"
          value={exporter.style.font}
          onchange={(e) => updateExportStyle({ font: (e.currentTarget as HTMLSelectElement).value })}
          disabled={exporter.running}
          ariaLabel="字幕字体"
        >
          {#each fontGroups as group (group.key)}
            <optgroup label={group.label}>
              {#each group.items as font (font.key)}
                <option value={font.key} disabled={!font.available}>
                  {font.label}{font.available ? ` · ${font.coverage}` : '（不可用）'}
                </option>
              {/each}
            </optgroup>
          {/each}
        </SelectControl>
      </div>
    </InsetRow>
    {#if fontNote}
      <p class="font-note">{fontNote}</p>
    {/if}

    <InsetRow label="字重" compact nowrap>
      <SegmentedControl
        size="sm"
        value={exporter.style.weight}
        options={weightOptions}
        ariaLabel="字重"
        onchange={(v) => updateExportStyle({ weight: v as SubtitleStylePayload['weight'] })}
      />
    </InsetRow>

    <div class="slider-line">
      <span class="slider-label">字号</span>
      <input
        class="mac-slider"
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
    </div>

    <div class="slider-line">
      <span class="slider-label">描边</span>
      <input
        class="mac-slider"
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
    </div>

    <InsetRow label="主行颜色" compact nowrap>
      <label class="swatch-pair">
        <input
          class="color-swatch"
          type="color"
          aria-label="主行文字色"
          value={exporter.style.fill}
          oninput={(e) => updateExportStyle({ fill: e.currentTarget.value.toUpperCase() })}
          disabled={exporter.running}
        />
        <span class="color-hex mono">{exporter.style.fill}</span>
      </label>
    </InsetRow>

    <InsetRow label="描边颜色" compact nowrap>
      <label class="swatch-pair">
        <input
          class="color-swatch"
          type="color"
          aria-label="描边色"
          value={exporter.style.outline_color}
          oninput={(e) => updateExportStyle({ outline_color: e.currentTarget.value.toUpperCase() })}
          disabled={exporter.running}
        />
        <span class="color-hex mono">{exporter.style.outline_color}</span>
      </label>
    </InsetRow>

    {#if exporter.styles && !exporter.styles.fonts_ok}
      <div class="warn-text">{exporter.styles.font_error}</div>
    {:else if exporter.styleError}
      <div class="warn-text">{exporter.styleError}</div>
    {/if}
  </InsetGroup>

  <InsetGroup title="版式与双语">
    <InsetRow label="位置" compact nowrap>
      <SegmentedControl
        size="sm"
        value={exporter.style.position}
        options={positionOptions}
        ariaLabel="字幕位置"
        onchange={(v) => updateExportStyle({ position: v as 'bottom' | 'top' })}
      />
    </InsetRow>

    <div class="slider-line">
      <span class="slider-label">边距</span>
      <input
        class="mac-slider"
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
    </div>

    <InsetRow label="阴影" compact nowrap>
      <ToggleSwitch
        size="sm"
        checked={exporter.style.shadow}
        ariaLabel="字幕阴影"
        onclick={() => updateExportStyle({ shadow: !exporter.style.shadow })}
      />
    </InsetRow>

    <InsetRow label="外发光" compact nowrap>
      <ToggleSwitch
        size="sm"
        checked={Boolean(exporter.style.glow)}
        ariaLabel="外发光"
        onclick={() => updateExportStyle({ glow: !exporter.style.glow })}
      />
    </InsetRow>

    {#if exporter.style.glow}
      <InsetRow label="发光颜色" compact nowrap>
        <label class="swatch-pair">
          <input
            class="color-swatch"
            type="color"
            aria-label="发光颜色"
            value={exporter.style.glow_color ?? '#CC22C8'}
            oninput={(e) => updateExportStyle({ glow_color: e.currentTarget.value.toUpperCase() })}
            disabled={exporter.running}
          />
          <span class="color-hex mono">{exporter.style.glow_color ?? '#CC22C8'}</span>
        </label>
      </InsetRow>

      <div class="slider-line">
        <span class="slider-label">发光强度</span>
        <input
          class="mac-slider"
          type="range"
          min={glowRange[0]}
          max={glowRange[1]}
          step="0.05"
          value={exporter.style.glow_radius ?? 1}
          oninput={(e) => updateExportStyle({ glow_radius: Number(e.currentTarget.value) })}
          disabled={exporter.running}
          aria-label="发光强度"
        />
        <span class="num mono">{Math.round((exporter.style.glow_radius ?? 1) * 100)}%</span>
      </div>
    {/if}

    {#if showBilingual}
      <div class="slider-line">
        <span class="slider-label">原文比例</span>
        <input
          class="mac-slider"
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
      </div>

      <InsetRow label="原文字体" compact nowrap>
        <div class="select-cap">
          <SelectControl
            selectClass="insp-select"
            value={exporter.style.secondary_font ?? 'auto'}
            onchange={(e) =>
              updateExportStyle({ secondary_font: (e.currentTarget as HTMLSelectElement).value })}
            disabled={exporter.running}
            ariaLabel="双语原文字体"
          >
            <option value="auto">自动匹配（同风格日文字体）</option>
            {#each secondaryOptions as font (font.key)}
              <option value={font.key}>{font.label} · {font.coverage}</option>
            {/each}
          </SelectControl>
        </div>
      </InsetRow>

      <InsetRow label="原文颜色" compact nowrap>
        <label class="swatch-pair">
          <input
            class="color-swatch"
            type="color"
            aria-label="原文颜色"
            value={exporter.style.secondary_fill ?? '#E6E6E6'}
            oninput={(e) => updateExportStyle({ secondary_fill: e.currentTarget.value.toUpperCase() })}
            disabled={exporter.running}
          />
          <span class="color-hex mono">{exporter.style.secondary_fill ?? '#E6E6E6'}</span>
        </label>
      </InsetRow>
    {/if}
  </InsetGroup>
</div>

<style>
  .style-stack {
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
  }
  .mono {
    font-family: var(--font-mono);
    font-variant-numeric: tabular-nums;
  }
  .preset-grid {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: var(--sp-1);
    padding: var(--sp-2) var(--sp-4);
  }
  .style-preset {
    appearance: none;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    text-align: center;
    line-height: 1;
    height: 30px;
    padding: 0 6px;
    border: 1px solid var(--btn-line);
    border-radius: var(--rad-control);
    background: var(--raise);
    color: var(--ink-2);
    font: inherit;
    font-size: var(--fs-label);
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
  .select-cap {
    width: 100%;
    max-width: 210px;
    min-width: 0;
  }
  .slider-line {
    position: relative;
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    min-height: 34px;
    padding: 0 var(--sp-4);
  }
  .slider-line::before {
    content: '';
    position: absolute;
    top: 0;
    left: var(--sp-4);
    right: 0;
    height: 0.5px;
    background: var(--line-2);
  }
  .slider-label {
    flex: 0 0 56px;
    width: 56px;
    font-size: var(--fs-ui);
    color: var(--ink);
    white-space: nowrap;
  }
  .mac-slider {
    -webkit-appearance: none;
    appearance: none;
    flex: 1 1 auto;
    min-width: 0;
    height: 16px;
    background: transparent;
    cursor: default;
  }
  .mac-slider::-webkit-slider-runnable-track {
    height: 3px;
    border-radius: 2px;
    background: var(--well-hover);
  }
  .mac-slider::-webkit-slider-thumb {
    -webkit-appearance: none;
    width: 14px;
    height: 14px;
    margin-top: -5.5px;
    border-radius: 50%;
    background: var(--raise);
    border: 0.5px solid var(--btn-line-hover);
    box-shadow: 0 1px 2.5px rgba(0, 0, 0, 0.22);
  }
  .mac-slider:focus-visible::-webkit-slider-thumb {
    border-color: var(--accent-ui);
    box-shadow: 0 0 0 2px var(--accent-ring);
  }
  .font-note {
    margin: -2px var(--sp-4) var(--sp-2);
    font-size: var(--fs-label);
    line-height: 1.45;
    color: var(--ink-3);
  }
  .num {
    flex: 0 0 38px;
    min-width: 38px;
    text-align: right;
    font-size: var(--fs-label);
    color: var(--ink-2);
  }
  .swatch-pair {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-2);
    cursor: default;
  }
  .color-swatch {
    -webkit-appearance: none;
    appearance: none;
    width: 22px;
    height: 22px;
    padding: 0;
    border: 0.5px solid var(--btn-line-hover);
    border-radius: var(--rad-xs);
    background: transparent;
    cursor: default;
    overflow: hidden;
  }
  .color-swatch::-webkit-color-swatch-wrapper {
    padding: 0;
  }
  .color-swatch::-webkit-color-swatch {
    border: 0;
    border-radius: 3px;
  }
  .color-hex {
    padding: 1px 6px;
    border-radius: var(--rad-xs);
    background: var(--well);
    color: var(--ink-2);
    font-size: var(--fs-label);
    letter-spacing: 0.02em;
  }
  .warn-text {
    padding: var(--sp-1) var(--sp-4) var(--sp-2);
    color: var(--warn);
    font-size: var(--fs-label);
  }
</style>
