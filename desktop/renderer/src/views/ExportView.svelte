<script lang="ts">
  /**
   * 交付页（Preview-First + Inspector）：
   * - 左侧主舞台（~58%）：暗室成片预览（整帧 / 字体特写）+ 顶部导出范围胶囊 + 底部规格与任务卡片
   * - 右侧检查器（356px）：顶部分段 [导出成片 | 字幕样式 | 字幕文件] + InsetGroup 参数 + 底部独立主按钮
   */
  import { onMount } from 'svelte';
  import Icon from '../components/Icon.svelte';
  import ClipScopePicker from '../components/ClipScopePicker.svelte';
  import {
    InfoTooltip,
    InsetGroup,
    InsetRow,
    MacButton,
    SegmentedControl,
    type SegmentOption,
  } from '../components/ui';
  import type { SubtitleStylePayload } from '../lib/api';
  import { pickVideoExportDir } from '../lib/mediaPath';
  import {
    app,
    applyExportStylePreset,
    cancelExport,
    exportCues,
    exporter,
    loadExportOptions,
    loadExportStyles,
    loadTranslations,
    refreshExportPlan,
    resetExportPanel,
    resetExportStyle,
    scheduleExportPlan,
    scheduleStylePreview,
    setExportChapters,
    setExportLang,
    setExportMode,
    setExportOutDir,
    setExportQuality,
    setExportResolution,
    setExportSrt,
    setExportTrack,
    setPreviewText,
    setPreviewZoom,
    setView,
    startExport,
    toast,
    updateExportStyle,
  } from '../lib/store.svelte';
  import { chapterCount } from '../lib/chapters.svelte';
  import { clipLength, clipSpan, formatRange } from '../lib/clipRange';
  import { formatBytes, formatDuration, tcShort } from '../lib/time';

  type InspectorTab = 'video' | 'style' | 'subtitle';

  let inspectorTab = $state<InspectorTab>('video');
  let subFormat = $state<'SRT' | 'ASS' | 'VTT' | 'TXT'>('SRT');
  let subTrack = $state<'source' | 'target' | 'both'>('source');
  let subLang = $state('zh-Hans');
  let lastSubtitle = $state('');
  let subBusy = $state(false);
  let mounted = false;

  const translationLangs = $derived(Object.keys(app.translations).sort());
  const hasTranslations = $derived(translationLangs.length > 0);
  const NO_TRANSLATION_HINT =
    '还没有译文轨：先到「双语翻译」生成并应用一版，这里才能选译文 / 双语。';
  const selectedTranslation = $derived(
    exporter.track === 'source' ? null : (app.translations[exporter.lang] ?? null),
  );

  function setMode(key: string) {
    setExportMode(key as 'burn' | 'soft' | 'copy');
  }
  function setResolution(key: string) {
    setExportResolution(key as 'source' | '2160p' | '1440p' | '1080p' | '720p' | '480p');
  }
  function setPreset(key: string) {
    setExportQuality(key as 'small' | 'balanced' | 'high' | 'ultra');
  }

  const plan = $derived(exporter.plan);
  const modesList = $derived(
    exporter.options?.modes ?? [
      { key: 'burn', label: '烧录硬字幕', hint: '字幕画进画面，全平台通用' },
      { key: 'soft', label: '软字幕 MP4', hint: '独立字幕轨，播放器可开关' },
      { key: 'copy', label: '仅封装', hint: '不重编码，几秒无损输出' },
    ],
  );
  const presetCards = $derived(
    exporter.options?.presets ?? [
      { key: 'small', label: '小', factor: 0.55, crf: 25, hint: '文件最小，适合发群或传网盘。' },
      { key: 'balanced', label: '甜点', factor: 1, crf: 21, hint: '速度、画质、体积的平衡点。' },
      { key: 'high', label: '高', factor: 1.6, crf: 18, hint: '保留更多纹理与暗部细节。' },
      { key: 'ultra', label: '极高', factor: 2.4, crf: 15, hint: '接近源画质的收藏档。' },
    ],
  );
  const resolutionList = $derived(
    exporter.options?.resolutions ?? [
      { key: 'source', label: '原始' },
      { key: '1080p', label: '1080p' },
      { key: '720p', label: '720p' },
      { key: '480p', label: '480p' },
    ],
  );
  const activePresetHint = $derived(
    presetCards.find((p) => p.key === exporter.preset)?.hint ?? '',
  );

  onMount(() => {
    mounted = true;
    void loadExportOptions();
    void loadExportStyles().then(() => scheduleStylePreview(80));
    void loadTranslations();
    if (!exporter.outDir) exporter.outDir = pickVideoExportDir(app.config);
    if (!exporter.plan) void refreshExportPlan();
    if (hasTranslations && !app.translations[app.trackLang]?.texts.length) {
      exporter.lang = translationLangs[0] ?? app.trackLang;
    } else {
      exporter.lang = app.trackLang;
    }
    if (app.track !== 'source' && app.translations[app.trackLang]?.texts.length) {
      exporter.track = app.track;
      subTrack = app.track;
    }
    subLang = exporter.lang;
    return () => {
      mounted = false;
    };
  });

  $effect(() => {
    const langs = translationLangs;
    if (!langs.length) return;
    if (!langs.includes(exporter.lang)) exporter.lang = langs[0];
    if (!langs.includes(subLang)) subLang = exporter.lang;
  });

  $effect(() => {
    void app.media?.id;
    void exporter.mode;
    void exporter.track;
    void exporter.resolution;
    void exporter.preset;
    void exporter.clip.start;
    void exporter.clip.end;
    if (mounted && app.connected) scheduleExportPlan();
  });

  $effect(() => {
    void app.media?.id;
    void exporter.mode;
    void exporter.track;
    void exporter.lang;
    void exporter.stylesLoaded;
    void subFormat;
    if (mounted && app.connected && showStyleEditor && exporter.stylesLoaded) {
      scheduleStylePreview(140);
    }
  });

  const burnMode = $derived(exporter.mode === 'burn');
  const showStyleEditor = $derived(burnMode || subFormat === 'ASS');
  const showBilingualStyle = $derived(
    exporter.track === 'both' || (subFormat === 'ASS' && subTrack === 'both'),
  );
  const estimated = $derived(
    plan ? `${formatBytes(plan.estimated_bytes)} · ${formatDuration(plan.estimated_seconds)}` : '—',
  );
  const outLabel = $derived(
    exporter.mode === 'copy'
      ? '不重编码 · 原始画质'
      : `${plan?.width ?? '—'}×${plan?.height ?? '—'} · ${((plan?.video_bitrate ?? 0) / 1_000_000).toFixed(1)} Mbps`,
  );
  const dockSummary = $derived.by(() => {
    if (inspectorTab === 'subtitle') {
      const trk = subTrack === 'both' ? '双语' : subTrack === 'target' ? '译文' : '原文';
      const cnt = scoped ? `${scopeSpan.count} 条` : `${app.cues.length} 条`;
      return `${subFormat} · ${trk} · ${cnt}`;
    }
    if (!app.media) return '字幕文件可随时导出 · 成片需先导入媒体';
    const modeLabel = modesList.find((m) => m.key === exporter.mode)?.label ?? '导出成片';
    const trackLabel =
      exporter.track === 'both' ? '双语' : exporter.track === 'target' ? '译文' : '原文';
    const spec =
      exporter.mode === 'copy'
        ? '无损封装'
        : `${plan?.width ? `${plan.height}p` : exporter.resolution} · ${presetCards.find((p) => p.key === exporter.preset)?.label ?? exporter.preset}`;
    return `${modeLabel} · ${trackLabel} · ${spec}${plan ? ` · ≈ ${estimated}` : ''}`;
  });

  const stylePresets = $derived(exporter.styles?.presets ?? []);
  const styleFonts = $derived(exporter.styles?.fonts ?? []);
  const styleWeights = $derived(
    exporter.styles?.weights ?? [
      { key: 'regular', label: '常规' },
      { key: 'medium', label: '中等' },
      { key: 'bold', label: '粗体' },
    ],
  );
  const styleRanges = $derived(
    exporter.styles?.ranges ?? {
      size: [0.7, 1.6] as [number, number],
      outline: [0, 2.4] as [number, number],
      margin: [1, 14] as [number, number],
      secondary_scale: [0.55, 1.1] as [number, number],
    },
  );
  const secScaleRange = $derived(styleRanges.secondary_scale ?? ([0.55, 1.1] as [number, number]));

  const scoped = $derived(exporter.clip.end > 0);
  const scopeSpan = $derived(clipSpan(app.cues, exporter.clip));
  const scopeLength = $derived(clipLength(exporter.clip, app.media?.duration || 0));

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

  const matchedPreset = $derived(
    stylePresets.find((preset) => styleMatches(preset.style))?.key ?? '',
  );

  function setWeight(key: string) {
    updateExportStyle({ weight: key as SubtitleStylePayload['weight'] });
  }
  function setPosition(key: 'bottom' | 'top') {
    updateExportStyle({ position: key });
  }

  async function chooseOutDir() {
    try {
      const picked = await window.kikusub.pickDirectory({
        title: '选择成片导出文件夹',
        defaultPath: exporter.outDir || pickVideoExportDir(app.config),
      });
      if (!picked) return;
      setExportOutDir(picked);
      await refreshExportPlan();
    } catch (err) {
      toast((err as Error).message, 'error');
    }
  }

  async function exportSubtitle() {
    if (!app.cues.length || subBusy) return;
    if (subTrack !== 'source' && !hasTranslations) {
      toast('还没有译文轨；先到「双语翻译」生成并应用一版', 'warn');
      return;
    }
    if (scoped && !scopeSpan.count) {
      toast('这个导出范围里没有字幕：换一个章节或时间点', 'warn');
      return;
    }
    subBusy = true;
    try {
      const res = await exportCues(subFormat, {
        track: subTrack,
        lang: subTrack === 'source' ? '' : subLang || app.trackLang,
        clipStart: scoped ? exporter.clip.start : 0,
        clipEnd: scoped ? exporter.clip.end : 0,
        clipLabel: scoped ? exporter.clip.label : '',
      });
      if (res) lastSubtitle = res.path;
    } finally {
      subBusy = false;
    }
  }

  function openResultDir() {
    const target = exporter.result?.path || exporter.outDir;
    if (target) void window.kikusub.openPath(target.replace(/\/[^/]+$/, ''));
  }

  function revealResult() {
    if (exporter.result?.path) window.kikusub.revealInFinder(exporter.result.path);
  }

  function again() {
    resetExportPanel({ record: true, keepOutDir: true });
    void refreshExportPlan();
  }

  const inspectorTabOptions: SegmentOption[] = [
    { id: 'exp-tab-video', value: 'video', label: '导出成片' },
    { id: 'exp-tab-style', value: 'style', label: '字幕样式' },
    { id: 'exp-tab-subtitle', value: 'subtitle', label: '字幕文件' },
  ];

  const zoomOptions: SegmentOption[] = [
    { value: 'frame', label: '整帧' },
    { value: 'zoom', label: '字体特写' },
  ];

  const modeOptions = $derived<SegmentOption[]>(
    modesList.map((m) => ({
      value: m.key,
      label: m.key === 'burn' ? '烧录硬字幕' : m.key === 'soft' ? '软字幕' : '仅封装',
      title: m.hint,
      disabled: exporter.running,
    })),
  );

  const videoTrackOptions = $derived<SegmentOption[]>([
    { value: 'source', label: '原文' },
    { value: 'target', label: '译文', disabled: !hasTranslations },
    { value: 'both', label: '双语', disabled: !hasTranslations },
  ]);

  const subTrackOptions = $derived<SegmentOption[]>([
    { value: 'source', label: '原文' },
    { value: 'target', label: '译文', disabled: !hasTranslations },
    { value: 'both', label: '双语', disabled: !hasTranslations },
  ]);

  const subFormatOptions: SegmentOption[] = [
    { value: 'SRT', label: 'SRT' },
    { value: 'ASS', label: 'ASS' },
    { value: 'VTT', label: 'VTT' },
    { value: 'TXT', label: 'TXT' },
  ];

  const resolutionOptions = $derived<SegmentOption[]>(
    resolutionList.map((r) => ({
      value: r.key,
      label: r.label,
      disabled: exporter.running || exporter.mode === 'copy',
    })),
  );

  const presetOptions = $derived<SegmentOption[]>(
    presetCards.map((p) => ({
      value: p.key,
      label: p.label,
      title: p.hint,
      disabled: exporter.running || exporter.mode === 'copy',
    })),
  );

  const weightOptions = $derived<SegmentOption[]>(
    styleWeights.map((w) => ({
      value: w.key,
      label: w.label,
      disabled: exporter.running,
    })),
  );

  const positionOptions = $derived<SegmentOption[]>([
    { value: 'bottom', label: '底部', disabled: exporter.running },
    { value: 'top', label: '顶部', disabled: exporter.running },
  ]);

  const rangeHintText = $derived(
    scoped
      ? `只导出 ${formatRange(exporter.clip)}，字幕与章节自动平移到 0 起。`
      : '全片导出 · 可选章节或起止时间仅导出该片段。',
  );
  const modeInfoText = $derived(modesList.map((m) => `${m.label}：${m.hint}`).join('；'));
