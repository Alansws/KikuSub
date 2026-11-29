<script lang="ts">
  /**
   * 交付页：字幕导出 + 成片导出（macOS 双栏工作台 + 底部固定执行栏）。
   *
   * 左侧放字幕文件与成片配置，右侧常驻 16:9 画面预览与实时估算，
   * 底部固定 Dock 常驻「开始导出」，1360×838 首屏即可完成全部核心配置并直达导出。
   */
  import { pickVideoExportDir } from '../lib/mediaPath';
  import { onMount } from 'svelte';
  import Icon from '../components/Icon.svelte';
  import ClipScopePicker from '../components/ClipScopePicker.svelte';
  import PageHeader from '../components/PageHeader.svelte';
  import type { SubtitleStylePayload } from '../lib/api';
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
    if (!app.media) return '字幕文件可随时导出 · 成片导出需先导入媒体';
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
</script>

<div class="export-view">
  <div class="export-scroll">
    <div class="export-wrap">
      <PageHeader
        title="导出"
        subtitle="字幕文件和成片导出共用当前时间轴与译文轨，不用再打开剪辑软件。"
      >
        <button class="btn soft" onclick={() => setView('report')} title="查看本次转写的任务详报">
          <Icon name="doc" size={11} />任务详报
        </button>
        <button class="btn soft" onclick={() => setView('review')}>
          <Icon name="listcheck" size={11} />回到核对台
        </button>
      </PageHeader>

      {#if !hasTranslations}
        <p class="track-note" role="status">
          <Icon name="warn" size={11} />
          <span>{NO_TRANSLATION_HINT}</span>
          <button class="btn soft sm accent" onclick={() => setView('translate')}>
            去双语翻译
          </button>
        </p>
      {/if}

      <div class="range-row">
        <ClipScopePicker label="导出范围" disabled={exporter.running} />
        <span class="range-hint">
          {#if scoped}
            只导出 {formatRange(exporter.clip)}，字幕与章节自动平移到 0 起。
          {:else}
            全片导出 · 选一段章节或起止时间即可只导出该片段。
          {/if}
        </span>
      </div>

      <div class="export-grid">
        <!-- 左栏：字幕交付 + 成片参数 -->
        <div class="export-left">
          <section class="sec subtitle-sec">
            <div class="sec-head">
              <div class="sec-title">字幕文件</div>
              <span class="cue-count">
                {scoped ? `${scopeSpan.count} / ${app.cues.length} 条` : `${app.cues.length} 条`}
              </span>
            </div>
            <div class="sub-row">
              <div class="seg">
                <button class:on={subTrack === 'source'} onclick={() => (subTrack = 'source')}>原文</button>
                <button class:on={subTrack === 'target'} onclick={() => (subTrack = 'target')} disabled={!hasTranslations}>
                  译文
                </button>
                <button class:on={subTrack === 'both'} onclick={() => (subTrack = 'both')} disabled={!hasTranslations}>
                  双语
                </button>
              </div>
              <select class="select" bind:value={subFormat} title="字幕格式">
                <option value="SRT">SRT</option>
                <option value="ASS">ASS（双语样式）</option>
                <option value="VTT">VTT</option>
                <option value="TXT">TXT</option>
              </select>
              {#if subTrack !== 'source'}
                <select class="select" bind:value={subLang} title="字幕译文语种">
                  {#each translationLangs as lang (lang)}
                    <option value={lang}>{lang}</option>
                  {/each}
                </select>
              {/if}
              <button
                class="btn primary"
                onclick={exportSubtitle}
                disabled={!app.cues.length || subBusy || (scoped && !scopeSpan.count)}
              >
                <Icon name="export" size={11} />{subBusy ? '导出中…' : scoped ? '导出本段字幕' : '导出字幕'}
              </button>
              {#if lastSubtitle}
                <button class="path-link mono" title={lastSubtitle} onclick={() => window.kikusub.revealInFinder(lastSubtitle)}>
                  最近：{lastSubtitle.split('/').pop()}
                </button>
              {/if}
            </div>
            <p class="sub-desc">
              {#if subFormat === 'ASS'}
                ASS 保留字体、字号、描边与双语独立主副行样式，IINA / mpv / Aegisub 原生可读。
              {:else}
                双语按官方双语 SRT 写法，同一时间轴下原文与译文各一条，译文缺失不留空行。
              {/if}
            </p>
          </section>

          <section class="sec">
            <div class="sec-head">
              <div class="sec-title">导出成片</div>
              {#if plan}
                <span class="estimate">≈ {estimated}</span>
              {/if}
            </div>

            {#if !app.media}
              <div class="empty-card">
                <Icon name="film" size={20} />
                <div>先导入视频并完成转写，才能导出成片。</div>
                <button class="btn primary" onclick={() => setView('import')}>去导入</button>
              </div>
            {:else}
              <div class="export-body">
                <div class="row">
                  <span class="row-label">形式</span>
                  <div class="mode-grid">
                    {#each modesList as mode (mode.key)}
                      <button
                        class="mode"
                        class:on={exporter.mode === mode.key}
                        onclick={() => setMode(mode.key)}
                        disabled={exporter.running}
                      >
                        <b>{mode.label}</b>
                        <span>{mode.hint}</span>
                      </button>
                    {/each}
                  </div>
                </div>

                {#if scoped && exporter.mode === 'copy'}
                  <div class="clip-copy-hint">
                    <Icon name="warn" size={11} />
                    <span>
                      仅封装按关键帧切片，精切（严格 {formatDuration(scopeLength)}）请改用「烧录硬字幕」或「软字幕 MP4」。
                    </span>
                  </div>
                {/if}

                <div class="row">
                  <span class="row-label">字幕轨</span>
                  <div class="seg">
                    <button class:on={exporter.track === 'source'} onclick={() => setExportTrack('source')}>
                      原文
                    </button>
                    <button class:on={exporter.track === 'target'} onclick={() => setExportTrack('target')} disabled={!hasTranslations}>
                      译文
                    </button>
                    <button class:on={exporter.track === 'both'} onclick={() => setExportTrack('both')} disabled={!hasTranslations}>
                      双语
                    </button>
                  </div>
                  {#if exporter.track !== 'source'}
                    <select
                      class="select"
                      value={exporter.lang}
                      onchange={(e) => setExportLang(e.currentTarget.value)}
                      title="选择译文语种"
                    >
                      {#each translationLangs as lang (lang)}
                        <option value={lang}>{lang}</option>
                      {/each}
                    </select>
                  {/if}
                  <div class="spacer"></div>
                  <label
                    class="chk"
                    title={chapterCount()
                      ? '按起点排序写入容器；IINA 等播放器可直接跳转。'
                      : '还没有章节标记：到核对台右侧「章节」页签添加'}
                  >
                    <input
                      type="checkbox"
                      checked={exporter.writeChapters && chapterCount() > 0}
                      disabled={!chapterCount() || exporter.running}
                      onchange={(e) => setExportChapters(e.currentTarget.checked)}
                    />
                    写入章节标记
                    <span class="chapter-count">{chapterCount() ? `${chapterCount()} 个` : '暂无'}</span>
                  </label>
                  <label class="chk">
                    <input
                      type="checkbox"
                      checked={exporter.exportSrt}
                      onchange={(e) => setExportSrt(e.currentTarget.checked)}
                    />
                    同时导出 SRT
                  </label>
                </div>

                <div class="row" class:dim={exporter.mode === 'copy'}>
                  <span class="row-label">规格</span>
                  <div class="seg">
                    {#each (exporter.options?.resolutions ?? [
                      { key: 'source', label: '原始' },
                      { key: '1080p', label: '1080p' },
                      { key: '720p', label: '720p' },
                      { key: '480p', label: '480p' },
                    ]) as res}
                      <button
                        class:on={exporter.resolution === res.key}
                        onclick={() => setResolution(res.key)}
                        disabled={exporter.running || exporter.mode === 'copy'}
                      >
                        {res.label}
                      </button>
                    {/each}
                  </div>
                  <div class="seg">
                    {#each presetCards as preset (preset.key)}
                      <button
                        class:on={exporter.preset === preset.key}
                        onclick={() => setPreset(preset.key)}
                        disabled={exporter.running || exporter.mode === 'copy'}
                        title={preset.hint}
                      >
                        {preset.label}
                      </button>
                    {/each}
                  </div>
                  {#if exporter.mode === 'copy'}
                    <span class="hint-text">仅封装保持源画质</span>
                  {:else if activePresetHint}
                    <span class="hint-text">{activePresetHint}</span>
                  {/if}
                </div>

                <div class="row">
                  <span class="row-label">输出位置</span>
                  <b class="out-path mono" title={exporter.outDir}>{exporter.outDir || '—'}</b>
                  <button class="btn tiny soft" onclick={chooseOutDir} disabled={exporter.running}>更改</button>
                  <button class="btn tiny ghost" onclick={() => exporter.outDir && window.kikusub.openPath(exporter.outDir)}>
                    打开
                  </button>
                </div>

                {#if showStyleEditor}
                  <div class="style-section">
                    <div class="style-head">
                      <span class="row-label">字幕样式</span>
                      <span class="hint-text">
                        {burnMode
                          ? '用于烧录硬字幕与 ASS 导出'
                          : '用于 ASS 字幕导出（当前成片模式不烧录）'}
                      </span>
                      <div class="spacer"></div>
                      <button class="btn tiny ghost" onclick={resetExportStyle} disabled={exporter.running}>
                        恢复默认
                      </button>
                    </div>

                    <div class="preset-grid">
                      {#each stylePresets as preset (preset.key)}
                        <button
                          class="style-preset"
                          class:on={matchedPreset === preset.key}
                          onclick={() => applyExportStylePreset(preset.key)}
                          disabled={exporter.running}
                          title={preset.hint}
                        >
                          <b>{preset.label}</b>
                        </button>
                      {/each}
                    </div>

                    <div class="style-controls">
                      <div class="style-row">
                        <label class="style-label" for="style-font">字体</label>
                        <select
                          id="style-font"
                          class="select compact"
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
                        <span class="style-label">字重</span>
                        <div class="seg small">
                          {#each styleWeights as weight (weight.key)}
                            <button
                              class:on={exporter.style.weight === weight.key}
                              onclick={() => setWeight(weight.key)}
                              disabled={exporter.running}
                            >
                              {weight.label}
                            </button>
                          {/each}
                        </div>
                      </div>

                      <div class="style-row">
                        <span class="style-label">字号</span>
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
                        <span class="style-label">描边</span>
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
                      </div>

                      <div class="style-row">
                        <span class="style-label">位置</span>
                        <div class="seg small">
                          <button
                            class:on={exporter.style.position === 'bottom'}
                            onclick={() => setPosition('bottom')}
                            disabled={exporter.running}
                          >
                            底部
                          </button>
                          <button
                            class:on={exporter.style.position === 'top'}
                            onclick={() => setPosition('top')}
                            disabled={exporter.running}
                          >
                            顶部
                          </button>
                        </div>
                        <span class="style-label">边距</span>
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
                        <label class="chk inline">
                          <input
                            type="checkbox"
                            checked={exporter.style.shadow}
                            onchange={(e) => updateExportStyle({ shadow: e.currentTarget.checked })}
                            disabled={exporter.running}
                          />
                          阴影
                        </label>
                      </div>

                      <div class="style-row">
                        <span class="style-label">主行色</span>
                        <input
                          class="color"
                          type="color"
                          value={exporter.style.fill}
                          oninput={(e) => updateExportStyle({ fill: e.currentTarget.value.toUpperCase() })}
                          disabled={exporter.running}
                        />
                        <span class="style-label">描边色</span>
                        <input
                          class="color"
                          type="color"
                          value={exporter.style.outline_color}
                          oninput={(e) => updateExportStyle({ outline_color: e.currentTarget.value.toUpperCase() })}
                          disabled={exporter.running}
                        />
                        {#if showBilingualStyle}
                          <span class="style-label">原文比例</span>
                          <input
                            class="slider short"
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
                          <span class="style-label">原文色</span>
                          <input
                            class="color"
                            type="color"
                            value={exporter.style.secondary_fill ?? '#E6E6E6'}
                            oninput={(e) =>
                              updateExportStyle({ secondary_fill: e.currentTarget.value.toUpperCase() })}
                            disabled={exporter.running}
                          />
                        {/if}
                      </div>

                      {#if exporter.styles && !exporter.styles.fonts_ok}
                        <span class="warn-text">{exporter.styles.font_error}</span>
                      {:else if exporter.styleError}
                        <span class="warn-text">{exporter.styleError}</span>
                      {/if}
                    </div>
                  </div>
                {/if}
              </div>
            {/if}
          </section>
        </div>

        <!-- 右栏：常驻画面预览 + 输出规格 + 任务状态 -->
        <aside class="export-right">
          <div class="preview-panel">
            <div class="preview-head">
              <span class="sec-title">成片预览</span>
              <div class="seg small">
                <button class:on={!exporter.previewZoom} onclick={() => setPreviewZoom(false)}>整帧</button>
                <button class:on={exporter.previewZoom} onclick={() => setPreviewZoom(true)}>字体特写</button>
              </div>
            </div>
            <div class="preview-frame" class:busy={exporter.stylePreviewBusy} class:zoomed={exporter.previewZoom}>
              {#if !showStyleEditor}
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
              {#if exporter.stylePreviewBusy && showStyleEditor}
                <span class="preview-badge">渲染中…</span>
              {/if}
            </div>
            {#if showStyleEditor}
              <input
                class="preview-text"
                type="text"
                maxlength="120"
                placeholder="预览文字（留空用当前字幕第一条）"
                value={exporter.previewText}
                oninput={(e) => setPreviewText(e.currentTarget.value)}
                disabled={exporter.running}
              />
              <div class="preview-foot">
                <span>
                  {styleFonts.find((font) => font.key === exporter.style.font)?.label ?? '—'}
                  · {styleWeights.find((weight) => weight.key === exporter.style.weight)?.label ?? ''}
                </span>
                <span>{plan ? `成片 ${plan.width}×${plan.height}` : ''}</span>
              </div>
              {#if exporter.stylePreviewError}
                <div class="warn-text">{exporter.stylePreviewError}</div>
              {/if}
            {/if}
          </div>

          {#if plan}
            <div class="spec-well metrics">
              <div class="spec-row"><span>输出规格</span><b class="mono">{outLabel}</b></div>
              <div class="spec-row"><span>预计体积与耗时</span><b class="mono">{estimated}</b></div>
              {#if scoped}
                <div class="spec-row">
                  <span>片段时长</span>
                  <b class="mono">
                    {formatDuration(Math.max(0, exporter.clip.end - exporter.clip.start))} ·
                    {tcShort(exporter.clip.start)} → {tcShort(exporter.clip.end)}
                  </b>
                </div>
              {/if}
              {#if plan.container === 'mkv'}
                <div class="warn-text">MKV 容器输出</div>
              {/if}
              {#each plan.warnings as warning (warning)}
                <div class="warn-text">{warning}</div>
              {/each}
            </div>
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
                <button
                  class="btn tiny ghost"
                  onclick={cancelExport}
                  disabled={exporter.stage === '正在停止导出…'}
                >
                  {exporter.stage === '正在停止导出…' ? '停止中…' : '取消'}
                </button>
              </div>
            </div>
          {:else if exporter.result}
            <div class="done-card">
              <div class="done-top">
                <span class="done-ico"><Icon name="check" size={13} /></span>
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
                <button class="btn tiny soft" onclick={revealResult}><Icon name="folder" size={11} />在访达中显示</button>
                <button class="btn tiny ghost" onclick={openResultDir}>打开文件夹</button>
                <button class="btn tiny ghost" onclick={again}>重置</button>
              </div>
            </div>
          {:else if exporter.error}
            <div class="err-card">
              <Icon name="warn" size={13} />
              <span>{exporter.error}</span>
            </div>
          {/if}
        </aside>
      </div>
    </div>
  </div>

  <!-- 底部固定执行栏：1360×838 首屏直达 -->
  <div class="export-dock">
    <div class="dock-inner">
      <div class="dock-summary">{dockSummary}</div>
      <div class="actions">
        <button
          class="btn primary go"
          onclick={startExport}
          disabled={!app.media || exporter.running || !app.cues.length || (scoped && !scopeSpan.count) || (exporter.track !== 'source' && !selectedTranslation)}
        >
          <Icon name="export" size={12} />
          {exporter.running ? '导出中…' : exporter.result ? '再导一份' : '开始导出'}
        </button>
      </div>
    </div>
  </div>
</div>

<style>
  .export-view {
    flex: 1;
    min-height: 0;
    display: flex;
    flex-direction: column;
    background: var(--canvas);
  }
  .export-scroll {
    flex: 1;
    min-height: 0;
    overflow-y: auto;
    padding: var(--sp-6) var(--sp-6) var(--sp-6);
    display: grid;
    grid-template-columns: minmax(0, var(--measure-page));
    justify-content: center;
    align-content: start;
  }
  .export-wrap {
    min-width: 0;
  }
  .export-grid {
    display: grid;
    grid-template-columns: minmax(0, 1fr) 368px;
    gap: var(--sp-6);
    align-items: start;
  }
  .export-left {
    min-width: 0;
  }
  .export-right {
    position: sticky;
    top: 0;
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
  }
  @media (max-width: 980px) {
    .export-grid {
      grid-template-columns: minmax(0, 1fr);
    }
    .export-right {
      position: static;
    }
  }

  .range-row {
    display: flex;
    align-items: center;
    gap: var(--sp-3);
    flex-wrap: wrap;
    padding: 0 0 var(--sp-3);
    min-width: 0;
  }
  .range-hint {
    font-size: var(--fs-ui);
    line-height: 18px;
    color: var(--ink-2);
    min-width: 0;
    flex: 1 1 260px;
  }
  .clip-copy-hint {
    display: flex;
    align-items: flex-start;
    gap: 6px;
    padding: 6px 9px;
    border-radius: 6px;
    background: var(--warn-soft);
    color: var(--warn);
    font-size: var(--fs-ui);
    line-height: 18px;
  }

  .sec {
    border-top: 1px solid var(--line);
    padding: var(--sp-4) 0 var(--sp-4);
  }
  .sec-head {
    display: flex;
    align-items: center;
    gap: var(--sp-3);
    margin-bottom: var(--sp-2);
  }
  .sec-title {
    font-size: var(--fs-sub);
    font-weight: 600;
    color: var(--ink);
  }
  .cue-count,
  .estimate {
    margin-left: auto;
    font-size: 12px;
    color: var(--text-3);
    font-variant-numeric: tabular-nums;
    flex: 0 0 auto;
  }
  .sub-row {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    flex-wrap: wrap;
  }
  .sub-desc {
    margin: 6px 0 0;
    font-size: 12px;
    color: var(--ink-3);
    line-height: 17px;
  }

  .seg {
    display: inline-flex;
    background: var(--well);
    border: 1px solid var(--line-2);
    border-radius: var(--rad-control);
    padding: 2px;
    gap: 2px;
    flex: 0 0 auto;
  }
  .seg button {
    appearance: none;
    border: 0;
    background: transparent;
    font: inherit;
    font-size: 12px;
    height: 24px;
    padding: 0 10px;
    border-radius: 4px;
    color: var(--text-2);
    cursor: default;
    transition: background var(--dur) var(--ease), color var(--dur) var(--ease);
  }
  .seg button:hover:not(:disabled):not(.on) {
    background: var(--fill);
    color: var(--text);
  }
  .seg button.on {
    background: var(--accent-soft);
    color: var(--accent-text);
    font-weight: 600;
    box-shadow: inset 0 0 0 1px var(--accent-line);
  }
  .seg button:disabled {
    opacity: 0.4;
  }
  .seg.small button {
    height: 22px;
    padding: 0 var(--sp-2);
    font-size: var(--fs-micro);
  }

  .select {
    appearance: none;
    border: 1px solid var(--well-line);
    border-radius: var(--rad-control);
    background: var(--well);
    color: var(--text);
    font: inherit;
    font-size: 12px;
    height: 28px;
    padding: 0 10px;
  }
  .select.compact {
    height: 26px;
    padding: 0 var(--sp-2);
  }

  .btn {
    appearance: none;
    border: 1px solid var(--btn-line);
    border-radius: var(--rad-control);
    background: var(--btn-bg);
    color: var(--text);
    font: inherit;
    font-size: 12.5px;
    height: 28px;
    padding: 0 var(--sp-3);
    display: inline-flex;
    align-items: center;
    gap: 5px;
    white-space: nowrap;
    cursor: default;
  }
  .btn:hover:not(:disabled) {
    background: var(--btn-hover);
  }
  .btn:disabled {
    opacity: 0.45;
  }
  .btn.primary {
    border-color: transparent;
    background: var(--accent);
    color: var(--on-accent);
  }
  .btn.primary:hover:not(:disabled) {
    background: var(--accent-hover);
  }
  .btn.soft {
    border-color: var(--well-line);
    background: var(--well);
    color: var(--text-2);
  }
  .btn.soft:hover:not(:disabled) {
    background: var(--well-hover);
    color: var(--text);
  }
  .btn.ghost {
    border-color: transparent;
    background: transparent;
    color: var(--text-2);
  }
  .btn.ghost:hover:not(:disabled) {
    background: var(--fill);
    color: var(--text);
  }
  .btn.soft.accent {
    background: var(--accent-soft);
    color: var(--accent-text);
    border-color: var(--accent-line);
  }
  .btn.sm,
  .btn.tiny {
    height: 24px;
    padding: 0 9px;
    font-size: 11.5px;
  }
  .btn.go {
    height: 32px;
    padding: 0 var(--sp-4);
    font-size: var(--fs-ui);
    font-weight: 500;
  }

  .track-note {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    margin: 0 0 var(--sp-3);
    padding: var(--sp-2) var(--sp-3);
    border-radius: 6px;
    background: var(--warn-soft);
    color: var(--warn);
    font-size: 12px;
    line-height: 18px;
  }
  .track-note span {
    flex: 1;
    min-width: 0;
  }

  .path-link {
    appearance: none;
    border: 0;
    background: transparent;
    color: var(--accent-text);
    font-size: 11.5px;
    padding: 2px var(--sp-1);
    max-width: 240px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    cursor: default;
  }
  .path-link:hover {
    text-decoration: underline;
  }
  .spacer {
    flex: 1;
  }

  .empty-card {
    border-radius: var(--rad-card);
    padding: var(--sp-6);
    background: var(--well);
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: var(--sp-3);
    color: var(--text-2);
    font-size: var(--fs-ui);
  }

  .export-body {
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
  }
  .row {
    display: flex;
    align-items: center;
    gap: var(--sp-3);
    flex-wrap: wrap;
  }
  .row.dim {
    opacity: 0.55;
  }
  .row-label {
    width: 60px;
    flex: 0 0 60px;
    font-size: 12px;
    color: var(--text-3);
  }
  .hint-text {
    font-size: 11.5px;
    color: var(--text-3);
  }

  .mode-grid {
    flex: 1;
    min-width: 0;
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: var(--sp-2);
  }
  .mode {
    appearance: none;
    border: 0;
    border-radius: 7px;
    background: var(--well);
    padding: var(--sp-2) 10px;
    text-align: left;
    display: flex;
    flex-direction: column;
    gap: 2px;
    color: var(--text);
    cursor: default;
    transition: background var(--dur) var(--ease);
  }
  .mode:hover:not(:disabled) {
    background: var(--well-hover);
  }
  .mode.on {
    background: var(--accent-soft);
    box-shadow: inset 0 0 0 1px var(--accent);
  }
  .mode b {
    font-size: 12.5px;
    font-weight: 600;
  }
  .mode.on b {
    color: var(--accent-text);
  }
  .mode span {
    font-size: var(--fs-micro);
    color: var(--text-2);
    line-height: 15px;
  }

  .chk {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-size: 12px;
    color: var(--text-2);
  }
  .chk.inline {
    margin-left: var(--sp-1);
  }
  .chapter-count {
    font-family: var(--font-mono);
    font-size: 11px;
    color: var(--ink-3);
  }

  .out-path {
    flex: 1;
    min-width: 140px;
    font-weight: 400;
    font-size: 11.5px;
    color: var(--text-2);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .mono {
    font-family: var(--font-mono);
  }

  /* 字幕样式区 */
  .style-section {
    border-top: 1px solid var(--line);
    padding-top: var(--sp-3);
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
  .style-head {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
  }
  .preset-grid {
    display: grid;
    grid-template-columns: repeat(6, minmax(0, 1fr));
    gap: 6px;
  }
  .style-preset {
    appearance: none;
    border: 0;
    border-radius: var(--rad-control);
    background: var(--well);
    padding: 6px var(--sp-2);
    text-align: center;
    color: var(--text);
    cursor: default;
    transition: background var(--dur) var(--ease);
  }
  .style-preset:hover:not(:disabled) {
    background: var(--well-hover);
  }
  .style-preset.on {
    background: var(--accent-soft);
    box-shadow: inset 0 0 0 1px var(--accent);
  }
  .style-preset b {
    font-size: 12px;
    font-weight: 500;
  }
  .style-preset.on b {
    color: var(--accent-text);
  }

  .style-controls {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    padding-top: var(--sp-1);
  }
  .style-row {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    flex-wrap: wrap;
  }
  .style-label {
    font-size: 12px;
    color: var(--text-3);
    min-width: 32px;
  }
  .slider {
    width: 100px;
    accent-color: var(--accent);
  }
  .slider.short {
    width: 72px;
  }
  .num {
    font-size: var(--fs-micro);
    color: var(--text-2);
    min-width: 38px;
  }
  .color {
    width: 26px;
    height: 22px;
    padding: 1px;
    border: 1px solid var(--well-line);
    border-radius: 4px;
    background: var(--well);
  }

  /* 右栏预览与规格 */
  .preview-panel {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
  .preview-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
  }
  .preview-frame {
    position: relative;
    aspect-ratio: 16 / 9;
    border-radius: var(--rad-video);
    overflow: hidden;
    background: var(--stage-bg);
    box-shadow:
      inset 0 0 0 1px var(--stage-line),
      var(--shadow-video);
    display: grid;
    place-items: center;
  }
  .preview-frame.zoomed {
    aspect-ratio: auto;
    min-height: 112px;
    max-height: 180px;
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
  .preview-empty {
    font-size: 12px;
    color: var(--stage-ink-3);
    padding: var(--sp-4);
    text-align: center;
  }
  .preview-badge {
    position: absolute;
    right: var(--sp-2);
    top: var(--sp-2);
    font-size: var(--fs-micro);
    padding: 2px 7px;
    border-radius: var(--rad-chip);
    background: var(--stage-scrim);
    color: var(--stage-ink);
  }
  .preview-text {
    border: 1px solid var(--well-line);
    border-radius: var(--rad-control);
    background: var(--well);
    color: var(--text);
    font: inherit;
    font-size: 12px;
    height: 28px;
    padding: 0 9px;
  }
  .preview-foot {
    display: flex;
    justify-content: space-between;
    gap: var(--sp-2);
    font-size: var(--fs-micro);
    color: var(--text-3);
  }

  .spec-well {
    background: var(--well);
    border-radius: var(--rad-card);
    padding: var(--sp-3);
    display: flex;
    flex-direction: column;
    gap: 6px;
    font-size: 12px;
  }
  .spec-well.muted {
    color: var(--text-3);
  }
  .spec-row {
    display: flex;
    justify-content: space-between;
    gap: var(--sp-2);
    color: var(--text-2);
  }
  .spec-row b {
    font-weight: 500;
    color: var(--text);
  }

  .warn-text {
    font-size: 11.5px;
    color: var(--warn);
  }

  .run-card,
  .done-card,
  .err-card {
    border-radius: var(--rad-card);
    padding: var(--sp-3);
    background: var(--well);
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
  .done-card {
    background: var(--ok-soft);
    box-shadow: inset 0 0 0 1px var(--ok-line);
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
  }
  .run-pct {
    margin-left: auto;
    font-family: var(--font-mono);
    font-size: 12px;
    color: var(--accent-text);
  }
  .run-bar {
    height: 5px;
    border-radius: 3px;
    background: var(--fill);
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
    font-size: var(--fs-micro);
    color: var(--text-2);
  }
  .run-meta {
    display: flex;
    align-items: center;
    gap: var(--sp-3);
  }
  .done-ico {
    width: 18px;
    height: 18px;
    border-radius: 50%;
    display: grid;
    place-items: center;
    background: var(--ok);
    color: #fff;
  }
  .done-path {
    font-size: 12px;
    color: var(--text);
    word-break: break-all;
  }
  .done-sub {
    font-size: 11.5px;
    color: var(--text-2);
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

  /* 底部固定执行栏 */
  .export-dock {
    flex: 0 0 auto;
    border-top: 1px solid var(--line);
    background: var(--bg-panel);
    padding: var(--sp-3) var(--sp-6);
    display: grid;
    grid-template-columns: minmax(0, var(--measure-page));
    justify-content: center;
  }
  .dock-inner {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-4);
  }
  .dock-summary {
    font-size: 12px;
    color: var(--text-2);
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .actions {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    flex: 0 0 auto;
  }
</style>
