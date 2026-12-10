<script lang="ts">
  /**
   * 「导出成片」页签（清单 §4.4 第一组 + 第三组）。
   *
   * 三层信息架构（2026-12 重做，向专业导出软件靠）：
   * 1. 导出成片：形式 / 字幕轨 / 规格 —— 只有控件，没有说明书；
   * 2. 画质：码控两态 + 画质滑杆 + 体积（画质优先）/ 平均码率（码率优先）；
   * 3. 高级设置：画幅 / 编码 / 色彩 / 性能 / 章节 / 随片字幕，默认折叠。
   *
   * 密度铁律（DESIGN.md §3.4-1）：极短标签 + 控件右对齐，深度解释一律进 `ⓘ`，
   * 不在行间铺灰色小字。`copy` 模式整块收起——那几个下拉在仅封装时本来就不生效。
   */
  import {
    InfoTooltip,
    InsetGroup,
    InsetRow,
    SegmentedControl,
    SelectControl,
    ToggleSwitch,
    type SegmentOption,
  } from '../ui';
  import Icon from '../Icon.svelte';
  import ExportModeCards from './ExportModeCards.svelte';
  import ExportStyleInline from './ExportStyleInline.svelte';
  import { chapters } from '../../lib/chapters.svelte';
  import type {
    ExportAspect,
    ExportCodec,
    ExportColorSpace,
    ExportFitMode,
    ExportPerformance,
    ExportRateControl,
  } from '../../lib/api';
  import { estimateState } from '../../lib/estimateState.svelte';
  import { exportModeHint } from '../../lib/exportLabels';
  import { estimateExportSize } from '../../lib/exportEstimate.svelte';
  import {
    setExportBitrate,
    setExportQuality,
    setExportQualityPreset,
    setExportRateControl,
  } from '../../lib/exportRateControl.svelte';
  import {
    app,
    exporter,
    setExportAspect,
    setExportChapters,
    setExportCodec,
    setExportColorSpace,
    setExportFitMode,
    setExportLang,
    setExportMode,
    setExportPerformance,
    setExportResolution,
    setExportSrt,
    setExportTrack,
  } from '../../lib/store.svelte';
  import { formatBytes, formatDuration } from '../../lib/time';

  let {
    scoped = false,
    scopeLength = 0,
    hasTranslations = false,
    translationLangs = [],
    plan = null,
  }: {
    scoped?: boolean;
    scopeLength?: number;
    hasTranslations?: boolean;
    translationLangs?: string[];
    plan?: {
      aspect_changed?: boolean;
      pipeline_hint?: string;
      output_count?: number;
      duration: number;
      crf?: number;
      vt_quality?: number;
      audio_bitrate?: number;
      video_bitrate?: number;
    } | null;
  } = $props();

  const DETAIL_KEY = 'kikusub.exportAdvancedOpen';
  let advancedOpen = $state(
    typeof localStorage !== 'undefined' && localStorage.getItem(DETAIL_KEY) === '1',
  );

  function toggleAdvanced() {
    advancedOpen = !advancedOpen;
    try {
      localStorage.setItem(DETAIL_KEY, advancedOpen ? '1' : '0');
    } catch {
      /* 存储不可用时只影响偏好记忆 */
    }
  }

  let options = $derived(exporter.options);
  let modesList = $derived(options?.modes ?? []);
  let aspectList = $derived(options?.aspects ?? []);
  let fitModeList = $derived(options?.fit_modes ?? []);
  let resolutionList = $derived(options?.resolutions ?? []);
  let presetList = $derived(options?.presets ?? []);
  let codecList = $derived(options?.codecs ?? []);
  let colorSpaceList = $derived(options?.color_spaces ?? []);
  let perfList = $derived(options?.performances ?? []);
  let rateControlList = $derived(options?.rate_controls ?? []);

  const burnMode = $derived(exporter.mode === 'burn');
  const copyMode = $derived(exporter.mode === 'copy');
  const qualityMode = $derived(exporter.rateControl === 'quality');
  const showFitRow = $derived(Boolean(plan?.aspect_changed || exporter.aspect !== 'source'));

  let modeOptions = $derived<SegmentOption[]>(
    modesList.map((m) => ({
      value: m.key,
      label: m.key === 'burn' ? '烧录硬字幕' : m.key === 'soft' ? '软字幕' : '仅封装',
      title: m.hint,
      hint: exportModeHint(m.key),
      disabled: exporter.running,
    })),
  );
  let trackOptions = $derived<SegmentOption[]>([
    { value: 'source', label: '原文' },
    { value: 'target', label: '译文', disabled: !hasTranslations },
    { value: 'both', label: '双语', disabled: !hasTranslations },
  ]);
  let fitModeOptions = $derived<SegmentOption[]>(
    fitModeList.map((f) => ({ value: f.key, label: f.label, title: f.hint, disabled: exporter.running })),
  );
  let codecOptions = $derived<SegmentOption[]>(
    codecList.map((c) => ({
      value: c.key,
      label: c.key === 'hevc' ? 'H.265' : 'H.264',
      title: c.hint,
      disabled: exporter.running,
    })),
  );
  let rateControlOptions = $derived<SegmentOption[]>(
    rateControlList.map((r) => ({ value: r.key, label: r.label, title: r.hint })),
  );
  let activeCodecHint = $derived(codecList.find((c) => c.key === exporter.codec)?.hint ?? '');
  let activeColorHint = $derived(
    colorSpaceList.find((c) => c.key === exporter.colorSpace)?.hint ?? '',
  );
  let activePerfHint = $derived(perfList.find((p) => p.key === exporter.performance)?.hint ?? '');
  let modeInfoText = $derived(modesList.map((m) => `${m.label}：${m.hint}`).join('；'));

  /** 折叠头的一行摘要：画质 84 · H.264 · 原比例 · 平衡。 */
  let advancedSummary = $derived.by(() => {
    const parts: string[] = [];
    if (!copyMode) {
      parts.push(
        qualityMode
          ? `画质 ${exporter.quality}`
          : `${(exporter.bitrateKbps / 1000).toFixed(1)} Mbps`,
      );
    }
    parts.push(exporter.codec === 'hevc' ? 'H.265' : 'H.264');
    const aspect = aspectList.find((a) => a.key === exporter.aspect);
    parts.push(aspect?.label ?? '原比例');
    parts.push(perfList.find((p) => p.key === exporter.performance)?.label ?? '平衡');
    return parts.join(' · ');
  });

  /** 当前画质命中的快捷档（滑杆拖到 84 时「平台推荐」跟着亮）。 */
  let matchedPreset = $derived(
    presetList.find((p) => typeof p.quality === 'number' && p.quality === exporter.quality)?.key ??
      '',
  );

  /**
   * 真正会写进容器的段数。
   *
   * `chapterCount()` 数的是**标记条数**（含时刻点），而 ffmetadata 里只落区间段，
   * 后端还会在首章不在 0 时补一段「开场」。所以这里优先读服务端算好的
   * `chapters.layoutCount`；还没拿到 payload 时退回「区间标记数」，
   * 绝不把时刻点算成章节（2026-12-10 用户截图里「章节标记 6 个」= 3 章 + 3 点）。
   */
  let writeCount = $derived(
    chapters.layoutCount || chapters.marks.filter((mark) => mark.end !== null).length,
  );
  /** 硬编 / 软编的等效刻度：来自服务端规划，前端不自己算，避免两套公式漂移。 */
  let nativeHint = $derived(plan?.crf ? `≈ RF ${plan.crf} · 硬编 CQ ${plan.vt_quality}` : '');

  /** 没填码率 = 交给档位阶梯自动：显示服务端算出来的那个值，别让体积栏空着。 */
  let effectiveKbps = $derived(
    exporter.bitrateKbps || Math.round((plan?.video_bitrate ?? 0) / 1000),
  );

  /** 码率优先：平均码率本来就准（实测 ±2%），直接算，不用试编。 */
  let bitrateBytes = $derived.by(() => {
    const kbps = effectiveKbps;
    const duration = plan?.duration ?? 0;
    if (!kbps || !duration) return 0;
    const audio = plan?.audio_bitrate ?? 0;
    return Math.round(((kbps * 1000 + audio) * duration) / 8 * 1.01);
  });

  let estimateText = $derived(
    estimateState.bytes > 0 ? `≈ ${formatBytes(estimateState.bytes)}（±20%）` : '',
  );

  function onQualityInput(event: Event) {
    setExportQuality(Number((event.currentTarget as HTMLInputElement).value));
  }

  function onBitrateInput(event: Event) {
    const raw = Number((event.currentTarget as HTMLInputElement).value);
    setExportBitrate(Number.isFinite(raw) ? raw : 0);
  }
