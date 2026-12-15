<script lang="ts">
  /**
   * 个人词库页面薄壳（P1 重构 + 2026-12-15 视觉/交互重构）：挂载三视角（词库 / 词族 / 复习）、
   * 卡片与列表、**共用右侧详情抽屉**（词库与词族两视角点击任意词条都能即时滑出）、
   * 体检/导出/标签管理弹窗与批量操作条；状态与业务动作全部在
   * `lib/lexicon.svelte.ts` / `lexiconReviewStore.svelte.ts`。
   */
  import { onMount } from 'svelte';
  import { MacButton, ModalSheet, SelectControl } from '../components/ui';
  import LexiconHeader from '../components/lexicon/LexiconHeader.svelte';
  import LexiconToolbar from '../components/lexicon/LexiconToolbar.svelte';
  import LexiconCardGrid from '../components/lexicon/LexiconCardGrid.svelte';
  import LexiconCardList from '../components/lexicon/LexiconCardList.svelte';
  import LexiconDetailDrawer from '../components/lexicon/LexiconDetailDrawer.svelte';
  import LexiconFamilyBoard from '../components/lexicon/LexiconFamilyBoard.svelte';
  import LexiconReviewStage from '../components/lexicon/LexiconReviewStage.svelte';
  import LexiconHealthSheet from '../components/lexicon/LexiconHealthSheet.svelte';
  import LexiconExportSheet from '../components/lexicon/LexiconExportSheet.svelte';
  import LexiconTagManager from '../components/lexicon/LexiconTagManager.svelte';
  import LexiconTagPicker from '../components/lexicon/LexiconTagPicker.svelte';
  import { confirmSheet } from '../lib/confirmSheet.svelte';
  import {
    copyLexiconTerm,
    deleteLexiconCard,
    lexicon,
    loadLexicon,
    openLexiconEdit,
    openLexiconNew,
    openLexiconImport,
    runLexiconHealth,
    speakCard,
    cardTtsTag,
    visibleLexiconCards,
    toggleSelectCard,
    clearSelection,
    batchDeleteLexicon,
    batchTagLexicon,
    batchGroupLexicon,
    familyIndex,
    isIncomplete,
    saveInlineMeaning,
    nextIncompleteCard,
    type LexiconMask,
    type LexiconViewMode,
  } from '../lib/lexicon.svelte';
  import { reviewStage, closeReviewStage } from '../lib/lexiconReviewStore.svelte';
  import { app, loadTtsVoices, tts } from '../lib/store.svelte';

  let view = $state<'library' | 'family' | 'review'>('library');
  let viewMode = $state<LexiconViewMode>('grid');
  let mask = $state<LexiconMask>('off');
  let revealId = $state('');
  let exportOpen = $state(false);
  let tagManagerOpen = $state(false);
  let bulkMenu = $state<'' | 'tag' | 'family'>('');
  let bulkAddTags = $state<string[]>([]);
  let bulkRemoveTags = $state<string[]>([]);
  let bulkParent = $state('');
  let familyFocus = $state('');

  const rows = $derived(visibleLexiconCards());
  const rowIds = $derived(rows.map((card) => card.id));
  const drawerCard = $derived(
    lexicon.drawerId ? lexicon.cards.find((card) => card.id === lexicon.drawerId) ?? null : null,
  );
  const families = $derived(familyIndex());

  onMount(() => {
    void loadLexicon(true);
    if (!tts.loaded) void loadTtsVoices();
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

  async function openFamily(card: { id: string; parent_id?: string }) {
    const root = card.parent_id || card.id;
    familyFocus = root;
    view = 'family';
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

  async function applyBulkFamily() {
    if (!bulkParent) return;
    const children = lexicon.selectedIds.filter((id) => id !== bulkParent);
    await batchGroupLexicon(bulkParent, children);
    bulkParent = '';
    bulkMenu = '';
  }

  let inlineId = $state('');
  let inlineValue = $state('');

  async function startInline(card: { id: string; meaning?: string }) {
    if (inlineId === card.id) return;
    inlineId = card.id;
    inlineValue = card.meaning ?? '';
  }

  async function commitInline(card: { id: string; term: string; meaning?: string; created_at?: number; updated_at?: number; examples?: unknown[] }, jump = false) {
    if (inlineId !== card.id) return;
    const next = inlineValue.trim();
    const wasIncomplete = isIncomplete(card as never);
    inlineId = '';
    if (next !== String(card.meaning ?? '').trim()) await saveInlineMeaning(card as never, next);
    if (!jump || !wasIncomplete || !next) return;
    const following = nextIncompleteCard(rows, card.id);
    if (following) await startInline(following);
  }
</script>

<svelte:window onkeydown={(e: KeyboardEvent) => {
  if (app.view !== 'lexicon') return;
  if (e.key === 'Escape' && !lexicon.selecting) lexicon.drawerId = '';
  if (view === 'review' && !reviewStage.open) view = 'library';
}} />

<main class="lex-page" data-lex-page>
  <LexiconHeader
    bind:view
    onNew={openLexiconNew}
    onHealth={() => void runLexiconHealth()}
    onImport={openLexiconImport}
    onExport={() => (exportOpen = true)}
    onManageTags={() => (tagManagerOpen = true)}
  />

  {#if view === 'review'}
    <LexiconReviewStage />
  {:else}
    <div class="library">
      <div class="library-main">
        {#if view === 'family'}
          <LexiconFamilyBoard focusId={familyFocus} onFocusConsumed={() => (familyFocus = '')} />
        {:else}
          <LexiconToolbar bind:viewMode bind:mask visibleIds={rowIds} />

          {#if mask !== 'off'}
            <div class="mask-hint">
              背诵遮罩：{mask === 'meaning' ? '遮中文' : '遮日语'} · 点击单卡揭晓
            </div>
          {/if}

          {#if lexicon.selecting && lexicon.selectedIds.length}
            <div class="bulk-bar" data-lex-bulk-bar>
              <span class="bulk-count">已选 <b>{lexicon.selectedIds.length}</b> 张</span>
              <MacButton size="sm" variant="ghost" active={bulkMenu === 'tag'} onclick={() => (bulkMenu = bulkMenu === 'tag' ? '' : 'tag')}>
                打标签
              </MacButton>
              <MacButton size="sm" variant="ghost" active={bulkMenu === 'family'} onclick={() => (bulkMenu = bulkMenu === 'family' ? '' : 'family')}>
                设为词族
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
              {:else if bulkMenu === 'family'}
                <div class="bulk-panel">
                  <SelectControl
                    size="sm"
                    value={bulkParent}
                    ariaLabel="选择母卡"
                    onchange={(e) => (bulkParent = e.currentTarget.value)}
                  >
                    <option value="">选择母卡</option>
                    {#each lexicon.cards.filter((card) => lexicon.selectedIds.includes(card.id)) as option (option.id)}
                      <option value={option.id}>{option.term}</option>
                    {/each}
                  </SelectControl>
                  <MacButton size="sm" variant="primary" disabled={!bulkParent} onclick={() => void applyBulkFamily()}>挂为子卡</MacButton>
                </div>
              {/if}
            </div>
          {/if}

          <div class="list-scroll">
            {#if !lexicon.ready}
              <div class="lex-empty">正在读取词库…</div>
            {:else if !rows.length}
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
                  词库还是空的。点右上角「+ 新建」或在核对台里右键「收入个人词库」。
                {/if}
              </div>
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
                onAskFamily={(card) => void openFamily(card)}
                {ttsHint}
                {ttsActive}
              />
            {:else}
              <LexiconCardList
                cards={rows}
                {mask}
                visibleIds={rowIds}
                onReveal={(card) => (revealId = revealId === card.id ? '' : card.id)}
                onEdit={(card) => openLexiconEdit(card)}
                onDelete={(card) => void removeCard(card)}
              />
            {/if}
          </div>
        {/if}
      </div>

      {#if drawerCard}
        <LexiconDetailDrawer card={drawerCard} />
      {/if}
    </div>
  {/if}
</main>

<LexiconHealthSheet />
<LexiconExportSheet bind:open={exportOpen} />
<LexiconTagManager bind:open={tagManagerOpen} />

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
  .list-scroll {
    flex: 1;
    min-height: 0;
    overflow: auto;
  }
  .lex-empty {
    padding: var(--sp-8) var(--sp-4);
    text-align: center;
    color: var(--ink-3);
    font-size: var(--fs-ui);
  }
</style>
