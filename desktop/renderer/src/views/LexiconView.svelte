<script lang="ts">
  /**
   * 个人词库页面薄壳（P1 重构，2026-12-15）：只挂载三视角（词库 / 词族 / 复习）、
   * 卡片与列表、右侧详情抽屉、体检/导出弹窗与批量操作条；状态与业务动作全部在
   * `lib/lexicon.svelte.ts` / `lexiconReviewStore.svelte.ts`。
   */
  import { onMount } from 'svelte';
  import Icon from '../components/Icon.svelte';
  import { MacButton, ModalSheet, SegmentedControl } from '../components/ui';
  import LexiconHeader from '../components/lexicon/LexiconHeader.svelte';
  import LexiconToolbar from '../components/lexicon/LexiconToolbar.svelte';
  import LexiconCardGrid from '../components/lexicon/LexiconCardGrid.svelte';
  import LexiconCardList from '../components/lexicon/LexiconCardList.svelte';
  import LexiconDetailDrawer from '../components/lexicon/LexiconDetailDrawer.svelte';
  import LexiconFamilyBoard from '../components/lexicon/LexiconFamilyBoard.svelte';
  import LexiconReviewStage from '../components/lexicon/LexiconReviewStage.svelte';
  import LexiconHealthSheet from '../components/lexicon/LexiconHealthSheet.svelte';
  import LexiconExportSheet from '../components/lexicon/LexiconExportSheet.svelte';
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
  let exportMenu = $state(false);
  let bulkMenu = $state<'' | 'tag' | 'family'>('');
  let bulkTag = $state('');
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

  function changeView(next: string) {
    view = next as typeof view;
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

  async function applyBulkTag() {
    const tag = bulkTag.trim();
    if (!tag) return;
    await batchTagLexicon(lexicon.selectedIds.slice(), [tag], []);
    bulkTag = '';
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
    bind:exportOpen={exportMenu}
    onNew={openLexiconNew}
    onHealth={() => void runLexiconHealth()}
    onImport={openLexiconImport}
    onExport={() => (exportOpen = true)}
  />

  {#if view === 'review'}
    <LexiconReviewStage />
  {:else if view === 'family'}
    <LexiconFamilyBoard focusId={familyFocus} onFocusConsumed={() => (familyFocus = '')} />
  {:else}
    <div class="library">
      <div class="library-main">
        <LexiconToolbar bind:viewMode bind:mask visibleIds={rowIds} />

        <div class="controls-line">
          <button
            type="button"
            class="family-toggle"
            title="切到词族工作区（母词 / 衍生 / 横向关联）"
            onclick={() => (view = 'family')}
          >
            <Icon name="family" size={11} />
            词族工作区
          </button>
          {#if mask !== 'off'}
            <span class="muted">背诵遮罩：{mask === 'meaning' ? '遮中文' : '遮日语'} · 点击单卡揭晓</span>
          {/if}
        </div>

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
            <button type="button" class="bulk-clear" onclick={clearSelection}>清空选择</button>
            {#if bulkMenu === 'tag'}
              <div class="bulk-panel">
                <input
                  value={bulkTag}
                  placeholder="输入标签后回车"
                  autocomplete="off"
                  oninput={(e) => (bulkTag = e.currentTarget.value)}
                  onkeydown={(e) => { if (e.key === 'Enter') void applyBulkTag(); }}
                />
                <MacButton size="sm" variant="primary" disabled={!bulkTag.trim()} onclick={() => void applyBulkTag()}>添加</MacButton>
              </div>
            {:else if bulkMenu === 'family'}
              <div class="bulk-panel">
                <select value={bulkParent} onchange={(e) => (bulkParent = e.currentTarget.value)} aria-label="选择母卡">
                  <option value="">选择母卡</option>
                  {#each lexicon.cards.filter((card) => lexicon.selectedIds.includes(card.id)) as option (option.id)}
                    <option value={option.id}>{option.term}</option>
                  {/each}
                </select>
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
              {:else}
                词库还是空的。上面填一个词按 Enter 就能记下来；在核对台里也可以右键「收入个人词库」。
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
      </div>

      {#if drawerCard}
        <LexiconDetailDrawer card={drawerCard} />
      {/if}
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
  .controls-line {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    min-height: 20px;
  }
  .family-toggle {
    appearance: none;
    border: 0;
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    padding: 1px var(--sp-2);
    border-radius: var(--rad-pill);
    background: var(--accent-soft);
    color: var(--accent-text);
    font: inherit;
    font-size: var(--fs-label);
    cursor: default;
  }
  .muted {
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
  .bulk-clear {
    appearance: none;
    border: 0;
    background: none;
    padding: 0;
    font: inherit;
    font-size: var(--fs-label);
    color: var(--ink-3);
    cursor: default;
  }
  .bulk-panel {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    width: 100%;
  }
  .bulk-panel input,
  .bulk-panel select {
    height: 24px;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-control);
    border: 0.5px solid var(--line-2);
    background: var(--input-bg);
    color: var(--ink);
    font: inherit;
    font-size: var(--fs-sm);
    outline: none;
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
