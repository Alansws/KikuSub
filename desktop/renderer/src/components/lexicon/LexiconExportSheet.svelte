<script lang="ts">
  /** 高级导出与离线进度同步弹窗（P5）：6 种范围 + 5 种格式（含交互 HTML / Anki TSV）+ HTML 主题/原声/体积预警 + 进度回流。 */
  import Icon from '../Icon.svelte';
  import { CheckBox, MacButton, ModalSheet, SegmentedControl, SelectControl, type SegmentOption } from '../ui';
  import {
    dueCardCount,
    exportLexiconSubset,
    importLexiconReviewProgress,
    lexicon,
    lexiconSourceOptions,
    visibleLexiconCards,
    type ExportSubsetResult,
  } from '../../lib/lexicon.svelte';
  import { buildFamilyTree } from '../../lib/lexiconFamily';
  import {
    estimateHtmlPackageBytes,
    formatExportBytes,
    parseReviewSyncPayload,
    resolveExportCardIds,
    selectExportCards,
    type ExportFormat,
    type ExportScope,
    type HtmlTheme,
  } from '../../lib/lexiconExport';
  import { toast } from '../../lib/store.svelte';

  let {
    open = $bindable(false),
  }: { open?: boolean } = $props();

  let scope = $state<ExportScope>('all');
  let format = $state<ExportFormat>('html');
  let htmlTheme = $state<HtmlTheme>('washi');
  let embedAudio = $state(true);
  let pickedFilm = $state('');
  let pickedFamily = $state('');
  let lastExport = $state<ExportSubsetResult | null>(null);
  let syncing = $state(false);
  let syncInput = $state<HTMLInputElement | null>(null);

  const visibleCards = $derived(visibleLexiconCards());
  const filmOptions = $derived(lexiconSourceOptions());
  const familyOptions = $derived(buildFamilyTree(lexicon.cards).families);
  const dueCount = $derived(dueCardCount());

  $effect(() => {
    if (!open) return;
    lastExport = null;
    if (lexicon.selecting && lexicon.selectedIds.length) scope = 'selected';
    else if (scope === 'selected' && !lexicon.selectedIds.length) scope = 'all';
    if (!pickedFilm && filmOptions.length) pickedFilm = filmOptions[0].source;
    if (!pickedFamily && familyOptions.length) pickedFamily = familyOptions[0].parent.id;
  });

  const scopeOptions = $derived<SegmentOption[]>([
    { value: 'all', label: `全部 ${lexicon.cards.length}` },
    ...(lexicon.selectedIds.length
      ? [{ value: 'selected', label: `已选 ${lexicon.selectedIds.length}` }]
      : []),
    { value: 'filtered', label: `当前筛选 ${visibleCards.length}` },
    { value: 'due', label: `今日到期 ${dueCount}` },
    ...(filmOptions.length ? [{ value: 'film', label: '按影片' }] : []),
    ...(familyOptions.length ? [{ value: 'family', label: '按词族' }] : []),
  ]);

  const formatOptions: SegmentOption[] = [
    { value: 'html', label: '交互 HTML', title: '零依赖单文件离线复习应用（含 4 种题型与词族）' },
    { value: 'anki_tsv', label: 'Anki TSV', title: 'Anki 原生制表符导入文件' },
    { value: 'json', label: 'JSON', title: '完整字段备份' },
    { value: 'csv', label: 'CSV', title: '表格软件' },
    { value: 'md', label: 'Markdown', title: 'Obsidian / Notion' },
  ];

  const themeOptions: SegmentOption[] = [
    { value: 'washi', label: '和纸手账', title: '暖米纸面 · 杂志辞典感（默认）' },
    { value: 'midnight', label: '暗夜护眼', title: '深炭黑画布 · 夜间专注刷词' },
    { value: 'studio', label: 'macOS 浅灰', title: '与 KikuSub 桌面端一致的浅灰景深' },
  ];

  const targetIds = $derived(
    resolveExportCardIds(lexicon.cards, {
      scope,
      filteredIds: visibleCards.map((card) => card.id),
      selectedIds: lexicon.selectedIds,
      film: pickedFilm,
      familyId: pickedFamily,
    }),
  );
  const targetCards = $derived(selectExportCards(lexicon.cards, targetIds));
  const estimate = $derived(estimateHtmlPackageBytes(targetCards, embedAudio));

  async function run() {
    const result = await exportLexiconSubset({
      ids: targetIds,
      format,
      html_theme: htmlTheme,
      embed_audio: embedAudio,
    });
    if (result) lastExport = result;
  }

  async function onPickProgressFile(event: Event) {
    const input = event.currentTarget as HTMLInputElement;
    const file = input.files?.[0];
    input.value = '';
    if (!file) return;
    syncing = true;
    try {
      const text = await file.text();
      const parsed = parseReviewSyncPayload(text);
      if (!parsed.ok) {
        toast(parsed.error, 'warn');
        return;
      }
      await importLexiconReviewProgress(parsed.records);
    } catch (err) {
      toast(`读取进度文件失败：${(err as Error).message}`, 'error');
    } finally {
      syncing = false;
    }
  }