</script>

<div class="export-view">
  <!-- 左侧主舞台（Preview-First） -->
  <section class="export-stage">
    <div class="stage-bar range-row">
      <div class="range-left">
        <ClipScopePicker compact label="导出范围" showCounts={false} disabled={exporter.running} />
        <span class="cue-count">
          {scoped ? `${scopeSpan.count} / ${app.cues.length} 条` : `${app.cues.length} 条`}
        </span>
        <InfoTooltip text={rangeHintText} placement="bottom" label="导出范围说明" />
      </div>
      <div class="stage-nav">
        <MacButton variant="ghost" size="sm" onclick={() => setView('report')} title="查看本次转写的任务详报">
          <Icon name="doc" size={12} />任务详报
        </MacButton>
        <MacButton variant="ghost" size="sm" onclick={() => setView('review')}>
          <Icon name="listcheck" size={12} />回到核对台
        </MacButton>
      </div>
    </div>

    <div class="stage-monitor">
      <div class="monitor-top">
        <span class="monitor-title">成片预览</span>
        <span class="monitor-spec mono">
          {#if plan}
            {plan.width}×{plan.height} · {estimated}
          {:else if app.media}
            正在估算…
          {:else}
            未导入媒体
          {/if}
        </span>
        <div class="monitor-zoom">
          <SegmentedControl
            size="sm"
            value={exporter.previewZoom ? 'zoom' : 'frame'}
            options={zoomOptions}
            ariaLabel="预览视图"
            onchange={(v) => setPreviewZoom(v === 'zoom')}
          />
        </div>
      </div>

      <div class="preview-frame" class:busy={exporter.stylePreviewBusy} class:zoomed={exporter.previewZoom}>
        {#if !app.media}
          <div class="preview-empty-box">
            <Icon name="film" size={24} />
            <div class="preview-empty">先导入视频并完成转写，即可预览并导出成片。</div>
            <MacButton variant="primary" size="sm" onclick={() => setView('import')}>去导入</MacButton>
          </div>
        {:else if !showStyleEditor}
          <div class="preview-empty">
            {exporter.mode === 'copy'
              ? '仅封装模式保留原始画面与封装字幕轨'
              : '软字幕模式由播放器控制字体与样式'}
          </div>
        {:else if exporter.stylePreviewUrl}
          <img src={exporter.stylePreviewUrl} alt="烧录字幕样式预览" />
        {:else}
          <div class="preview-empty">正在准备预览…</div>
        {/if}

        {#if exporter.stylePreviewBusy && showStyleEditor && app.media}
          <span class="preview-badge">渲染中…</span>
        {/if}
      </div>

      {#if showStyleEditor && app.media}
        <div class="monitor-foot">
          <input
            class="preview-text"
            type="text"
            maxlength="120"
            placeholder="预览文字（留空用当前字幕第一条）"
            value={exporter.previewText}
            oninput={(e) => setPreviewText(e.currentTarget.value)}
            disabled={exporter.running}
          />
          <span class="preview-meta">
            {styleFonts.find((font) => font.key === exporter.style.font)?.label ?? '—'}
            · {styleWeights.find((weight) => weight.key === exporter.style.weight)?.label ?? ''}
          </span>
        </div>
      {/if}
    </div>

    <div class="stage-foot">
      {#if exporter.stylePreviewError}
        <div class="warn-text">{exporter.stylePreviewError}</div>
      {/if}

      {#if plan}
        <div class="spec-well metrics">
          <div class="spec-item">
            <span class="spec-k">输出规格</span>
            <b class="spec-v mono">{outLabel}</b>
          </div>
          <div class="spec-item">
            <span class="spec-k">预计体积与耗时</span>
            <b class="spec-v mono">{estimated}</b>
          </div>
          {#if scoped}
            <div class="spec-item">
              <span class="spec-k">片段时长</span>
              <b class="spec-v mono">
                {formatDuration(Math.max(0, exporter.clip.end - exporter.clip.start))} ·
                {tcShort(exporter.clip.start)} → {tcShort(exporter.clip.end)}
              </b>
            </div>
          {/if}
        </div>
        {#if plan.container === 'mkv' || plan.warnings.length}
          <div class="plan-warns">
            {#if plan.container === 'mkv'}
              <span class="warn-text">MKV 容器输出</span>
            {/if}
            {#each plan.warnings as warning (warning)}
              <span class="warn-text">{warning}</span>
            {/each}
          </div>
        {/if}
      {:else if exporter.planLoading}
        <div class="spec-well muted">正在估算输出…</div>
      {:else if exporter.planError}
        <div class="spec-well warn-text">{exporter.planError}</div>
      {/if}

      {#if exporter.running}
        <div class="run-card">
          <div class="run-top">
            <span class="spin"></span>
            <b>{exporter.stage || '正在导出…'}</b>
            <span class="run-pct">{exporter.progress}%</span>
          </div>
          <div class="run-bar"><i style="width:{Math.max(2, exporter.progress)}%"></i></div>
          <div class="run-meta">
            <span>已处理 {formatDuration(exporter.outS)} / {formatDuration(plan?.duration ?? 0)}</span>
            {#if exporter.speed}<span>{exporter.speed}</span>{/if}
            <div class="spacer"></div>
            <MacButton
              variant="ghost"
              size="sm"
              onclick={cancelExport}
              disabled={exporter.stage === '正在停止导出…'}
            >
              {exporter.stage === '正在停止导出…' ? '停止中…' : '取消'}
            </MacButton>
          </div>
        </div>
      {:else if exporter.result}
        <div class="done-card">
          <div class="done-top">
            <span class="done-ico"><Icon name="check" size={12} /></span>
            <b>导出完成</b>
            <span class="done-meta">
              {formatBytes(exporter.result.size)} · {exporter.result.width}×{exporter.result.height} ·
              {exporter.result.elapsed.toFixed(1)}s
            </span>
          </div>
          <div class="done-path mono" title={exporter.result.path}>{exporter.result.name}</div>
          {#if exporter.result.srt_path}
            <div class="done-sub">字幕同时导出了：{exporter.result.srt_path.split('/').pop()}</div>
          {/if}
          <div class="done-actions">
            <MacButton variant="secondary" size="sm" onclick={revealResult}>
              <Icon name="folder" size={11} />在访达中显示
            </MacButton>
            <MacButton variant="ghost" size="sm" onclick={openResultDir}>打开文件夹</MacButton>
            <MacButton variant="ghost" size="sm" onclick={() => setView('review')}>回到核对台</MacButton>
            <MacButton variant="ghost" size="sm" onclick={again}>重置</MacButton>
          </div>
        </div>
      {:else if exporter.error}
        <div class="err-card">
          <Icon name="warn" size={13} />
          <span>{exporter.error}</span>
        </div>
      {/if}
    </div>
  </section>

  <!-- 右侧固定宽度 macOS Inspector -->
  <aside class="export-inspector">
    <div class="inspector-head">
      <SegmentedControl
        block
        value={inspectorTab}
        options={inspectorTabOptions}
        ariaLabel="导出配置分类"
        onchange={(v) => (inspectorTab = v as InspectorTab)}
      />
    </div>

    <div class="inspector-body">
      {#if !hasTranslations}
        <p class="track-note" role="status">
          <Icon name="warn" size={12} />
          <span>{NO_TRANSLATION_HINT}</span>
          <MacButton variant="ghost" size="sm" onclick={() => setView('translate')}>
            去双语翻译
          </MacButton>
        </p>
      {/if}

      {#if inspectorTab === 'video'}
        <InsetGroup title="封装与字幕">
          <InsetRow label="形式" info={modeInfoText}>
            <SegmentedControl
              size="sm"
              value={exporter.mode}
              options={modeOptions}
              ariaLabel="导出形式"
              onchange={setMode}
            />
          </InsetRow>

          {#if scoped && exporter.mode === 'copy'}
            <div class="clip-copy-hint">
              <Icon name="warn" size={12} />
              <span>
                仅封装按关键帧切片，精切（严格 {formatDuration(scopeLength)}）请改用「烧录硬字幕」或「软字幕 MP4」。
              </span>
            </div>
          {/if}

          <InsetRow label="字幕轨">
            <SegmentedControl
              size="sm"
              value={exporter.track}
              options={videoTrackOptions}
              ariaLabel="成片字幕轨"
              onchange={(v) => setExportTrack(v as 'source' | 'target' | 'both')}
            />
          </InsetRow>

          {#if exporter.track !== 'source'}
            <InsetRow label="译文语种">
              <span class="insp-select-wrap">
                <select
                  class="insp-select"
                  value={exporter.lang}
                  onchange={(e) => setExportLang(e.currentTarget.value)}
                  title="选择译文语种"
                >
                  {#each translationLangs as lang (lang)}
                    <option value={lang}>{lang}</option>
                  {/each}
                </select>
                <span class="insp-select-chev"><Icon name="chevron-down" size={10} /></span>
              </span>
            </InsetRow>
          {/if}

          <InsetRow
            label="章节标记"
            sublabel={chapterCount() ? `${chapterCount()} 个` : '暂无'}
            info="按起点排序写入容器；IINA 等播放器可直接跳转。可在核对台右侧「章节」页签添加。"
          >
            <label class="chk">
              <input
                type="checkbox"
                checked={exporter.writeChapters && chapterCount() > 0}
                disabled={!chapterCount() || exporter.running}
                onchange={(e) => setExportChapters(e.currentTarget.checked)}
              />
              <span class="chk-text">写入章节标记</span>
            </label>
          </InsetRow>

          <InsetRow label="随片字幕">
            <label class="chk">
              <input
                type="checkbox"
                checked={exporter.exportSrt}
                onchange={(e) => setExportSrt(e.currentTarget.checked)}
              />
              <span class="chk-text">同时导出 SRT</span>
            </label>
          </InsetRow>
        </InsetGroup>

        <InsetGroup title="画质与规格">
          <div class:dim={exporter.mode === 'copy'}>
            <InsetRow label="分辨率">
              {#if resolutionList.length <= 4}
                <SegmentedControl
                  size="sm"
                  value={exporter.resolution}
                  options={resolutionOptions}
                  ariaLabel="分辨率"
                  onchange={setResolution}
                />
              {:else}
                <span class="insp-select-wrap">
                  <select
                    class="insp-select"
                    value={exporter.resolution}
                    disabled={exporter.running || exporter.mode === 'copy'}
                    onchange={(e) => setResolution(e.currentTarget.value)}
                    aria-label="分辨率"
                  >
                    {#each resolutionList as res (res.key)}
                      <option value={res.key}>{res.label}</option>
                    {/each}
                  </select>
                  <span class="insp-select-chev"><Icon name="chevron-down" size={10} /></span>
                </span>
              {/if}
            </InsetRow>

            <InsetRow
              label="码率档位"
              info={exporter.mode === 'copy' ? '仅封装保持源画质' : activePresetHint}
            >
              <SegmentedControl
                size="sm"
                value={exporter.preset}
                options={presetOptions}
                ariaLabel="码率档位"
                onchange={setPreset}
              />
            </InsetRow>
          </div>
        </InsetGroup>

        <InsetGroup title="输出位置">
          <InsetRow label="目录">
            <span class="out-path mono" title={exporter.outDir}>{exporter.outDir || '—'}</span>
            <MacButton variant="secondary" size="sm" onclick={chooseOutDir} disabled={exporter.running}>
              更改
            </MacButton>
            <MacButton
              variant="ghost"
              size="sm"
              onclick={() => exporter.outDir && window.kikusub.openPath(exporter.outDir)}
            >
              打开
            </MacButton>
          </InsetRow>
        </InsetGroup>
      {:else if inspectorTab === 'style'}
        {#if !showStyleEditor}
          <InsetGroup>
            <div class="style-disabled-note">
              <span>当前成片模式不烧录字幕；切至「烧录硬字幕」或导出 ASS 即可调样式。</span>
              <MacButton variant="secondary" size="sm" onclick={() => setMode('burn')} disabled={exporter.running}>
                切至烧录硬字幕
              </MacButton>
            </div>
          </InsetGroup>
        {/if}

        <InsetGroup
          title="样式预设"
          description={burnMode ? '用于烧录硬字幕与 ASS 导出' : '用于 ASS 字幕导出（当前成片模式不烧录）'}
        >
          {#snippet headerAction()}
            <MacButton variant="ghost" size="sm" onclick={resetExportStyle} disabled={exporter.running}>
              恢复默认
            </MacButton>
          {/snippet}
          <div class="preset-grid">
            {#each stylePresets as preset (preset.key)}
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

        <InsetGroup title="字体与排版">
          <InsetRow label="字体" compact>
            <span class="insp-select-wrap">
              <select
                id="style-font"
                class="insp-select"
                value={exporter.style.font}
                onchange={(e) => updateExportStyle({ font: e.currentTarget.value })}
                disabled={exporter.running}
              >
                {#each styleFonts as font (font.key)}
                  <option value={font.key} disabled={!font.available}>
                    {font.label}{font.available ? '' : '（不可用）'}
                  </option>
                {/each}
              </select>
              <span class="insp-select-chev"><Icon name="chevron-down" size={10} /></span>
            </span>
          </InsetRow>

          <InsetRow label="字重" compact>
            <SegmentedControl
              size="sm"
              value={exporter.style.weight}
              options={weightOptions}
              ariaLabel="字重"
              onchange={setWeight}
            />
          </InsetRow>

          <InsetRow label="字号" compact>
            <input
              class="slider"
              type="range"
              min={styleRanges.size[0]}
              max={styleRanges.size[1]}
              step="0.02"
              value={exporter.style.size}
              oninput={(e) => updateExportStyle({ size: Number(e.currentTarget.value) })}
              disabled={exporter.running}
            />
            <span class="num mono">{Math.round(exporter.style.size * 100)}%</span>
          </InsetRow>

          <InsetRow label="描边" compact>
            <input
              class="slider"
              type="range"
              min={styleRanges.outline[0]}
              max={styleRanges.outline[1]}
              step="0.05"
              value={exporter.style.outline}
              oninput={(e) => updateExportStyle({ outline: Number(e.currentTarget.value) })}
              disabled={exporter.running}
            />
            <span class="num mono">{Math.round(exporter.style.outline * 100)}%</span>
          </InsetRow>

          <InsetRow label="位置" compact>
            <SegmentedControl
              size="sm"
              value={exporter.style.position}
              options={positionOptions}
              ariaLabel="字幕位置"
              onchange={(v) => setPosition(v as 'bottom' | 'top')}
            />
          </InsetRow>

          <InsetRow label="边距" compact>
            <input
              class="slider"
              type="range"
              min={styleRanges.margin[0]}
              max={styleRanges.margin[1]}
              step="0.1"
              value={exporter.style.margin}
              oninput={(e) => updateExportStyle({ margin: Number(e.currentTarget.value) })}
              disabled={exporter.running}
            />
            <span class="num mono">{exporter.style.margin.toFixed(1)}%</span>
          </InsetRow>

          <InsetRow label="阴影" compact>
            <label class="chk">
              <input
                type="checkbox"
                checked={exporter.style.shadow}
                onchange={(e) => updateExportStyle({ shadow: e.currentTarget.checked })}
                disabled={exporter.running}
              />
              <span class="chk-text">启用阴影</span>
            </label>
          </InsetRow>
        </InsetGroup>

        <InsetGroup title="颜色与双语">
          <InsetRow label="主行 / 描边色" compact>
            <input
              class="color"
              type="color"
              title="主行颜色"
              aria-label="主行颜色"
              value={exporter.style.fill}
              oninput={(e) => updateExportStyle({ fill: e.currentTarget.value.toUpperCase() })}
              disabled={exporter.running}
            />
            <input
              class="color"
              type="color"
              title="描边颜色"
              aria-label="描边颜色"
              value={exporter.style.outline_color}
              oninput={(e) => updateExportStyle({ outline_color: e.currentTarget.value.toUpperCase() })}
              disabled={exporter.running}
            />
          </InsetRow>

          {#if showBilingualStyle}
            <InsetRow label="原文比例" compact>
              <input
                class="slider"
                type="range"
                min={secScaleRange[0]}
                max={secScaleRange[1]}
                step="0.02"
                value={exporter.style.secondary_scale ?? 0.78}
                oninput={(e) =>
                  updateExportStyle({ secondary_scale: Number(e.currentTarget.value) })}
                disabled={exporter.running}
              />
              <span class="num mono">{Math.round((exporter.style.secondary_scale ?? 0.78) * 100)}%</span>
            </InsetRow>

            <InsetRow label="原文颜色" compact>
              <input
                class="color"
                type="color"
                aria-label="原文颜色"
                value={exporter.style.secondary_fill ?? '#E6E6E6'}
                oninput={(e) =>
                  updateExportStyle({ secondary_fill: e.currentTarget.value.toUpperCase() })}
                disabled={exporter.running}
              />
            </InsetRow>
          {/if}
        </InsetGroup>

        {#if exporter.styles && !exporter.styles.fonts_ok}
          <div class="warn-text">{exporter.styles.font_error}</div>
        {:else if exporter.styleError}
          <div class="warn-text">{exporter.styleError}</div>
        {/if}
      {:else}
        <InsetGroup
          title="独立字幕导出"
          description={subFormat === 'ASS'
            ? 'ASS 保留字体、字号、描边与双语独立主副行样式，IINA / mpv / Aegisub 原生可读。'
            : '双语按官方双语 SRT 写法，同一时间轴下原文与译文各一条，译文缺失不留空行。'}
        >
          <InsetRow label="字幕轨">
            <SegmentedControl
              size="sm"
              value={subTrack}
              options={subTrackOptions}
              ariaLabel="字幕文件轨道"
              onchange={(v) => (subTrack = v as 'source' | 'target' | 'both')}
            />
          </InsetRow>

          <InsetRow label="文件格式">
            <SegmentedControl
              size="sm"
              value={subFormat}
              options={subFormatOptions}
              ariaLabel="字幕格式"
              onchange={(v) => (subFormat = v as 'SRT' | 'ASS' | 'VTT' | 'TXT')}
            />
          </InsetRow>

          {#if subTrack !== 'source'}
            <InsetRow label="译文语种">
              <span class="insp-select-wrap">
                <select class="insp-select" bind:value={subLang} title="字幕译文语种">
                  {#each translationLangs as lang (lang)}
                    <option value={lang}>{lang}</option>
                  {/each}
                </select>
                <span class="insp-select-chev"><Icon name="chevron-down" size={10} /></span>
              </span>
            </InsetRow>
          {/if}

          {#if lastSubtitle}
            <InsetRow label="最近导出">
              <MacButton
                variant="ghost"
                size="sm"
                class="path-link mono"
                title={lastSubtitle}
                onclick={() => window.kikusub.revealInFinder(lastSubtitle)}
              >
                {lastSubtitle.split('/').pop()}
              </MacButton>
            </InsetRow>
          {/if}
        </InsetGroup>
      {/if}
    </div>

    <div class="inspector-foot">
      <div class="foot-summary">{dockSummary}</div>
      <div class="actions">
        {#if inspectorTab === 'subtitle'}
          <MacButton
            variant="primary"
            size="lg"
            class="go-btn"
            onclick={exportSubtitle}
            disabled={!app.cues.length || subBusy || (scoped && !scopeSpan.count)}
          >
            <Icon name="export" size={13} />
            {subBusy ? '导出中…' : scoped ? '导出本段字幕' : '导出字幕'}
          </MacButton>
        {:else}
          <MacButton
            variant="primary"
            size="lg"
            class="go-btn"
            onclick={startExport}
            disabled={!app.media || exporter.running || !app.cues.length || (scoped && !scopeSpan.count) || (exporter.track !== 'source' && !selectedTranslation)}
          >
            <Icon name="export" size={13} />
            {exporter.running ? '导出中…' : exporter.result ? '再导一份' : '开始导出'}
          </MacButton>
        {/if}
      </div>
    </div>
  </aside>
</div>

<style>
  .export-view {
    flex: 1;
    min-height: 0;
    display: flex;
    overflow: hidden;
    background: var(--canvas);
  }

  /* 左侧预览主舞台 */
  .export-stage {
    flex: 1 1 58%;
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
    padding: var(--sp-4) var(--sp-5);
    overflow-y: auto;
  }
  .stage-bar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    flex-wrap: wrap;
    gap: var(--sp-2);
    min-width: 0;
  }
  .range-left {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    flex-wrap: wrap;
    min-width: 0;
  }
  .cue-count {
    font-size: 11.5px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }
  .stage-nav {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    flex: 0 0 auto;
  }

  .stage-monitor {
    flex: 1 1 auto;
    min-height: 280px;
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    padding: var(--sp-3);
    border-radius: var(--rad-card);
    background: var(--stage-bg);
    box-shadow:
      inset 0 0 0 1px var(--stage-frame),
      var(--shadow-video);
  }
  .monitor-top {
    display: flex;
    align-items: center;
    gap: var(--sp-3);
    min-width: 0;
  }
  .monitor-title {
    font-size: 12px;
    font-weight: 600;
    color: var(--hud-ink);
    white-space: nowrap;
  }
  .monitor-spec {
    font-size: 11px;
    color: var(--hud-ink-2);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .monitor-zoom {
    margin-left: auto;
    flex: 0 0 auto;
  }
  .preview-frame {
    position: relative;
    flex: 1 1 auto;
    min-height: 200px;
    aspect-ratio: 16 / 9;
    max-height: 100%;
    width: 100%;
    border-radius: var(--rad-control);
    overflow: hidden;
    background: var(--stage-bg);
    display: grid;
    place-items: center;
  }
  .preview-frame.zoomed {
    aspect-ratio: auto;
    min-height: 140px;
  }
  .preview-frame img {
    width: 100%;
    height: 100%;
    object-fit: contain;
    display: block;
    transition: opacity var(--dur) var(--ease);
  }
  .preview-frame.busy img {
    opacity: 0.65;
  }
  .preview-empty-box {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: var(--sp-3);
    color: var(--hud-ink-2);
    padding: var(--sp-4);
    text-align: center;
  }
  .preview-empty {
    font-size: 12px;
    color: var(--hud-ink-2);
    text-align: center;
    padding: var(--sp-3);
  }
  .preview-badge {
    position: absolute;
    right: var(--sp-2);
    top: var(--sp-2);
    font-size: 11px;
    padding: 2px var(--sp-2);
    border-radius: var(--rad-pill);
    background: var(--hud-bg);
    border: 1px solid var(--hud-border);
    color: var(--hud-ink);
  }
  .monitor-foot {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
  }
  .preview-text {
    flex: 1 1 auto;
    min-width: 0;
    border: 1px solid var(--hud-border);
    border-radius: var(--rad-control);
    background: rgba(255, 255, 255, 0.06);
    color: var(--hud-ink);
    font: inherit;
    font-size: 12px;
    height: 26px;
    padding: 0 var(--sp-2);
    outline: none;
  }
  .preview-text::placeholder {
    color: var(--hud-ink-2);
  }
  .preview-text:focus {
    border-color: var(--accent);
  }
  .preview-meta {
    font-size: 11px;
    color: var(--hud-ink-2);
    white-space: nowrap;
    font-variant-numeric: tabular-nums;
  }

  .stage-foot {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    flex: 0 0 auto;
  }
  .spec-well {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-3);
    background: var(--surface);
    box-shadow: var(--shadow-card);
    border-radius: var(--rad-card);
    padding: var(--sp-2) var(--sp-4);
    font-size: 12px;
  }
  .spec-well.muted {
    color: var(--ink-3);
  }
  .spec-item {
    display: flex;
    align-items: baseline;
    gap: var(--sp-2);
  }
  .spec-k {
    color: var(--ink-3);
    font-size: 11.5px;
  }
  .spec-v {
    color: var(--ink);
    font-weight: 550;
    font-variant-numeric: tabular-nums;
  }
  .plan-warns {
    display: flex;
    flex-wrap: wrap;
    gap: var(--sp-2);
  }

  /* 右侧 Inspector 检查器 */
  .export-inspector {
    width: 356px;
    flex: 0 0 356px;
    background: var(--bg-inspector);
    border-left: 1px solid var(--line);
    display: flex;
    flex-direction: column;
    min-height: 0;
  }
  .inspector-head {
    padding: var(--sp-3) var(--sp-3) var(--sp-2);
    border-bottom: 0.5px solid var(--line-2);
    flex: 0 0 auto;
  }
  .inspector-body {
    flex: 1 1 auto;
    min-height: 0;
    overflow-y: auto;
    padding: var(--sp-3);
    display: flex;
    flex-direction: column;
    gap: var(--sp-4);
  }
  .inspector-foot {
    flex: 0 0 auto;
    padding: var(--sp-3);
    border-top: 1px solid var(--line);
    background: var(--bg-inspector);
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
  .foot-summary {
    font-size: 11px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .actions {
    display: flex;
  }
  .actions :global(.go-btn) {
    width: 100%;
  }

  .track-note {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    margin: 0;
    padding: var(--sp-2) var(--sp-3);
    border-radius: var(--rad-control);
    background: var(--warn-soft);
    color: var(--warn);
    font-size: 11.5px;
    line-height: 16px;
  }
  .track-note span {
    flex: 1;
    min-width: 0;
  }

  .clip-copy-hint {
    display: flex;
    align-items: flex-start;
    gap: 6px;
    padding: var(--sp-2) var(--sp-4);
    border-top: 0.5px solid var(--line-2);
    background: var(--warn-soft);
    color: var(--warn);
    font-size: 11.5px;
    line-height: 16px;
  }

  .dim {
    opacity: 0.55;
  }

  .insp-select-wrap {
    position: relative;
    display: inline-flex;
    align-items: center;
  }
  .insp-select-chev {
    position: absolute;
    right: 7px;
    display: grid;
    place-items: center;
    color: var(--ink-3);
    pointer-events: none;
  }
  .insp-select {
    appearance: none;
    border: 1px solid var(--btn-line);
    border-radius: var(--rad-control);
    background: var(--raise);
    box-shadow: var(--shadow-btn);
    color: var(--ink);
    font: inherit;
    font-size: 12px;
    height: 26px;
    padding: 0 22px 0 var(--sp-2);
    max-width: 180px;
  }

  .chk {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-size: 12px;
    color: var(--ink-2);
    cursor: default;
  }
  .chk-text {
    white-space: nowrap;
  }

  .out-path {
    flex: 1 1 100px;
    min-width: 0;
    font-weight: 400;
    font-size: 11.5px;
    color: var(--ink-2);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    text-align: right;
  }
  .mono {
    font-family: var(--font-mono);
  }

  .style-disabled-note {
    display: flex;
    flex-direction: column;
    align-items: flex-start;
    gap: var(--sp-2);
    padding: var(--sp-3) var(--sp-4);
    font-size: 12px;
    color: var(--ink-2);
    line-height: 17px;
  }

  .preset-grid {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 6px;
    padding: var(--sp-3);
  }
  .style-preset {
    appearance: none;
    border: 0;
    border-radius: var(--rad-control);
    background: var(--well);
    padding: 6px var(--sp-2);
    text-align: center;
    color: var(--ink);
    font-size: 12px;
    font-weight: 500;
    cursor: default;
    transition: background var(--dur-fast) var(--ease);
  }
  .style-preset:hover:not(:disabled) {
    background: var(--well-hover);
  }
  .style-preset.on {
    background: var(--accent-soft);
    color: var(--accent-text);
    box-shadow: inset 0 0 0 1px var(--accent-line);
    font-weight: 600;
  }

  .slider {
    width: 110px;
    accent-color: var(--accent);
  }
  .num {
    font-size: 11px;
    color: var(--ink-2);
    min-width: 36px;
    text-align: right;
    font-variant-numeric: tabular-nums;
  }
  .color {
    width: 28px;
    height: 22px;
    padding: 1px;
    border: 1px solid var(--well-line);
    border-radius: var(--rad-xs);
    background: var(--well);
  }
  .inspector-body :global(.path-link) {
    max-width: 180px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    color: var(--accent-text);
  }

  .warn-text {
    font-size: 11.5px;
    color: var(--warn);
  }

  .run-card,
  .done-card,
  .err-card {
    border-radius: var(--rad-card);
    padding: var(--sp-3) var(--sp-4);
    background: var(--surface);
    box-shadow: var(--shadow-card);
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
  .done-card {
    background: var(--success-soft);
    box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--success) 32%, transparent);
  }
  .err-card {
    flex-direction: row;
    align-items: center;
    background: var(--danger-soft);
    color: var(--danger);
    font-size: 12px;
  }
  .run-top,
  .done-top {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    font-size: 12.5px;
    color: var(--ink);
  }
  .run-pct {
    margin-left: auto;
    font-family: var(--font-mono);
    font-size: 12px;
    color: var(--accent-text);
    font-variant-numeric: tabular-nums;
  }
  .run-bar {
    height: 5px;
    border-radius: 3px;
    background: var(--well);
    overflow: hidden;
  }
  .run-bar i {
    display: block;
    height: 100%;
    background: var(--accent);
    transition: width 180ms linear;
  }
  .run-meta,
  .done-meta {
    font-size: 11px;
    color: var(--ink-2);
    font-variant-numeric: tabular-nums;
  }
  .run-meta {
    display: flex;
    align-items: center;
    gap: var(--sp-3);
  }
  .spacer {
    flex: 1;
  }
  .done-ico {
    width: 18px;
    height: 18px;
    border-radius: 50%;
    display: grid;
    place-items: center;
    background: var(--success);
    color: var(--on-accent);
  }
  .done-path {
    font-size: 12px;
    color: var(--ink);
    word-break: break-all;
  }
  .done-sub {
    font-size: 11.5px;
    color: var(--ink-2);
  }
  .done-actions {
    display: flex;
    gap: var(--sp-2);
    flex-wrap: wrap;
  }
  .spin {
    width: 12px;
    height: 12px;
    border-radius: 50%;
    border: 2px solid var(--accent-soft);
    border-top-color: var(--accent);
    animation: spin 800ms linear infinite;
  }
  @keyframes spin {
    to {
      transform: rotate(360deg);
    }
  }

  @media (max-width: 960px) {
    .export-view {
      flex-direction: column;
      overflow-y: auto;
    }
    .export-stage {
      flex: none;
      overflow: visible;
    }
    .export-inspector {
      width: auto;
      flex: none;
      border-left: 0;
      border-top: 1px solid var(--line);
    }
  }
</style>
