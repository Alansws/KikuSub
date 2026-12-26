<script lang="ts">
  /**
   * 个人词库页面薄壳（2026-12-18 A+B 混合视图重构）：
   * - 默认网格模式（方案 A）：卡片网格 + 点击滑出右侧详情抽屉；
   * - 列表模式（方案 B）：左按影片分组目录 + 右常驻宽敞详情面板，支持 ↑/↓ 极速切词。
   */
  import { onMount } from 'svelte';
  import { EmptyState, MacButton } from '../components/ui';
  import LexiconHeader from '../components/lexicon/LexiconHeader.svelte';
  import LexiconToolbar from '../components/lexicon/LexiconToolbar.svelte';
  import LexiconCardGrid from '../components/lexicon/LexiconCardGrid.svelte';
  import LexiconCardList from '../components/lexicon/LexiconCardList.svelte';
  import LexiconDetailDrawer from '../components/lexicon/LexiconDetailDrawer.svelte';
  import LexiconReviewStage from '../components/lexicon/LexiconReviewStage.svelte';
  import LexiconHealthSheet from '../components/lexicon/LexiconHealthSheet.svelte';
  import LexiconExportSheet from '../components/lexicon/LexiconExportSheet.svelte';
  import LexiconTagPicker from '../components/lexicon/LexiconTagPicker.svelte';
  import { confirmSheet } from '../lib/confirmSheet.svelte';
  import { filmName } from '../lib/filmName';
  import { groupCardsByFilm } from '../lib/lexiconFamily';
  import {
    copyLexiconTerm,
    deleteLexiconCard,
    lexicon,
    loadLexicon,
    openLexiconEdit,
    openLexiconNew,
    openLexiconImport,
    openLexiconTagManager,
    runLexiconHealth,
    speakCard,
    cardTtsTag,
    visibleLexiconCards,
    clearSelection,
    batchDeleteLexicon,
    batchTagLexicon,
    type LexiconMask,
    type LexiconViewMode,
  } from '../lib/lexicon.svelte';
  import { reviewStage } from '../lib/lexiconReviewStore.svelte';
  import { app, loadTtsVoices, tts } from '../lib/store.svelte';

  let view = $state<'library' | 'review'>('library');
  let viewMode = $state<LexiconViewMode>('grid');
  let mask = $state<LexiconMask>('off');
  let revealId = $state('');
  let exportOpen = $state(false);
  let bulkMenu = $state<'' | 'tag'>('');
  let bulkAddTags = $state<string[]>([]);
  let bulkRemoveTags = $state<string[]>([]);

  const rows = $derived(visibleLexiconCards());
  const rowIds = $derived(rows.map((card) => card.id));
  const groupedRows = $derived(groupCardsByFilm(rows, filmName).flatMap((group) => group.cards));
  const drawerCard = $derived(
    lexicon.drawerId ? lexicon.cards.find((card) => card.id === lexicon.drawerId) ?? null : null,
  );
  const activeListCard = $derived(
    groupedRows.find((card) => card.id === lexicon.drawerId) ?? groupedRows[0] ?? null,
  );

  onMount(() => {
    void loadLexicon(true);
    if (!tts.loaded) void loadTtsVoices();
  });

  $effect(() => {
    if (app.view !== 'lexicon' && exportOpen) exportOpen = false;
  });

  $effect(() => {
    if (view === 'review' && !reviewStage.open) view = 'library';
  });

  $effect(() => {
    if (viewMode === 'list' && groupedRows.length > 0 && !groupedRows.some((card) => card.id === lexicon.drawerId)) {
      lexicon.drawerId = groupedRows[0].id;
    }
  });

  function ttsHint(card: { id: string }): string {
    const tag = cardTtsTag(card.id);
    if (tts.loading && tts.tag === tag) return '正在生成…';
    if (tts.playing && tts.tag === tag) return '再点停止';
    return '核对台同款音色 · 再点停止';
  }

  function ttsActive(card: { id: string }): boolean {
    return tts.playing && tts.tag === cardTtsTag(card.id);
  }

  async function removeCard(card: { id: string; term: string }) {
    const ok = await confirmSheet({
      title: '删除词条？',
      message: `删除「${card.term}」？\n\n词库有独立撤销栈：删完可用 ⌘Z 找回。`,
      confirmLabel: '删除',
      destructive: true,
    });
    if (ok) await deleteLexiconCard(card.id);
  }

  async function onBulkDelete() {
    if (!lexicon.selectedIds.length) return;
    const ok = await confirmSheet({
      title: `删除已选的 ${lexicon.selectedIds.length} 张？`,
      message: '例句、笔记都会一起删除；⌘Z 可一步撤回。',
      confirmLabel: '删除已选',
      destructive: true,
    });
    if (ok) await batchDeleteLexicon(lexicon.selectedIds.slice());
  }

  async function applyBulkAddTags() {
    if (!bulkAddTags.length) return;
    await batchTagLexicon(lexicon.selectedIds.slice(), bulkAddTags.slice(), []);
    bulkAddTags = [];
    bulkMenu = '';
  }

  async function applyBulkRemoveTags() {
    if (!bulkRemoveTags.length) return;
    await batchTagLexicon(lexicon.selectedIds.slice(), [], bulkRemoveTags.slice());
    bulkRemoveTags = [];
    bulkMenu = '';
  }

  function handleWindowKeydown(e: KeyboardEvent) {
    if (app.view !== 'lexicon') return;
    if (e.key === 'Escape' && viewMode === 'grid' && !lexicon.selecting) {
      lexicon.drawerId = '';
      return;
    }
    if (view !== 'library' || viewMode !== 'list' || !groupedRows.length) return;
    const activeEl = document.activeElement as HTMLElement | null;
    const tag = activeEl?.tagName ?? '';
    if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || activeEl?.isContentEditable) return;
    if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
    e.preventDefault();
    const curIndex = groupedRows.findIndex((card) => card.id === lexicon.drawerId);
    const delta = e.key === 'ArrowDown' ? 1 : -1;
    const nextIndex = curIndex < 0 ? 0 : Math.max(0, Math.min(groupedRows.length - 1, curIndex + delta));
    lexicon.drawerId = groupedRows[nextIndex].id;
  }
