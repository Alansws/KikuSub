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
  import { api } from '../../lib/api';
  import { loadAnkiPrefs, saveAnkiPrefs } from '../../lib/ankiPrefs';
  import type { AnkiPushResponse, AnkiStatusResponse } from '../../lib/lexiconApi';
  import { toast } from '../../lib/store.svelte';

  type SheetMode = ExportFormat | 'anki_connect';

  let {
    open = $bindable(false),
  }: { open?: boolean } = $props();

  const initialAnki = loadAnkiPrefs();
  let scope = $state<ExportScope>('all');
  let format = $state<SheetMode>('html');
  let htmlTheme = $state<HtmlTheme>('washi');
  let embedAudio = $state(true);
  let pickedFilm = $state('');
  let pickedFamily = $state('');
  let lastExport = $state<ExportSubsetResult | null>(null);
  let syncing = $state(false);
  let syncInput = $state<HTMLInputElement | null>(null);
  let ankiStatus = $state<AnkiStatusResponse | null>(null);
  let ankiChecking = $state(false);
  let ankiPushing = $state(false);
  let ankiDeck = $state(initialAnki.deckName);
  let ankiModel = $state(initialAnki.modelName);
  let ankiAllowDup = $state(initialAnki.allowDuplicate);
  let ankiResult = $state<AnkiPushResponse | null>(null);

  const visibleCards = $derived(visibleLexiconCards());
  const filmOptions = $derived(lexiconSourceOptions());
  const familyOptions = $derived(buildFamilyTree(lexicon.cards).families);
  const dueCount = $derived(dueCardCount());

  $effect(() => {
    if (!open) return;
    lastExport = null;
    ankiResult = null;
    if (lexicon.selecting && lexicon.selectedIds.length) scope = 'selected';
    else if (scope === 'selected' && !lexicon.selectedIds.length) scope = 'all';
    if (!pickedFilm && filmOptions.length) pickedFilm = filmOptions[0].source;
    if (!pickedFamily && familyOptions.length) pickedFamily = familyOptions[0].parent.id;
  });

  async function probeAnki() {
    ankiChecking = true;
    try {
      const res = await api.ankiStatus();
      ankiStatus = res;
      if (res.connected) {
        const decks = res.decks ?? [];
        const models = res.models ?? [];
        if (decks.length && !decks.includes(ankiDeck)) {
          ankiDeck = decks[0];
        }
        if (models.length && !models.includes(ankiModel)) {
          ankiModel = models.includes('Basic') ? 'Basic' : models[0];
        }
        saveAnkiPrefs({ deckName: ankiDeck, modelName: ankiModel });
      }
    } catch (err) {
      ankiStatus = {
        connected: false,
        version: 0,
        decks: [],
        models: [],
        error: (err as Error).message,
      };
    } finally {
      ankiChecking = false;
    }
  }

  $effect(() => {
    if (open && format === 'anki_connect' && !ankiStatus && !ankiChecking) {
      void probeAnki();
    }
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
    { value: 'anki_connect', label: 'Anki 推送', title: '直连本机 AnkiConnect 制卡' },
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
    if (format === 'anki_connect') {
      if (!targetCards.length) return;
      ankiPushing = true;
      ankiResult = null;
      saveAnkiPrefs({
        deckName: ankiDeck,
        modelName: ankiModel,
        allowDuplicate: ankiAllowDup,
      });
      try {
        const res = await api.ankiPush({
          all_cards: targetIds === null,
          card_ids: targetIds ?? [],
          deck_name: ankiDeck,
          model_name: ankiModel,
          allow_duplicate: ankiAllowDup,
        });
        ankiResult = res;
        const failedCount = res.failed?.length ?? 0;
        toast(
          `Anki 推送完成：新增 ${res.added ?? 0}，跳过重复 ${res.skipped ?? 0}${failedCount ? `，失败 ${failedCount}` : ''}`,
          failedCount ? 'warn' : 'info',
        );
      } catch (err) {
        toast((err as Error).message || '推送到 Anki 失败', 'warn');
      } finally {
        ankiPushing = false;
      }
      return;
    }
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

<ModalSheet bind:open title="导出与离线复习同步" subtitle="导出单文件离线复习包，或把复习进度合并回来" width={600}>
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
      <SegmentedControl options={formatOptions} value={format} size="sm" ariaLabel="导出格式" onchange={(value) => (format = value as SheetMode)} />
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
          <span>内嵌原片原声切片（离线可听；没有切片时使用系统语音）</span>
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
    {:else if format === 'anki_connect'}
      <div class="html-opts" data-lex-export-anki-opts>
        <div class="anki-head">
          <span class="export-hint">
            {#if ankiChecking}
              正在检测本机 AnkiConnect…
            {:else if ankiStatus?.connected}
              已连接 AnkiConnect v{ankiStatus.version} · 将推送 <b>{targetCards.length}</b> 张词卡
            {:else}
              未连接到本机 Anki（127.0.0.1:8765）
            {/if}
          </span>
          <MacButton size="sm" variant="ghost" disabled={ankiChecking} onclick={() => void probeAnki()}>
            刷新连接
          </MacButton>
        </div>

        {#if ankiStatus && !ankiStatus.connected}
          <p class="export-warn" data-lex-anki-offline>
            <Icon name="info" size={11} />
            {ankiStatus.error || '请先启动 Anki 桌面端并确认已安装 AnkiConnect 插件（插件代码 2055492159）。'}
          </p>
        {:else if ankiStatus?.connected}
          <div class="anki-grid">
            <div class="export-block">
              <span class="export-label">目标牌组</span>
              <SelectControl
                size="sm"
                value={ankiDeck}
                ariaLabel="选择 Anki 牌组"
                data-lex-anki-deck
                onchange={(e) => {
                  ankiDeck = e.currentTarget.value;
                  saveAnkiPrefs({ deckName: ankiDeck });
                }}
              >
                {#each ankiStatus.decks ?? [] as deck (deck)}
                  <option value={deck}>{deck}</option>
                {/each}
              </SelectControl>
            </div>
            <div class="export-block">
              <span class="export-label">笔记模板</span>
              <SelectControl
                size="sm"
                value={ankiModel}
                ariaLabel="选择 Anki 笔记模板"
                data-lex-anki-model
                onchange={(e) => {
                  ankiModel = e.currentTarget.value;
                  saveAnkiPrefs({ modelName: ankiModel });
                }}
              >
                {#each ankiStatus.models ?? [] as model (model)}
                  <option value={model}>{model}</option>
                {/each}
              </SelectControl>
            </div>
          </div>
          <label class="audio-row">
            <CheckBox
              checked={ankiAllowDup}
              ariaLabel="允许推送重复词条"
              onclick={() => {
                ankiAllowDup = !ankiAllowDup;
                saveAnkiPrefs({ allowDuplicate: ankiAllowDup });
              }}
            />
            <span>允许重复词条（默认跳过 Anki 中已存在的同词头笔记）</span>
          </label>
        {/if}

        {#if ankiResult}
          <div class="export-done" data-lex-anki-done>
            <span class="done-title">
              推送完成：新增 {ankiResult.added ?? 0} · 跳过重复 {ankiResult.skipped ?? 0}{(ankiResult.failed?.length ?? 0) ? ` · 失败 ${ankiResult.failed?.length ?? 0}` : ''}
            </span>
          </div>
        {/if}
      </div>
    {:else}
      <p class="export-hint">将导出 <b>{targetCards.length}</b> 条词卡为 {format === 'anki_tsv' ? 'Anki TSV' : format.toUpperCase()}。</p>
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
        <span class="muted">在导出的 HTML 里刷完词后点「导出复习进度」，把进度文件选回这里合并（可 ⌘Z 撤回）。</span>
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
      {#if format === 'anki_connect'}
        <MacButton
          size="sm"
          variant="primary"
          disabled={!targetCards.length || !ankiStatus?.connected || ankiPushing}
          data-lex-anki-submit
          onclick={() => void run()}
        >
          {ankiPushing ? '推送中…' : `推送 ${targetCards.length} 张到 Anki`}
        </MacButton>
      {:else}
        <MacButton size="sm" variant="primary" disabled={!targetCards.length || lexicon.exporting} data-lex-export-submit onclick={() => void run()}>
          选择保存位置并导出
        </MacButton>
      {/if}
    </div>
  {/snippet}
</ModalSheet>

<style>
  .export-sheet {
    display: flex;
    flex-direction: column;
    gap: var(--sp-4);
    padding: var(--sp-1) 0 var(--sp-2);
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
  /* 子区只用发丝线分段，不再在弹窗里再套一层灰底圆角卡。 */
  .html-opts {
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
    padding-top: var(--sp-3);
    border-top: 0.5px solid var(--line-2);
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
    padding-top: var(--sp-3);
    border-top: 0.5px solid var(--line-2);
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
  .anki-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
  }
  .anki-grid {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: var(--sp-3);
  }
  .export-foot {
    display: flex;
    justify-content: flex-end;
    gap: var(--sp-2);
    width: 100%;
  }
</style>