</script>

<InsetGroup title="导出成片" rule>
  <!--
    形式 = 三张选项卡（`ExportModeCards`），不是分段控件：
    348px 下三段文字宽度不等会让选中块乱跳，`InsetRow` 的 flex 布局还会把控件
    挤到第二行右对齐。这里改成「标签在上、控件占满整行」，结构上不可能换行。
  -->
  <div class="mode-field">
    <div class="field-head">
      <span class="field-label">形式</span>
      <InfoTooltip text={modeInfoText} />
    </div>
    <ExportModeCards
      options={modeOptions}
      value={exporter.mode}
      disabled={exporter.running}
      onchange={(v) => setExportMode(v as 'burn' | 'soft' | 'copy')}
    />
  </div>

  <InsetRow label="字幕轨" nowrap>
    <SegmentedControl
      size="sm"
      value={exporter.track}
      options={trackOptions}
      ariaLabel="成片字幕轨"
      onchange={(v) => setExportTrack(v as 'source' | 'target' | 'both')}
    />
  </InsetRow>

  {#if exporter.track !== 'source'}
    <InsetRow label="译文语种" nowrap>
      <SelectControl
        selectClass="insp-select"
        value={exporter.lang}
        onchange={(e) => setExportLang((e.currentTarget as HTMLSelectElement).value)}
        ariaLabel="译文语种"
        title="选择译文语种"
      >
        {#each translationLangs as lang (lang)}
          <option value={lang}>{lang}</option>
        {/each}
      </SelectControl>
    </InsetRow>
  {/if}

  {#if copyMode}
    <InsetRow label="画质">
      <span class="value-note">无损复制</span>
    </InsetRow>
  {:else}
    <InsetRow label="分辨率" nowrap>
      <SelectControl
        selectClass="insp-select"
        value={exporter.resolution}
        disabled={exporter.running}
        onchange={(e) => setExportResolution((e.currentTarget as HTMLSelectElement).value as 'source' | '2160p' | '1440p' | '1080p' | '720p' | '480p')}
        ariaLabel="分辨率"
      >
        {#each resolutionList as res (res.key)}
          <option value={res.key}>{res.label}</option>
        {/each}
      </SelectControl>
    </InsetRow>
  {/if}
</InsetGroup>

{#if !copyMode}
  <InsetGroup title="画质" rule>
    <InsetRow label="码控" nowrap>
      <SegmentedControl
        size="sm"
        value={exporter.rateControl}
        options={rateControlOptions}
        ariaLabel="码率控制方式"
        onchange={(v) => setExportRateControl(v as ExportRateControl)}
      />
    </InsetRow>

    {#if qualityMode}
      <div class="quality-block">
        <div class="chips">
          {#each presetList as preset (preset.key)}
            <button
              type="button"
              class="chip"
              class:on={matchedPreset === preset.key}
              title={preset.hint}
              disabled={exporter.running}
              onclick={() => setExportQualityPreset(preset.key as 'small' | 'balanced' | 'high' | 'ultra')}
            >
              {preset.label}
            </button>
          {/each}
        </div>
        <div class="slider-row">
          <input
            class="slider"
            type="range"
            min="0"
            max="100"
            step="1"
            value={exporter.quality}
            oninput={onQualityInput}
            disabled={exporter.running}
            aria-label="导出画质"
          />
          <output class="num mono">{exporter.quality}</output>
        </div>
        {#if nativeHint}
          <div class="meta-pill mono">{nativeHint}</div>
        {/if}
      </div>

      <InsetRow label="体积" nowrap>
        {#if estimateState.busy}
          <span class="value-note">试算中…</span>
        {:else if estimateText}
          <span class="value mono">{estimateText}</span>
          <button
            type="button"
            class="mini"
            disabled={exporter.running}
            onclick={() => void estimateExportSize()}
          >
            重算
          </button>
        {:else if estimateState.method === 'failed'}
          <span class="value-note">试算失败</span>
          <button
            type="button"
            class="mini"
            disabled={exporter.running}
            onclick={() => void estimateExportSize()}
          >
            重试
          </button>
        {:else}
          <!-- R3：不再是裸说明句。四个字与「试算中… / ≈ 1.4 GB」同一语义族，
               解释进按钮 title，行内只留「值 + 一个按钮」。 -->
          <span class="value">未试算</span>
          <button
            type="button"
            class="mini"
            disabled={exporter.running}
            title="画质优先下体积取决于画面复杂度；点『试算』用三段采样真编估算（±20%）"
            onclick={() => void estimateExportSize()}
          >
            试算
          </button>
        {/if}
      </InsetRow>
    {:else}
      <InsetRow label="平均码率" nowrap>
        <input
          class="bitrate mono"
          type="number"
          min="300"
          max="100000"
          step="100"
          value={exporter.bitrateKbps || ''}
          placeholder="自动"
          disabled={exporter.running}
          onchange={onBitrateInput}
          aria-label="平均码率（kbps）"
        />
        <span class="unit">kbps</span>
      </InsetRow>
      <InsetRow label="预计体积" nowrap>
        {#if !exporter.bitrateKbps && effectiveKbps}
          <span class="value-note mono">自动 {effectiveKbps} kbps</span>
        {/if}
        <span class="value mono">{bitrateBytes ? `≈ ${formatBytes(bitrateBytes)}` : '—'}</span>
      </InsetRow>
    {/if}
  </InsetGroup>
{/if}

{#if burnMode}
  <ExportStyleInline scope="burn" showBilingual={exporter.track === 'both'} />
{/if}

{#if !copyMode}
  <div class="advanced">
    <button type="button" class="advanced-head" aria-expanded={advancedOpen} onclick={toggleAdvanced}>
      <span class="chev" class:open={advancedOpen}><Icon name="chevron-right" size={11} /></span>
      <span class="advanced-title">高级设置</span>
      {#if app.media?.is_hdr}<span class="badge">HDR</span>{/if}
      <span class="advanced-summary mono" title={advancedSummary}>{advancedSummary}</span>
    </button>

    {#if advancedOpen}
      <InsetGroup title="画幅与编码" rule>
        <InsetRow label="画幅比例" nowrap>
          <SelectControl
            selectClass="insp-select"
            value={exporter.aspect}
            disabled={exporter.running}
            onchange={(e) => setExportAspect((e.currentTarget as HTMLSelectElement).value as ExportAspect)}
            ariaLabel="画幅比例"
          >
            {#each aspectList as item (item.key)}
              <option value={item.key}>{item.label}</option>
            {/each}
          </SelectControl>
        </InsetRow>

        {#if showFitRow}
          <InsetRow
            label="构图填充"
            info="当目标画幅与原片不同时的适配方式：居中裁切满屏 / 原画模糊背景 / 黑边保留。"
          >
            <SegmentedControl
              size="sm"
              value={exporter.fitMode}
              options={fitModeOptions}
              ariaLabel="构图填充"
              onchange={(v) => setExportFitMode(v as 'cover' | 'blur' | 'pad')}
            />
          </InsetRow>
        {/if}

        <InsetRow label="编码格式" info={activeCodecHint} nowrap>
          <SegmentedControl
            size="sm"
            value={exporter.codec}
            options={codecOptions}
            ariaLabel="视频编码格式"
            onchange={(v) => setExportCodec(v as 'h264' | 'hevc')}
          />
        </InsetRow>

        <InsetRow
          label="色彩空间"
          sublabel={app.media?.is_hdr ? `检测到 ${app.media.hdr_format || 'HDR'}` : undefined}
          info={activeColorHint}
          nowrap
        >
          <SelectControl
            selectClass="insp-select"
            value={exporter.colorSpace}
            disabled={exporter.running}
            onchange={(e) => setExportColorSpace((e.currentTarget as HTMLSelectElement).value as ExportColorSpace)}
            ariaLabel="色彩空间"
            title={activeColorHint}
          >
            {#each colorSpaceList as cs (cs.key)}
              <option value={cs.key}>{cs.key === 'auto' ? '自动' : cs.label}</option>
            {/each}
          </SelectControl>
        </InsetRow>

        <InsetRow
          label="性能档位"
          info={activePerfHint}
          sublabel={plan?.pipeline_hint || undefined}
          nowrap
        >
          <SelectControl
            selectClass="insp-select"
            value={exporter.performance}
            disabled={exporter.running}
            onchange={(e) => setExportPerformance((e.currentTarget as HTMLSelectElement).value as ExportPerformance)}
            ariaLabel="性能档位"
            title={activePerfHint}
          >
            {#each perfList as p (p.key)}
              <option value={p.key}>{p.label}</option>
            {/each}
          </SelectControl>
        </InsetRow>

        <InsetRow label="章节标记" sublabel={writeCount ? `写入 ${writeCount} 段` : '暂无'}>
          <ToggleSwitch
            size="sm"
            checked={exporter.writeChapters && writeCount > 0}
            disabled={!writeCount || exporter.running}
            ariaLabel="写入章节标记"
            title="按起点排序写入容器；IINA 等播放器可直接跳转（时刻点也会成为可跳转章节）"
            onclick={() => setExportChapters(!exporter.writeChapters)}
          />
        </InsetRow>

        <InsetRow label="随片字幕">
          <ToggleSwitch
            size="sm"
            checked={exporter.exportSrt}
            ariaLabel="同时导出 SRT"
            title="除成片外，另存一份与当前时间轴一致的 SRT 字幕文件"
            onclick={() => setExportSrt(!exporter.exportSrt)}
          />
        </InsetRow>
      </InsetGroup>
    {/if}
  </div>
{/if}

{#if scoped && copyMode}
  <p class="foot-note">
    仅封装按关键帧切片（{formatDuration(scopeLength)}）；要精确到帧请改用烧录或软字幕。
  </p>
{/if}

<style>
  /**
   * 「形式」字段：标签在上、控件占满整行。
   *
   * 与 `InsetRow` 的 padding 对齐（左右 16px），它替代了一行普通 row，
   * 所以下方第一条 row 的分隔线要自己补（`.ui-row` 的 `::before` 只处理 row 之间）。
   */
  .mode-field {
    position: relative;
    padding: 8px var(--sp-4) 12px;
  }
  .field-head {
    display: flex;
    align-items: center;
    gap: 5px;
    padding-bottom: var(--sp-2);
  }
  .field-label {
    font-size: var(--fs-ui);
    font-weight: 450;
    line-height: 18px;
    color: var(--ink);
  }
  .mode-field + :global(.ui-row)::before {
    content: '';
    position: absolute;
    top: 0;
    left: var(--sp-4);
    right: 0;
    height: 0.5px;
    background: var(--line-2);
    pointer-events: none;
  }

  .quality-block {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    padding: var(--sp-2) var(--sp-4) var(--sp-3);
  }
  .chips {
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: var(--sp-1);
  }
  /* R2：显式居中，不依赖 UA 默认值（.chip 是 grid item，inline-flex 不影响列宽） */
  .chip {
    appearance: none;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    text-align: center;
    line-height: 1;
    height: 26px;
    padding: 0 var(--sp-1);
    border: 1px solid var(--btn-line);
    border-radius: var(--rad-control);
    background: var(--raise);
    color: var(--ink-2);
    font: inherit;
    font-size: 11px;
    cursor: default;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .chip:hover:not(:disabled) {
    border-color: var(--btn-line-hover);
    color: var(--ink);
  }
  .chip.on {
    border-color: var(--accent);
    background: var(--accent-soft);
    color: var(--accent-text);
  }
  .chip:disabled {
    opacity: 0.5;
  }
  .slider-row {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
  }
  .slider {
    flex: 1 1 auto;
    min-width: 0;
    accent-color: var(--accent);
  }
  .num {
    min-width: 26px;
    text-align: right;
    font-size: 12px;
    font-weight: 550;
    color: var(--ink);
    font-variant-numeric: tabular-nums;
  }
  /* R3：技术读数必须有容器，不再孤零零挂在滑杆下方 */
  .meta-pill {
    align-self: flex-end;
    display: inline-flex;
    align-items: center;
    height: 18px;
    padding: 0 6px;
    border-radius: var(--rad-xs);
    background: var(--well);
    color: var(--ink-2);
    font-size: 10.5px;
    font-variant-numeric: tabular-nums;
  }
  .value {
    font-size: 11.5px;
    color: var(--ink-2);
    font-variant-numeric: tabular-nums;
  }
  .value-note {
    color: var(--ink-3);
    font-size: 11.5px;
  }
  .unit {
    color: var(--ink-3);
    font-size: 11px;
  }
  .bitrate {
    width: 68px;
    height: 24px;
    padding: 0 6px;
    border: 1px solid var(--btn-line);
    border-radius: var(--rad-control);
    background: var(--raise);
    color: var(--ink);
    font-size: 11.5px;
    text-align: right;
    font-variant-numeric: tabular-nums;
  }
  .mini {
    appearance: none;
    /* R2：显式居中 */
    display: inline-flex;
    align-items: center;
    justify-content: center;
    text-align: center;
    line-height: 1;
    height: 22px;
    padding: 0 var(--sp-2);
    border: 1px solid var(--btn-line);
    border-radius: var(--rad-control);
    background: var(--raise);
    color: var(--ink-2);
    font: inherit;
    font-size: 11px;
    cursor: default;
  }
  .mini:hover:not(:disabled) {
    border-color: var(--accent);
    color: var(--accent-text);
  }
  .mini:disabled {
    opacity: 0.5;
  }
  .advanced {
    margin-top: var(--sp-2);
  }
  .advanced-head {
    appearance: none;
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    width: 100%;
    /* R1：8px → 16px，与分组标题同一条基线（原来摘要贴着右边框） */
    min-height: 32px;
    padding: 6px var(--sp-4);
    border: 1px solid var(--btn-line);
    border-radius: var(--rad-control);
    background: var(--raise);
    color: var(--ink-2);
    font: inherit;
    font-size: 11.5px;
    text-align: left;
    cursor: default;
  }
  .advanced-head:hover {
    border-color: var(--btn-line-hover);
  }
  .advanced-title {
    color: var(--ink);
    flex: 0 0 auto;
  }
  .advanced-summary {
    margin-left: auto;
    /* ink-3 对比度太低，长摘要读不清；min-width:0 让 ellipsis 真的生效 */
    color: var(--ink-2);
    min-width: 0;
    font-size: 10.5px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .badge {
    padding: 0 var(--sp-1);
    border-radius: 3px;
    background: var(--accent-soft);
    color: var(--accent-text);
    font-size: 9px;
    font-weight: 700;
  }
  /* R2：图标旋转，几何中心稳定，不受字体基线影响 */
  .chev {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 12px;
    height: 12px;
    color: var(--ink-3);
    transition: transform 120ms ease;
  }
  .chev.open {
    transform: rotate(90deg);
  }
  .foot-note {
    margin: var(--sp-2) 0 0;
    color: var(--ink-3);
    font-size: 11px;
    line-height: 1.4;
  }
</style>