</script>

<svelte:window onkeydown={handleWindowKeydown} />

<main class="lex-page" data-lex-page>
  <LexiconHeader
    bind:view
    bind:mask
    onNew={openLexiconNew}
    onHealth={() => void runLexiconHealth()}
    onImport={openLexiconImport}
    onExport={() => (exportOpen = true)}
    onManageTags={openLexiconTagManager}
  />

  {#if view === 'review'}
    <LexiconReviewStage />
  {:else}
    <div class="library">
      <div class="library-main">
        <LexiconToolbar bind:viewMode visibleIds={rowIds} />

        {#if mask !== 'off'}
          <div class="mask-hint">
            背诵遮罩：{mask === 'meaning' ? '遮释义' : '遮日语'} · 点击单卡揭晓
          </div>
        {/if}

        {#if lexicon.selecting && lexicon.selectedIds.length}
          <div class="bulk-bar" data-lex-bulk-bar>
            <span class="bulk-count">已选 <b>{lexicon.selectedIds.length}</b> 张</span>
            <MacButton size="sm" variant="ghost" active={bulkMenu === 'tag'} onclick={() => (bulkMenu = bulkMenu === 'tag' ? '' : 'tag')}>
              打标签
            </MacButton>
            <MacButton size="sm" variant="ghost" onclick={() => (exportOpen = true)}>
              导出已选
            </MacButton>
            <MacButton size="sm" variant="destructive" onclick={() => void onBulkDelete()}>
              删除已选
            </MacButton>
            <MacButton size="sm" variant="ghost" onclick={clearSelection}>清空选择</MacButton>
            {#if bulkMenu === 'tag'}
              <div class="bulk-panel bulk-tag-panel" data-lex-bulk-tag-panel>
                <div class="bulk-tag-block">
                  <span class="bulk-tag-label">批量添加</span>
                  <LexiconTagPicker
                    selected={bulkAddTags}
                    compact
                    placeholder="选择或输入要添加的标签"
                    onchange={(next) => (bulkAddTags = next)}
                  />
                  <MacButton size="sm" variant="primary" disabled={!bulkAddTags.length} onclick={() => void applyBulkAddTags()}>
                    添加到已选
                  </MacButton>
                </div>
                <div class="bulk-tag-block">
                  <span class="bulk-tag-label">批量移除</span>
                  <LexiconTagPicker
                    selected={bulkRemoveTags}
                    compact
                    placeholder="选择要从已选词条移除的标签"
                    onchange={(next) => (bulkRemoveTags = next)}
                  />
                  <MacButton size="sm" variant="destructive" disabled={!bulkRemoveTags.length} onclick={() => void applyBulkRemoveTags()}>
                    从已选移除
                  </MacButton>
                </div>
              </div>
            {/if}
          </div>
        {/if}

        <div class="list-stage">
          <div class="list-scroll">
            {#if !lexicon.ready}
              <div class="lex-empty">正在读取词库…</div>
            {:else if !rows.length}
              {#if !lexicon.query && lexicon.filter === 'all' && !lexicon.tag && !lexicon.source}
                <EmptyState
                  size="page"
                  icon="book"
                  title="个人词库还是空的"
                  text="点击右上角「新建」手动录入，或在核对台右键任意字幕「收入个人词库」。"
                />
              {:else}
                <div class="lex-empty">
                  {#if lexicon.query}
                    没有匹配「{lexicon.query}」的词条。
                  {:else if lexicon.filter === 'incomplete'}
                    所有词条都写好释义了。
                  {:else if lexicon.filter === 'due'}
                    今天没有到期该复习的词条。
                  {:else if lexicon.filter === 'repeated'}
                    还没有遇见 ≥2 次的词。
                  {:else if lexicon.filter === 'recent'}
                    这周还没收录新词。回到核对台听到不认识的词，右键就能收进来。
                  {:else if lexicon.tag}
                    没有带标签「{lexicon.tag}」的词条。
                  {:else}
                    当前筛选条件下没有词条。
                  {/if}
                </div>
              {/if}
            {:else if viewMode === 'grid'}
              <LexiconCardGrid
                cards={rows}
                {mask}
                {revealId}
                visibleIds={rowIds}
                onReveal={(card) => (revealId = revealId === card.id ? '' : card.id)}
                onEdit={(card) => openLexiconEdit(card)}
                onCopy={(card) => void copyLexiconTerm(card)}
                onSpeak={(card) => void speakCard(card)}
                onDelete={(card) => void removeCard(card)}
                {ttsHint}
                {ttsActive}
              />
            {:else}
              <div class="split-layout" data-lex-split-layout>
                <div class="split-list">
                  <LexiconCardList
                    cards={rows}
                    {mask}
                    visibleIds={rowIds}
                    activeId={activeListCard?.id ?? ''}
                    onSelect={(card) => (lexicon.drawerId = card.id)}
                    onReveal={(card) => (revealId = revealId === card.id ? '' : card.id)}
                  />
                </div>
                <div class="split-pane">
                  {#if activeListCard}
                    <LexiconDetailDrawer card={activeListCard} mode="pane" />
                  {:else}
                    <div class="lex-empty">选择一条词条查看详情</div>
                  {/if}
                </div>
              </div>
            {/if}
          </div>
          {#if viewMode === 'grid' && drawerCard}
            <LexiconDetailDrawer card={drawerCard} mode="drawer" />
          {/if}
        </div>
      </div>
    </div>
  {/if}
</main>

<LexiconHealthSheet />
<LexiconExportSheet bind:open={exportOpen} />

<style>
  .lex-page {
    flex: 1;
    min-height: 0;
    height: 100%;
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
    padding: var(--sp-3) var(--sp-4) var(--sp-3);
    background: var(--canvas);
    overflow: hidden;
    position: relative;
  }
  .library {
    flex: 1;
    min-height: 0;
    display: flex;
    gap: var(--sp-3);
    position: relative;
  }
  .library-main {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    min-height: 0;
  }
  .mask-hint {
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .bulk-bar {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    flex-wrap: wrap;
    padding: var(--sp-2) var(--sp-3);
    border-radius: var(--rad-control);
    background: var(--accent-soft);
  }
  .bulk-count {
    font-size: var(--fs-sm);
    color: var(--ink-2);
  }
  .bulk-count b {
    color: var(--accent-text);
  }
  .bulk-panel {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    width: 100%;
  }
  .bulk-tag-panel {
    flex-direction: column;
    align-items: stretch;
    gap: var(--sp-2);
    padding: var(--sp-2);
    border-radius: var(--rad-control);
    background: var(--surface);
    border: 1px solid var(--line-2);
  }
  .bulk-tag-block {
    display: grid;
    grid-template-columns: 64px minmax(0, 1fr) auto;
    align-items: start;
    gap: var(--sp-2);
  }
  .bulk-tag-label {
    padding-top: var(--sp-1);
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .list-stage {
    position: relative;
    flex: 1;
    min-height: 0;
    display: flex;
    flex-direction: column;
  }
  .list-scroll {
    flex: 1;
    min-height: 0;
    display: flex;
    flex-direction: column;
    overflow: hidden;
  }
  .split-layout {
    flex: 1;
    min-height: 0;
    display: flex;
    border-radius: var(--rad-card);
    background: var(--surface);
    box-shadow: var(--shadow-card);
    overflow: hidden;
  }
  .split-list {
    width: clamp(300px, 38%, 440px);
    flex: 0 0 auto;
    min-height: 0;
    display: flex;
    flex-direction: column;
    border-right: 0.5px solid var(--line);
    background: var(--bg-inspector);
  }
  .split-pane {
    flex: 1 1 0;
    min-width: 0;
    min-height: 0;
    display: flex;
    flex-direction: column;
  }
  .lex-empty {
    padding: var(--sp-8) var(--sp-4);
    text-align: center;
    color: var(--ink-3);
    font-size: var(--fs-ui);
  }
</style>
