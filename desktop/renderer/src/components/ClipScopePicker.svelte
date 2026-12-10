<script lang="ts">
  /**
   * 「处理范围 / 导出范围」选择器：润色、翻译、导出三处共用同一个组件。
   *
   * 范围本身只有一份状态（`store.exporter.clip`，进统一历史）：在润色页选了
   * 「章节1」，切到翻译页 / 导出页看到的还是它；在章节面板点「仅处理此片段」
   * 也是写同一份。这里只做三件事：
   *
   * 1. 列出**带 end 的区间章节**（时刻点不单独成项，否则「章节1」会被拆碎）；
   * 2. 自定义起止时间（`mm:ss` / `h:mm:ss` / 纯秒数都接受）；
   * 3. 显示命中条数（`291 / 899 条`）——与 `core.clip_range` 同一套边界规则。
   */
  import Icon from './Icon.svelte';
  import { chapters, loadChapters } from '../lib/chapters.svelte';
  import {
    FULL_CLIP,
    chapterScopeOptions,
    clipSpan,
    customScope,
    formatClock,
    matchedChapterId,
    normalizeClip,
    scopeForChapter,
    type ChapterScopeOption,
    type ClipScope,
  } from '../lib/clipRange';
  import { app, exporter, setExportClip } from '../lib/store.svelte';
  import { parseTimeInput } from '../lib/time';

  let {
    compact = false,
    label = '处理范围',
    showCounts = true,
    disabled = false,
    onDark = false,
  }: {
    /** 紧凑版：润色 / 翻译页顶栏用（单行、无大边框）。 */
    compact?: boolean;
    label?: string;
    showCounts?: boolean;
    disabled?: boolean;
    /**
     * 放在**暗色舞台**上时开（2026-12 · P4-2：导出页把它搬进了监看卡的卡片头）。
     *
     * 卡片头是深色底，而本组件默认用 `--ink-3`（浅色主题下是深灰），
     * 深底浅色主题下会**看不见**。开了这个开关改用 HUD 墨色。
     */
    onDark?: boolean;
  } = $props();

  const duration = $derived(app.media?.duration || 0);
  const options = $derived(chapterScopeOptions(chapters.marks, duration));
  const scope = $derived(exporter.clip);
  const span = $derived(clipSpan(app.cues, scope));
  const activeId = $derived(matchedChapterId(scope, options));
  const total = $derived(app.cues.length);

  /** 自定义输入框的草稿；只在「自定义」模式出现。 */
  let startText = $state('');
  let endText = $state('');
  let focusedField = $state<null | 'start' | 'end'>(null);

  $effect(() => {
    // 章节随影片保存：进入任一页面都把它读进来（换片后旧列表会被服务端清掉）。
    void app.media?.id;
    void loadChapters();
  });

  $effect(() => {
    if (focusedField) return;
    startText = formatClock(scope.start);
    endText = scope.end > 0 ? formatClock(scope.end) : '';
  });

  const selectValue = $derived(
    !(scope.end > 0) ? 'full' : activeId ? `chapter:${activeId}` : 'custom',
  );

  function optionCaption(option: ChapterScopeOption): string {
    const base = `${option.title} · ${formatClock(option.start)} → ${formatClock(option.end)}`;
    const cov = option.coverage;
    if (!cov || !cov.cue_count) return base;
    const tr = cov.translated_count > 0 ? ` · 已译 ${cov.translated_count}` : '';
    return `${base}（${cov.cue_count} 条${tr}）`;
  }

  function applySelect(value: string) {
    if (disabled) return;
    if (value === 'full') {
      focusedField = null;
      setExportClip(FULL_CLIP);
      return;
    }
    if (value.startsWith('chapter:')) {
      const id = value.slice('chapter:'.length);
      const option = options.find((item) => item.id === id);
      if (!option) return;
      focusedField = null;
      setExportClip(scopeForChapter(option));
      return;
    }
    // 自定义：以当前范围起手，方便微调；当前是全片就从 0 开始
    focusedField = null;
    const base: ClipScope = scope.end > 0 ? scope : { start: 0, end: Math.min(120, duration || 120), label: '' };
    startText = formatClock(base.start);
    endText = base.end > 0 ? formatClock(base.end) : '';
  }

  function commitCustom() {
    if (disabled) return;
    const start = parseTimeInput(startText) ?? 0;
    const rawEnd = parseTimeInput(endText);
    const end = rawEnd === null ? Math.max(start, duration || start) : rawEnd;
    const next = normalizeClip(customScope(start, end), duration);
    if (!(next.end - next.start > 0)) return;
    focusedField = null;
    setExportClip(next);
  }

  function onCustomKey(event: KeyboardEvent) {
    if (event.key === 'Enter') {
      event.preventDefault();
      commitCustom();
    } else if (event.key === 'Escape') {
      event.preventDefault();
      focusedField = null;
    }
  }
</script>

