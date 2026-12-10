<script lang="ts">
  /**
   * 「导出成片」页签（清单 §4.4 第一组 + 第三组）。
   *
   * 三层信息架构：
   * 1. 核心导出（常驻展开）：形式 / 字幕轨 / 规格 / 附加项；
   * 2. 字幕样式：`ExportStyleInline`，**仅 burn 时出现**；
   * 3. 画幅与高级编码：默认折叠，折叠头一行实时摘要。
   *
   * `copy` 模式直接收起整块画质参数，只留一行「无损原画复制，几秒完成」——
   * 那三个下拉在仅封装时本来就无效，摆在首屏只会让人以为能改。
   */
  import {
    InsetGroup,
    InsetRow,
    SegmentedControl,
    SelectControl,
    ToggleSwitch,
    type SegmentOption,
  } from '../ui';
  import ExportStyleInline from './ExportStyleInline.svelte';
  import { chapterCount, chapters } from '../../lib/chapters.svelte';
  import type {
    ExportAspect,
    ExportCodec,
    ExportColorSpace,
    ExportFitMode,
    ExportPerformance,
  } from '../../lib/api';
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
    setExportQuality,
    setExportResolution,
    setExportSrt,
    setExportTrack,
  } from '../../lib/store.svelte';
  import { formatDuration } from '../../lib/time';
  import { exportSpecLabel } from '../../lib/exportSpec';

  let {
    scoped = false,
    scopeLength = 0,
    hasTranslations = false,
    translationLangs = [],
    plan = null,
    planSpec = { estimated: '' },
    inspectorTab = 'video',
  }: {
    scoped?: boolean;
    scopeLength?: number;
    hasTranslations?: boolean;
    translationLangs?: string[];
    plan?: { aspect_changed?: boolean; pipeline_hint?: string; output_count?: number; duration: number } | null;
    planSpec?: { estimated: string };
    inspectorTab?: string;
  } = $props();

  const DETAIL_KEY = 'kikusub.exportAdvancedOpen';
  let advancedOpen = $state(
    typeof localStorage !== 'undefined' && localStorage.getItem(DETAIL_KEY) === '1',
  );
  let subFormat = 'SRT';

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

  const burnMode = $derived(exporter.mode === 'burn');
  const copyMode = $derived(exporter.mode === 'copy');
  const showFitRow = $derived(Boolean(plan?.aspect_changed || exporter.aspect !== 'source'));

  let modeOptions = $derived<SegmentOption[]>(
    modesList.map((m) => ({
      value: m.key,
      label: m.key === 'burn' ? '烧录硬字幕' : m.key === 'soft' ? '软字幕' : '仅封装',
      title: m.hint,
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
  let activePresetHint = $derived(
    presetList.find((p) => p.key === exporter.preset)?.hint ?? '',
  );
  let activeCodecHint = $derived(codecList.find((c) => c.key === exporter.codec)?.hint ?? '');
  let activeColorHint = $derived(
    colorSpaceList.find((c) => c.key === exporter.colorSpace)?.hint ?? '',
  );
  let activePerfHint = $derived(perfList.find((p) => p.key === exporter.performance)?.hint ?? '');
  let modeInfoText = $derived(modesList.map((m) => `${m.label}：${m.hint}`).join('；'));

  /** 折叠头的一行摘要：原比例 · H.265 · 自动色彩 · 平衡（+ HDR 徽标）。 */
  let advancedSummary = $derived.by(() => {
    const parts: string[] = [];
    const aspect = aspectList.find((a) => a.key === exporter.aspect);
    parts.push(aspect?.label ?? '原比例');
    if (exporter.aspect !== 'source') {
      const fit = fitModeList.find((f) => f.key === exporter.fitMode);
      if (fit) parts.push(fit.label);
    }
    parts.push(exporter.codec === 'hevc' ? 'H.265' : 'H.264');
    parts.push(colorSpaceList.find((c) => c.key === exporter.colorSpace)?.label ?? '自动色彩');
    parts.push(perfList.find((p) => p.key === exporter.performance)?.label ?? '平衡');
    return parts.join(' · ');
  });

  let showSoftCopyHint = $derived(
    exporter.mode === 'soft' && exporter.aspect === 'source' && exporter.resolution === 'source',
  );
</script>

<InsetGroup
  title="导出成片"
  description="章节标记按起点排序写入容器，IINA 等播放器可直接跳转（可在核对台右侧「章节」页签添加）。"
>
  <InsetRow label="形式" info={modeInfoText}>
    <SegmentedControl
      size="sm"
      value={exporter.mode}
      options={modeOptions}
      ariaLabel="导出形式"
      onchange={(v) => setExportMode(v as 'burn' | 'soft' | 'copy')}
    />
  </InsetRow>

  {#if scoped && copyMode}
    <div class="inline-hint">
      <span>
        仅封装按关键帧切片，精切（严格 {formatDuration(scopeLength)}）请改用「烧录硬字幕」或「软字幕」。
      </span>
    </div>
  {:else if showSoftCopyHint}
    <button type="button" class="inline-hint action" onclick={() => setExportMode('copy')}>
      只需加字幕不改画质？改用「仅封装」几秒无损出片
    </button>
  {/if}

  <InsetRow label="字幕轨">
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
      <span class="inline-note">无损原画复制，几秒完成；画幅 / 分辨率 / 编码在此模式下不生效</span>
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

    <InsetRow label="画质码率" info={activePresetHint} nowrap>
      <SelectControl
        selectClass="insp-select"
        value={exporter.preset}
        disabled={exporter.running}
        onchange={(e) => setExportQuality((e.currentTarget as HTMLSelectElement).value as 'small' | 'balanced' | 'high' | 'ultra')}
        ariaLabel="画质码率"
        title={activePresetHint}
      >
        {#each presetList as preset (preset.key)}
          <option value={preset.key}>{preset.label}</option>
        {/each}
      </SelectControl>
    </InsetRow>
  {/if}

  <InsetRow label="章节标记" sublabel={chapterCount() ? `${chapterCount()} 个` : '暂无'}>
    <ToggleSwitch
      size="sm"
      checked={exporter.writeChapters && chapterCount() > 0}
      disabled={!chapterCount() || exporter.running}
      ariaLabel="写入章节标记"
      title="按起点排序写入容器；IINA 等播放器可直接跳转"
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

{#if burnMode}
  <ExportStyleInline scope="burn" showBilingual={exporter.track === 'both'} />
{/if}

{#if !copyMode}
  <div class="advanced">
    <button type="button" class="advanced-head" aria-expanded={advancedOpen} onclick={toggleAdvanced}>
      <span class="chev" class:open={advancedOpen}>▸</span>
      <span class="advanced-title">高级设置</span>
      {#if app.media?.is_hdr}<span class="badge">HDR</span>{/if}
      <span class="advanced-summary mono">{advancedSummary}</span>
    </button>

    {#if advancedOpen}
      <InsetGroup
        title="画幅与编码"
        description="对标短视频平台发布规格；原比例会自动尊重 iPhone 竖屏旋转方向，绝不强拉横屏。分辨率按短边定档：9:16 竖屏选 1080p 输出 1080×1920。"
      >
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
      </InsetGroup>
    {/if}
  </div>
{/if}

{#if plan}
  <div class="spec-line mono">
    {exportSpecLabel(plan as never, exporter.codec, exporter.mode)} · {planSpec.estimated || '—'}
  </div>
{/if}

<style>
  .inline-hint {
    margin: 2px 0 6px;
    padding: var(--sp-1) var(--sp-2);
    border-radius: var(--rad-control);
    background: var(--well);
    color: var(--ink-2);
    font-size: 11px;
    line-height: 1.4;
  }
  .inline-hint.action {
    display: block;
    width: 100%;
    border: 1px solid var(--well-line);
    text-align: left;
    font: inherit;
    font-size: 11px;
    cursor: default;
  }
  .inline-hint.action:hover {
    border-color: var(--accent);
    color: var(--accent-text);
  }
  .inline-note {
    color: var(--ink-3);
    font-size: 11px;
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
    padding: 7px var(--sp-2);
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
    color: var(--ink-3);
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
  .chev {
    display: inline-block;
    font-size: 9px;
    transition: transform 120ms ease;
  }
  .chev.open {
    transform: rotate(90deg);
  }
  .spec-line {
    margin-top: var(--sp-2);
    color: var(--ink-3);
    font-size: 10.5px;
  }
</style>