</script>

<ModalSheet bind:open title="导出与离线复习同步" subtitle="正文只落磁盘（0600），绝不出 HTTP；支持单文件交互 HTML 与进度回流" width={600}>
  <div class="export-sheet" data-lex-export-sheet>
    <div class="export-block">
      <span class="export-label">导出范围</span>
      <SegmentedControl options={scopeOptions} value={scope} size="sm" ariaLabel="导出范围" onchange={(value) => (scope = value as ExportScope)} />
      {#if scope === 'film' && filmOptions.length}
        <SelectControl
          size="sm"
          value={pickedFilm}
          ariaLabel="选择导出影片"
          data-lex-export-film
          onchange={(e) => (pickedFilm = e.currentTarget.value)}
        >
          {#each filmOptions as option (option.source)}
            <option value={option.source}>{option.source}（{option.count} 张）</option>
          {/each}
        </SelectControl>
      {:else if scope === 'family' && familyOptions.length}
        <SelectControl
          size="sm"
          value={pickedFamily}
          ariaLabel="选择导出词族"
          data-lex-export-family
          onchange={(e) => (pickedFamily = e.currentTarget.value)}
        >
          {#each familyOptions as node (node.parent.id)}
            <option value={node.parent.id}>{node.parent.term}（母词 + {node.children.length} 个衍生）</option>
          {/each}
        </SelectControl>
      {/if}
    </div>

    <div class="export-block">
      <span class="export-label">格式</span>
      <SegmentedControl options={formatOptions} value={format} size="sm" ariaLabel="导出格式" onchange={(value) => (format = value as ExportFormat)} />
    </div>

    {#if format === 'html'}
      <div class="html-opts" data-lex-export-html-opts>
        <div class="export-block">
          <span class="export-label">HTML 复习主题（导出后仍可在右上角实时切换）</span>
          <SegmentedControl
            options={themeOptions}
            value={htmlTheme}
            size="sm"
            ariaLabel="HTML 复习主题"
            onchange={(value) => (htmlTheme = value as HtmlTheme)}
          />
        </div>
        <label class="audio-row">
          <CheckBox
            checked={embedAudio}
            ariaLabel="内嵌原片原声切片"
            onclick={() => (embedAudio = !embedAudio)}
          />
          <span>内嵌原片原声切片（Base64 离线可听，无切片自动走浏览器日语音色）</span>
        </label>
        <p class="export-hint">
          本次将打包 <b>{targetCards.length}</b> 张词卡
          {#if estimate.audioClips > 0}
            · 含 <b>{estimate.audioClips}</b> 条原声切片 · 预计约 <span class="mono">{formatExportBytes(estimate.bytes)}</span>
          {:else}
            · 预计约 <span class="mono">{formatExportBytes(estimate.bytes)}</span>
          {/if}
        </p>
        {#if embedAudio && estimate.overWarnLimit}
          <p class="export-warn" data-lex-export-size-warn>
            <Icon name="info" size={11} />
            内嵌原声后体积超过 20 MB，手机或平板浏览器加载可能偏慢；可取消上方勾选「仅导出词卡」。
          </p>
        {/if}
      </div>
    {:else}
      <p class="export-hint">将导出 <b>{targetCards.length}</b> 条词卡为 {format === 'anki_tsv' ? 'Anki TSV（#separator:tab）' : format.toUpperCase()}。</p>
    {/if}

    {#if lastExport}
      <div class="export-done" data-lex-export-done>
        <div class="done-meta">
          <span class="done-title">已导出 {lastExport.count} 张 · {formatExportBytes(lastExport.bytes)}{lastExport.audio_count ? ` · ${lastExport.audio_count} 条原声` : ''}</span>
          <span class="done-path mono">{lastExport.path}</span>
        </div>
        <div class="done-actions">
          <MacButton size="sm" variant="ghost" data-lex-export-reveal onclick={() => void window.kikusub?.revealInFinder?.(lastExport!.path)}>
            在访达中显示
          </MacButton>
          {#if lastExport.format === 'html'}
            <MacButton size="sm" variant="primary" data-lex-export-open-browser onclick={() => void window.kikusub?.openPath?.(lastExport!.path)}>
              在默认浏览器打开
            </MacButton>
          {/if}
        </div>
      </div>
    {/if}

    <div class="sync-row" data-lex-sync-row>
      <div class="sync-copy">
        <span class="export-label">离线复习进度回流</span>
        <span class="muted">在导出的 HTML 里刷完词后点「导出复习进度」，把 JSON 选回这里合并 SRS（幂等、不倒灌、可 ⌘Z）。</span>
      </div>
      <input
        bind:this={syncInput}
        type="file"
        accept=".json,application/json"
        class="sr-input"
        data-lex-sync-file
        onchange={(e) => void onPickProgressFile(e)}
      />
      <MacButton size="sm" variant="secondary" disabled={syncing} data-lex-sync-btn onclick={() => syncInput?.click()}>
        <Icon name="tray" size={11} />
        {syncing ? '同步中…' : '导入复习进度 JSON'}
      </MacButton>
    </div>
  </div>

  {#snippet footer()}
    <div class="export-foot">
      <MacButton size="sm" variant="ghost" onclick={() => (open = false)}>关闭</MacButton>
      <MacButton size="sm" variant="primary" disabled={!targetCards.length || lexicon.exporting} data-lex-export-submit onclick={() => void run()}>
        选择保存位置并导出
      </MacButton>
    </div>
  {/snippet}
</ModalSheet>

<style>
  .export-sheet {
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
    padding: var(--sp-3) var(--sp-4);
  }
  .export-block {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
  .export-label {
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .html-opts {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    padding: var(--sp-3);
    border-radius: var(--rad-control);
    background: var(--well);
  }
  .audio-row {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    font-size: var(--fs-sm);
    color: var(--ink-2);
    cursor: default;
  }
  .export-hint {
    margin: 0;
    font-size: var(--fs-sm);
    color: var(--ink-2);
  }
  .export-warn {
    margin: 0;
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    padding: var(--sp-2);
    border-radius: var(--rad-control);
    background: var(--danger-soft);
    color: var(--danger);
    font-size: var(--fs-label);
  }
  .export-done {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    padding: var(--sp-3);
    border-radius: var(--rad-control);
    background: var(--accent-soft);
  }
  .done-meta {
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
  }
  .done-title {
    font-size: var(--fs-sm);
    font-weight: 600;
    color: var(--accent-text);
  }
  .done-path {
    font-size: var(--fs-label);
    color: var(--ink-2);
    overflow-wrap: anywhere;
  }
  .done-actions {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    flex-wrap: wrap;
  }
  .sync-row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-3);
    padding: var(--sp-2) var(--sp-3);
    border-radius: var(--rad-control);
    border: 0.5px solid var(--line-2);
    background: var(--surface);
  }
  .sync-copy {
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
    min-width: 0;
  }
  .muted {
    color: var(--ink-3);
    font-size: var(--fs-label);
  }
  .sr-input {
    display: none;
  }
  .export-foot {
    display: flex;
    justify-content: flex-end;
    gap: var(--sp-2);
    width: 100%;
  }
</style>