<div class="clip-scope" class:compact class:on={scope.end > 0} class:on-dark={onDark} aria-label={label || '处理范围'}>
  {#if label}
    <span class="clip-label">{label}</span>
  {/if}
  <span class="clip-select-wrap">
    <select
      class="clip-select"
      value={selectValue}
      disabled={disabled}
      onchange={(event) => applySelect(event.currentTarget.value)}
      title="全片 / 区间章节 / 自定义起止时间；润色、翻译、导出共用这一份"
    >
      <option value="full">全片</option>
      {#each options as option (option.id)}
        <option value={`chapter:${option.id}`}>
          {optionCaption(option)}
        </option>
      {/each}
      <option value="custom">自定义起止时间</option>
    </select>
    <Icon name="chevrons-up-down" size={11} />
  </span>

  {#if selectValue === 'custom'}
    <span class="clip-custom">
      <input
        class="clip-time"
        type="text"
        bind:value={startText}
        onfocus={() => (focusedField = 'start')}
        onkeydown={onCustomKey}
        onblur={() => {
          focusedField = null;
          commitCustom();
        }}
        title="起点（mm:ss）"
        aria-label="片段起点"
        {disabled}
      />
      <span class="clip-arrow" aria-hidden="true">→</span>
      <input
        class="clip-time"
        type="text"
        bind:value={endText}
        onfocus={() => (focusedField = 'end')}
        onkeydown={onCustomKey}
        onblur={() => {
          focusedField = null;
          commitCustom();
        }}
        title="终点（mm:ss）；留空 = 片尾"
        aria-label="片段终点"
        {disabled}
      />
    </span>
  {/if}

  {#if showCounts && app.cues.length}
    <span class="clip-count" class:warn={scope.end > 0 && span.count === 0}>
      {#if scope.end > 0}
        命中 <b>{span.count}</b> / {total} 条
      {:else}
        共 <b>{total}</b> 条
      {/if}
    </span>
  {/if}

  {#if scope.end > 0 && span.count === 0}
    <span class="clip-warn">这个范围里没有字幕</span>
  {/if}
</div>

<style>
  .clip-scope {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    min-width: 0;
    flex-wrap: wrap;
    padding: 0;
    border: 0;
    background: transparent;
  }
  .clip-scope.compact {
    gap: 6px;
    /* 紧凑版是**一行**（导出页卡片头 / 润色页顶栏都是单行布局）：
       窄窗时不要把「标签 + 下拉 + 计数」折成三行。 */
    flex-wrap: nowrap;
  }
  .clip-label {
    font-size: 12px;
    color: var(--ink-3);
    white-space: nowrap;
    /* 空间不够时**标签先让位**：下拉框（当前值）比标签重要，不能被裁掉。 */
    flex: 0 1 auto;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .clip-select-wrap {
    position: relative;
    display: inline-flex;
    align-items: center;
    min-width: 0;
    /* 下拉框不缩：它是当前值，必须完整可读。 */
    flex: 0 0 auto;
  }
  .clip-select-wrap > :global(svg) {
    position: absolute;
    right: 8px;
    pointer-events: none;
    color: var(--ink-3);
  }
  .clip-select {
    appearance: none;
    -webkit-appearance: none;
    font: inherit;
    font-size: 12px;
    font-weight: 500;
    height: 26px;
    max-width: 300px;
    padding: 0 var(--sp-6) 0 10px;
    border-radius: var(--rad-control);
    border: 1px solid var(--btn-line);
    background: color-mix(in srgb, var(--well) 45%, var(--raise));
    box-shadow: var(--shadow-btn);
    color: var(--ink);
    cursor: default;
    transition: border-color var(--dur-fast) var(--ease), background var(--dur-fast) var(--ease),
      box-shadow var(--dur-fast) var(--ease);
  }
  .clip-select:hover:not(:disabled) {
    border-color: var(--btn-line-hover);
    background: var(--raise-hover);
  }
  .clip-select:focus-visible {
    outline: 2px solid var(--accent-ring);
    outline-offset: 1px;
  }
  .clip-scope.on .clip-select {
    border-color: var(--accent-line);
    background: var(--accent-soft);
    box-shadow: none;
    color: var(--accent-text);
    font-weight: 550;
  }
  .clip-scope.on .clip-select-wrap > :global(svg) {
    color: var(--accent-text);
  }
  .clip-custom {
    display: inline-flex;
    align-items: center;
    gap: 3px;
  }
  .clip-time {
    width: 64px;
    height: 26px;
    font: inherit;
    font-size: 12px;
    padding: 0 7px;
    border-radius: var(--rad-control);
    border: 1px solid var(--well-line);
    background: var(--well);
    color: var(--ink);
    font-variant-numeric: tabular-nums;
  }
  .clip-arrow {
    font-size: 11px;
    color: var(--ink-3);
  }
  .clip-count {
    font-size: 11.5px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
    flex: 0 1 auto;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .clip-count b {
    color: var(--ink);
  }
  .clip-count.warn b {
    color: var(--danger);
  }
  .clip-warn {
    font-size: 11.5px;
    color: var(--danger);
    white-space: nowrap;
  }

  /**
   * 暗底变体（`onDark`）：卡片头是深色舞台，浅色主题下的深灰标签看不见。
   *
   * 只改**墨色**，不改控件皮肤（下拉框仍是浅底，这正是它该有的样子 ——
   * 一个浅色输入控件放在深底上是可读的）。
   */
  .clip-scope.on-dark .clip-label {
    color: var(--hud-ink-2);
  }
  .clip-scope.on-dark .clip-count {
    color: var(--hud-ink-2);
  }
  .clip-scope.on-dark .clip-count b {
    color: var(--hud-ink);
  }
  .clip-scope.on-dark .clip-warn {
    color: var(--danger);
  }
  .clip-scope.on-dark .clip-select-wrap > :global(svg) {
    color: var(--ink-3);
  }
</style>
