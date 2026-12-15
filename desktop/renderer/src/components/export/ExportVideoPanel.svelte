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
  import ExportPresetBar from './ExportPresetBar.svelte';
  import ExportStyleInline from './ExportStyleInline.svelte';
  import { chapters } from '../../lib/chapters.svelte';
  import type {
    ExportAspect,
    ExportCodec,
    ExportColorSpace,
    ExportEncoderEngine,
    ExportFitMode,
    ExportPerformance,
    ExportPreset,
    ExportRateControl,
  } from '../../lib/api';
  import { estimateState } from '../../lib/estimateState.svelte';
  import { bitrateLabel, exportEncoderEngineLabel, exportModeHint } from '../../lib/exportLabels';
  import { estimateExportSize } from '../../lib/exportEstimate.svelte';
  import { PRESET_QUALITY } from '../../lib/exportPresets';
  import {
    setExportAudioCodec,
    setExportAudioTrack,
    setExportCfr,
    setExportContainer,
    setExportFpsMode,
    setExportBitrate,
    setExportBitrateRatio,
    setExportCodec,
    setExportEngine,
    setExportPerformance,
    setExportQuality,
    setExportQualityPreset,
    setExportRateControl,
  } from '../../lib/exportRateControl.svelte';
  import {
    app,
    exporter,
    setExportAspect,
    setExportChapters,
    setExportColorSpace,
    setExportFitMode,
    setExportLang,
    setExportMode,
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
      encoder_label?: string;
      encoder_engine?: string;
      encoder_requested?: string;
      bitrate_health?: 'low' | 'ok' | 'high';
      bitrate_hint?: string;
      source_video_bitrate?: number;
      safe_min_kbps?: number;
      safe_max_kbps?: number;
      /** 静态封面（D4）：纯音频 + 封面图，后端按静止画面管线编码。 */
      is_still_image?: boolean;
      still_fps?: number;
      quality_tier?: string;
      ten_bit?: boolean;
      vt_spatial_aq?: boolean;
      source?: {
        width: number;
        height: number;
        video_bitrate?: number;
        /** 全部音轨（E9）：多音轨时才露出「音轨」选择行。 */
        audio_streams?: { index: number; codec: string; lang: string; title: string; channels: number }[];
      };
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
  let engineList = $derived(options?.encoder_engines ?? []);
  let fpsModes = $derived(
    options?.fps_modes ?? [
      { key: 'source', label: '与源相同', hint: '不改帧率' },
      { key: 'cap_30', label: '最高 30', hint: '高于 30fps 时降到 30' },
      { key: 'cap_24', label: '最高 24', hint: '高于 24fps 时降到 24' },
      { key: '30', label: '固定 30', hint: '一律 30fps' },
      { key: '60', label: '固定 60', hint: '一律 60fps' },
    ],
  );
  let containerList = $derived(
    options?.containers ?? [
      { key: 'auto', label: '自动', hint: '' },
      { key: 'mp4', label: 'MP4', hint: '' },
      { key: 'mkv', label: 'MKV', hint: '' },
    ],
  );
  let audioCodecList = $derived(
    options?.audio_codecs ?? [
      { key: 'auto', label: '自动', hint: '' },
      { key: 'aac192', label: 'AAC 192k', hint: '' },
      { key: 'aac128', label: 'AAC 128k', hint: '' },
      { key: 'none', label: '不要音频', hint: '' },
    ],
  );
  /** 源片音轨清单：只有 ≥2 条时才露出「音轨」行（单音轨影片界面零增量）。 */
  const audioStreams = $derived(plan?.source?.audio_streams ?? []);
  const audioTrackOptions = $derived.by(() => {
    const base = options?.audio_tracks ?? [
      { key: 'auto', label: '主音轨', hint: '' },
      { key: 'all', label: '全部音轨', hint: '' },
      { key: 'none', label: '无音轨', hint: '' },
    ];
    // 每条真实音轨也给一个选项：`#2 日本語 AAC 2ch`
    const extra = audioStreams.map((stream) => ({
      key: String(stream.index),
      label: `#${stream.index + 1} ${[stream.title, stream.lang, stream.codec?.toUpperCase()].filter(Boolean).join(' ')}`.trim(),
      hint: `${stream.channels || '?'} 声道`,
    }));
    return [...base.filter((item) => item.key !== 'all'), ...extra, base.find((item) => item.key === 'all')!]
      .filter(Boolean)
      .map((item) => ({ value: item.key, label: item.label }));
  });

  /** 静态封面（D4）：纯音频 + 封面图，后端会按静止画面管线编码。 */
  const stillMode = $derived(plan?.is_still_image === true);
  /**
   * 静态封面的帧率选项：10fps 是实测最优（1080p 仅 103–313 kbps、17–18× 速度），
   * 24/30 留给「平台硬性要求」的场景，5fps 给极小体积。
   */
  const STILL_FPS_MODES = [
    { key: 'source', label: '自动 10', hint: '静止画面推荐：10fps + 10 秒 GOP，码率最低' },
    { key: '5', label: '5', hint: '体积极小；字幕起止误差约 ±100ms' },
    { key: '15', label: '15', hint: '折中档' },
    { key: '24', label: '24', hint: '部分剪辑软件 / 平台要求 24fps' },
    { key: '30', label: '30', hint: '平台兼容性最好，体积约 3 倍' },
  ];
  const activeFpsModes = $derived(stillMode ? STILL_FPS_MODES : fpsModes);

  // 静态封面必须编码视频流：如果此前停在「仅封装」，自动切回「烧录硬字幕」。
  $effect(() => {
    if (stillMode && exporter.mode === 'copy') setExportMode('burn');
  });

  /**
   * 静态封面的分辨率默认「原始」：画框已经按封面比例贴合，输出尺寸就该等于封面
   * 偶化后的真实尺寸（1600×1200 就出 1600×1200）。只在换片后自动做一次，
   * 之后用户手动选 1080p 不会被抢回去。
   */
  let stillAutoResolution = '';
  $effect(() => {
    const id = app.media?.id ?? '';
    if (!stillMode || !id || stillAutoResolution === id) return;
    stillAutoResolution = id;
    if (exporter.resolution !== 'source') setExportResolution('source');
  });

  /** 折叠头 / 帧率行副标题：只在真的改帧率时才占位。 */
  const fpsSummary = $derived(
    exporter.fpsMode === 'source'
      ? undefined
      : `${activeFpsModes.find((item) => item.key === exporter.fpsMode)?.label ?? exporter.fpsMode}${exporter.cfr ? ' · CFR' : ''}`,
  );

  const burnMode = $derived(exporter.mode === 'burn');
  const copyMode = $derived(exporter.mode === 'copy');
  const qualityMode = $derived(exporter.rateControl === 'quality');
  const showFitRow = $derived(Boolean(plan?.aspect_changed || exporter.aspect !== 'source'));

  let modeOptions = $derived<SegmentOption[]>(
    modesList.map((m) => ({
      value: m.key,
      label: m.key === 'burn' ? '烧录硬字幕' : m.key === 'soft' ? '软字幕' : '仅封装',
      title: stillMode && m.key === 'copy' ? '静态封面需要编码视频流，不支持仅封装' : m.hint,
      hint: exportModeHint(m.key),
      disabled: exporter.running || (stillMode && m.key === 'copy'),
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
  let engineOptions = $derived<SegmentOption[]>(
    engineList.map((item) => ({
      value: item.key,
      label: item.label,
      title: item.hint,
      disabled: exporter.running,
    })),
  );
  let engineLabel = $derived(exportEncoderEngineLabel(exporter.engine));
  let activeEngineHint = $derived(
    engineList.find((item) => item.key === exporter.engine)?.hint ?? '',
  );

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
    parts.push(engineLabel);
    const aspect = aspectList.find((a) => a.key === exporter.aspect);
    parts.push(aspect?.label ?? '原比例');
    parts.push(perfList.find((p) => p.key === exporter.performance)?.label ?? '平衡');
    return parts.join(' · ');
  });

  /** 当前画质命中的感知档位（滑杆停在 38 时「标准均衡」跟着亮；±1 容差吸住整数步进）。 */
  let matchedPreset = $derived(
    presetList.find(
      (p) => Math.abs((PRESET_QUALITY[p.key as ExportPreset] ?? p.quality ?? -999) - exporter.quality) <= 1,
    )?.key ?? '',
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
  /**
   * 真实引擎 / 原生刻度胶囊：服务端 `encoder_label` 是唯一真源
   * （`H.265 硬编 · VT CQ 72 + 空间 AQ` / `H.264 软编 · CRF 21.5`）。
   * 前端绝不自己算 RF / CQ——两套公式一漂移，界面就和成片对不上。
   */
  let nativeHint = $derived.by(() => {
    const base =
      plan?.encoder_label || (plan?.crf ? `≈ RF ${plan.crf} · 硬编 CQ ${plan.vt_quality}` : '');
    if (!base) return '';
    return plan?.ten_bit ? `${base} · 10-bit` : base;
  });
  /** 首层只留「H.264 软编」这类短标签，CRF/CQ 数值收进悬停提示。 */
  let nativeShort = $derived(nativeHint.split(' · ')[0] || '');
  /** 原片视频码率（Mbps）：ABR 快捷档与防呆提示的参照。 */
  let sourceMbps = $derived(
    ((plan?.source_video_bitrate ?? plan?.source?.video_bitrate ?? 0) / 1_000_000) || 0,
  );
  let sourceResolution = $derived(
    plan?.source ? `${Math.min(plan.source.width, plan.source.height)}p` : '',
  );
  /** 没填码率 = 交给档位阶梯自动：显示服务端算出来的那个值，别让体积栏空着。 */
  let effectiveKbps = $derived(
    exporter.bitrateKbps || Math.round((plan?.video_bitrate ?? 0) / 1000),
  );

  /** 当前码率相对原片的倍数（0.7× / 1.0× / 1.25× 快捷档据此高亮）。 */
  let bitrateRatio = $derived(
    sourceMbps > 0 && effectiveKbps > 0 ? effectiveKbps / (sourceMbps * 1000) : 0,
  );
  const BITRATE_RATIOS: { ratio: number; label: string; hint: string }[] = [
    { ratio: 0.7, label: '原片 0.7×', hint: '省空间：体积约为原片七成，日常分享够用' },
    { ratio: 1.0, label: '原片 1.0×', hint: '保真推荐：与源片同码率，二压前最稳' },
    { ratio: 1.25, label: '原片 1.25×', hint: '防二压：给平台再压一次留出余量' },
  ];
  let bitrateLow = $derived(plan?.bitrate_health === 'low');
  let bitrateHigh = $derived(plan?.bitrate_health === 'high');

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

<!-- 预设卡（E4 / P5）：独立一张 surface 卡放在最顶部，不再塞进「导出成片」的
     InsetGroup 里——那里 0 padding 会让它贴边、和下方「形式」黏连。 -->
<ExportPresetBar />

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
    {#if stillMode}
      <div class="still-note">
        <Icon name="film" size={12} />
        <span>静态封面模式 · {plan?.still_fps ?? 10}fps / 10s GOP 低码率高清优化</span>
      </div>
    {/if}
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
              title={`${preset.label}：${preset.hint}`}
              disabled={exporter.running}
              onclick={() => setExportQualityPreset(preset.key as ExportPreset)}
            >
              {preset.label}
            </button>
          {/each}
        </div>
        <div class="slider-row">
          <input
            class="slider"
            type="range"
            min="1"
            max="100"
            step="1"
            value={exporter.quality}
            oninput={onQualityInput}
            disabled={exporter.running}
            aria-label="导出画质"
            title="安全带滑杆：最左 ≈ RF 25（保底清晰不糊），最右 ≈ RF 15.5（真实高画质），不再有马赛克档"
          />
          <output class="num mono">{exporter.quality}</output>
        </div>
        {#if nativeHint}
          <div
            class="meta-pill mono"
            title={`${nativeHint}${activeEngineHint ? ` · ${activeEngineHint}` : ''}`}
          >{nativeShort}</div>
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
          min={stillMode ? 80 : 300}
          max="100000"
          step={stillMode ? 50 : 100}
          value={exporter.bitrateKbps || ''}
          placeholder="自动"
          disabled={exporter.running}
          onchange={onBitrateInput}
          aria-label="平均码率（kbps）"
        />
        <span class="unit">kbps</span>
      </InsetRow>

      {#if sourceMbps > 0}
        <div class="ratio-row">
          <span class="ratio-src mono">原片 {sourceResolution} · {sourceMbps.toFixed(1)} Mbps</span>
          <div class="ratios">
            {#each BITRATE_RATIOS as item (item.ratio)}
              <button
                type="button"
                class="chip ratio"
                class:on={Math.abs(bitrateRatio - item.ratio) < 0.03}
                title={item.hint}
                disabled={exporter.running}
                onclick={() => setExportBitrateRatio(item.ratio, plan?.source_video_bitrate ?? 0)}
              >
                {item.label}
              </button>
            {/each}
          </div>
        </div>
      {/if}

      {#if bitrateLow || bitrateHigh}
        <div class="guard" class:low={bitrateLow}>
          <Icon name="warn" size={12} />
          <span class="guard-text">{plan?.bitrate_hint}</span>
          {#if bitrateLow && plan?.safe_min_kbps}
            <button
              type="button"
              class="mini"
              disabled={exporter.running}
              onclick={() => setExportBitrate(plan?.safe_min_kbps ?? 0)}
            >
              修正为 {bitrateLabel(plan?.safe_min_kbps ?? 0)}
            </button>
          {/if}
        </div>
      {/if}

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

        <!--
          容器（E9）：MKV 可封 ASS 样式软字幕（保留字体/描边/双语排版），
          MP4 兼容性最好但软字幕只能是 mov_text。默认「自动」= 旧行为。
        -->
        <InsetRow
          label="容器"
          info="MKV 能封 ASS 样式软字幕（字体/描边/双语排版完整保留）；MP4 兼容性最好但软字幕会丢样式。"
          sublabel={exporter.container === 'mkv' ? 'MKV · ASS 样式软字幕' : undefined}
          nowrap
        >
          <SelectControl
            selectClass="insp-select"
            value={exporter.container}
            disabled={exporter.running}
            onchange={(e) => setExportContainer(e.currentTarget.value)}
            ariaLabel="容器"
          >
            {#each containerList as item (item.key)}
              <option value={item.key}>{item.label}</option>
            {/each}
          </SelectControl>
        </InsetRow>

        {#if audioStreams.length > 1}
          <!-- 多音轨才露出：单音轨影片不占一行 -->
          <InsetRow label="音轨" info="双语影片常见「日语原声 + 国语配音」；默认只留主音轨。" nowrap>
            <SelectControl
              selectClass="insp-select"
              value={exporter.audioTrack}
              disabled={exporter.running}
              onchange={(e) => setExportAudioTrack(e.currentTarget.value)}
              ariaLabel="音轨选择"
            >
              {#each audioTrackOptions as item (item.value)}
                <option value={item.value}>{item.label}</option>
              {/each}
            </SelectControl>
          </InsetRow>
        {/if}

        <InsetRow label="音频" info="自动：源是 AAC/MP3/AC3 等可直接封装时直通（不损音质、不耗时）。" nowrap>
          <SelectControl
            selectClass="insp-select"
            value={exporter.audioCodec}
            disabled={exporter.running}
            onchange={(e) => setExportAudioCodec(e.currentTarget.value)}
            ariaLabel="音频编码"
          >
            {#each audioCodecList as item (item.key)}
              <option value={item.key}>{item.label}</option>
            {/each}
          </SelectControl>
        </InsetRow>

        <!--
          帧率（E8）：默认「与源相同」= 完全不碰，行为与旧版一致。
          只降不升的 `cap_*` 给 59.94fps 素材省体积；`cfr` 解决手机 VFR 烧字幕的尾段微漂。
        -->
        <InsetRow
          label="帧率"
          info="与源相同最安全；「最高 30 / 24」只降不升。改帧率会关闭硬件零拷贝（需重采样）。"
          sublabel={fpsSummary}
          nowrap
        >
          <SelectControl
            selectClass="insp-select"
            value={exporter.fpsMode}
            disabled={exporter.running}
            onchange={(e) => setExportFpsMode(e.currentTarget.value)}
            ariaLabel="帧率策略"
          >
            {#each activeFpsModes as item (item.key)}
              <option value={item.key}>{item.label}</option>
            {/each}
          </SelectControl>
        </InsetRow>

        <InsetRow label="固定帧率" info="勾选后时间基恒定（CFR）；手机可变帧率录屏烧硬字幕不再尾段微漂。">
          <ToggleSwitch
            checked={exporter.cfr}
            disabled={exporter.running}
            ariaLabel="固定帧率"
            onclick={() => setExportCfr(!exporter.cfr)}
          />
        </InsetRow>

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
          label="编码引擎"
          info={activeEngineHint}
          sublabel={plan?.pipeline_hint || undefined}
          nowrap
        >
          <SelectControl
            selectClass="insp-select"
            value={exporter.engine}
            disabled={exporter.running}
            onchange={(e) => setExportEngine((e.currentTarget as HTMLSelectElement).value as ExportEncoderEngine)}
            ariaLabel="编码引擎"
            title={activeEngineHint}
          >
            {#each engineList as item (item.key)}
              <option value={item.key}>{item.label}</option>
            {/each}
          </SelectControl>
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

  .still-note {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding: 5px var(--sp-3);
    margin: 0 var(--sp-2) var(--sp-1);
    border-radius: var(--rad-control);
    background: color-mix(in srgb, var(--accent) 10%, transparent);
    color: var(--ink-2);
    font-size: var(--fs-label);
  }
  .quality-block {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    padding: var(--sp-2) var(--sp-4) var(--sp-3);
  }
  /* 5 个感知档位排成 3 + 2 两行：348px 右栏里 4 字档名不会被截断。 */
  .chips {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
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
    font-size: var(--fs-label);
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
  /* ABR 快捷档：原片码率是唯一诚实的参照物，不再让用户对着裸数字瞎猜。 */
  .ratio-row {
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
    padding: 0 var(--sp-4) var(--sp-2);
  }
  .ratio-src {
    color: var(--ink-3);
    font-size: var(--fs-label);
    font-variant-numeric: tabular-nums;
  }
  .ratios {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: var(--sp-1);
  }
  .chip.ratio {
    height: 24px;
    font-size: var(--fs-label);
  }
  /* 防呆提示：过低 = 危险色（可一键修正），高于原片 = 柔和提醒（不拦人）。 */
  .guard {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    margin: 0 var(--sp-4) var(--sp-2);
    padding: var(--sp-1) var(--sp-2);
    border: 1px solid var(--warn);
    border-radius: var(--rad-control);
    background: var(--warn-soft);
    color: var(--ink);
    font-size: 11px;
    line-height: 1.35;
  }
  .guard.low {
    border-color: var(--danger);
    background: var(--danger-soft);
  }
  .guard :global(svg) {
    flex: 0 0 auto;
    color: var(--warn);
  }
  .guard.low :global(svg) {
    color: var(--danger);
  }
  .guard-text {
    flex: 1 1 auto;
    min-width: 0;
  }
  .guard .mini {
    flex: 0 0 auto;
    white-space: nowrap;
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
    font-size: var(--fs-label);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .badge {
    padding: 0 var(--sp-1);
    border-radius: 3px;
    background: var(--accent-soft);
    color: var(--accent-text);
    font-size: var(--fs-label);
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
