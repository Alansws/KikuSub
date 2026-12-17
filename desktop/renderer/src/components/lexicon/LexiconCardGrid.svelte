<script lang="ts">
  /**
   * 词库卡片网格（P1-1，2026-12-15 视觉精修）：
   * - Hover 操作条绝对定位浮现在右上角，不挤占日语词条宽度；新增「+ 添衍生」直达入口；
   * - 文字层级：词条 17px 加粗 --ink → 罗马音 12px --ink-3 → 释义 13px --ink-2 两行截断；
   * - 元数据降噪：影片/例句数与 ×N 改为无底色淡灰小字；标签可点击直接筛选；
   *   仅标签 / 词族胶囊保留极淡底色；掌握度三圆点收进底栏右侧。
   */
  import { tick } from 'svelte';
  import Icon from '../Icon.svelte';
  import { CheckBox, IconButton, VirtualList } from '../ui';
  import { sidebarPrefs } from '../../lib/sidebarPrefs.svelte';
  import {
    captureDerivedFrom,
    familyIndex,
    isIncomplete,
    lexicon,
    nextIncompleteCard,
    openLexiconDrawer,
    saveInlineMeaning,
    setLexiconTag,
    toggleSelectCard,
  } from '../../lib/lexicon.svelte';
  import type { LexiconCard } from '../../lib/lexiconApi';

  let {
    cards = [],
    mask = 'off',
    revealId = '',
    onReveal = undefined,
    onEdit = undefined,
    onCopy = undefined,
    onSpeak = undefined,
    onDelete = undefined,
    onAskFamily = undefined,
    ttsHint = undefined,
    ttsActive = undefined,
    visibleIds = [],
  }: {
    cards?: LexiconCard[];
    mask?: 'off' | 'meaning' | 'term';
    revealId?: string;
    onReveal?: (card: LexiconCard) => void;
    onEdit?: (card: LexiconCard) => void;
    onCopy?: (card: LexiconCard) => void;
    onSpeak?: (card: LexiconCard) => void;
    onDelete?: (card: LexiconCard) => void;
    onAskFamily?: (card: LexiconCard) => void;
    ttsHint?: (card: LexiconCard) => string;
    ttsActive?: (card: LexiconCard) => boolean;
    visibleIds?: string[];
  } = $props();

  let inlineId = $state('');
  let inlineValue = $state('');
  let inlineEl = $state<HTMLInputElement | null>(null);

  const families = $derived(familyIndex());

  function masked(card: LexiconCard, field: 'term' | 'meaning'): boolean {
    if (mask === 'off' || revealId === card.id) return false;
    return mask === field;
  }

  async function startInline(card: LexiconCard) {
    if (inlineId === card.id) return;
    inlineId = card.id;
    inlineValue = card.meaning ?? '';
    await tick();
    inlineEl?.focus();
    inlineEl?.select();
  }

  async function commitInline(card: LexiconCard, opts: { jump?: boolean } = {}) {
    if (inlineId !== card.id) return;
    const next = inlineValue.trim();
    const wasIncomplete = isIncomplete(card);
    inlineId = '';
    if (next !== String(card.meaning ?? '').trim()) await saveInlineMeaning(card, next);
    if (!opts.jump || !wasIncomplete || !next) return;
    const following = nextIncompleteCard(cards, card.id);
    if (following) await startInline(following);
  }

  function cancelInline() {
    inlineId = '';
  }

  function selectCard(card: LexiconCard, e: MouseEvent) {
    if (lexicon.selecting) {
      toggleSelectCard(card.id, visibleIds, e);
      return;
    }
    if (inlineId === card.id) return;
    const target = e.target as HTMLElement | null;
    if (target?.closest('button, input, textarea, select, a, [data-no-drawer]')) return;
    openLexiconDrawer(card.id);
  }

  function formatSeen(stamp: number): string {
    const days = Math.floor((Date.now() / 1000 - Number(stamp || 0)) / 86400);
    if (days <= 0) return '今天';
    if (days === 1) return '昨天';
    return `${days} 天前`;
  }

  function filmCount(card: LexiconCard): number {
    const names = new Set<string>();
    for (const example of card.examples ?? []) {
      const source = String(example?.source ?? '').trim();
      if (source) names.add(source.replace(/\s+\d{1,2}:\d{2}(?::\d{2})?$/, ''));
    }
    return names.size;
  }

  let rawGridWidth = $state(0);
  function calcCols(width: number): number {
    return Math.max(1, Math.floor((width + 8) / (224 + 8)));
  }
  let settledCols = $state(1);
  let committedCols = 0;
  let lastSidebarCollapsed = sidebarPrefs.collapsed;

  $effect(() => {
    const w = rawGridWidth;
    const collapsed = sidebarPrefs.collapsed;
    if (w <= 0) return;
    if (collapsed !== lastSidebarCollapsed) {
      // 侧边栏折叠/展开时按目标宽度立即预计算列数（220 ↔ 52 = 168px），不等 220ms 定时器。
      const delta = collapsed ? 168 : -168;
      lastSidebarCollapsed = collapsed;
      const targetCols = calcCols(Math.max(224, w + delta));
      committedCols = targetCols;
      settledCols = targetCols;
      return;
    }
    const next = calcCols(w);
    if (committedCols === 0 || next !== committedCols) {
      committedCols = next;
      settledCols = next;
    }
  });

  const useFlatGrid = $derived(cards.length <= 400);

  const cardRows = $derived.by(() => {
    if (useFlatGrid) return [];
    const out: LexiconCard[][] = [];
    for (let i = 0; i < cards.length; i += settledCols) {
      out.push(cards.slice(i, i + settledCols));
    }
    return out;
  });

  function filterByTag(tag: string, e: MouseEvent) {
    e.stopPropagation();
    setLexiconTag(lexicon.tag === tag ? '' : tag);
  }
</script>

{#snippet cardTile(card: LexiconCard)}
  <article
      class="card"
      class:is-masked={mask !== 'off'}
      class:selected={lexicon.selectedIds.includes(card.id)}
      data-lex-card={card.id}
      data-lex-depth="0"
      role="button"
      tabindex="0"
      onclick={(e) => selectCard(card, e)}
      onkeydown={(e) => {
        if (e.target === e.currentTarget && (e.key === 'Enter' || e.key === ' ')) {
          e.preventDefault();
          selectCard(card, e as unknown as MouseEvent);
        }
      }}
    >
      <div class="card-acts" onclick={(e) => e.stopPropagation()}>
        {#if lexicon.selecting}
          <CheckBox
            size="sm"
            ariaLabel="选择「{card.term}」"
            checked={lexicon.selectedIds.includes(card.id)}
            onclick={(e: MouseEvent) => {
              e.stopPropagation();
              toggleSelectCard(card.id, visibleIds, e);
            }}
          />
        {/if}
        <IconButton
          label="添加衍生子卡"
          hint="以这张卡为母卡新建衍生词"
          size="sm"
          class="act-derive"
          onclick={() => captureDerivedFrom(card)}
        >
          <Icon name="family" size={11} />
        </IconButton>
        <IconButton label="编辑词条" size="sm" onclick={() => onEdit?.(card)}>
          <Icon name="pencil" size={11} />
        </IconButton>
        <IconButton label="复制词条" size="sm" onclick={() => onCopy?.(card)}>
          <Icon name="copy" size={11} />
        </IconButton>
        <IconButton
          label="朗读词条"
          hint={ttsHint?.(card)}
          active={ttsActive?.(card)}
          size="sm"
          onclick={() => onSpeak?.(card)}
        >
          <Icon name="speaker" size={11} />
        </IconButton>
        <IconButton label="删除词条" size="sm" onclick={() => onDelete?.(card)}>
          <Icon name="trash" size={11} />
        </IconButton>
      </div>

      <h2
        class="term"
        class:masked={masked(card, 'term')}
        title={masked(card, 'term') ? '点击揭晓' : card.term}
        role="button"
        tabindex="0"
        onclick={(e) => {
          e.stopPropagation();
          if (masked(card, 'term')) onReveal?.(card);
          else openLexiconDrawer(card.id);
        }}
        onkeydown={(e) => {
          if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault();
            e.stopPropagation();
            if (masked(card, 'term')) onReveal?.(card);
            else openLexiconDrawer(card.id);
          }
        }}
      >
        {masked(card, 'term') ? '•••••' : card.term}
      </h2>

      <div class="romaji mono" class:is-empty={!card.romaji?.trim()}>
        {card.romaji?.trim() || '—'}
      </div>

      {#if inlineId === card.id}
        <input
          bind:this={inlineEl}
          class="inline-edit"
          data-lex-inline
          bind:value={inlineValue}
          placeholder="写一句自己的中文释义"
          onclick={(e) => e.stopPropagation()}
          onkeydown={(e) => {
            if (e.key === 'Enter' && !e.isComposing) void commitInline(card, { jump: true });
            if (e.key === 'Tab') {
              e.preventDefault();
              void commitInline(card, { jump: true });
            }
            if (e.key === 'Escape') cancelInline();
          }}
          onblur={() => void commitInline(card)}
        />
      {:else if masked(card, 'meaning')}
        <button type="button" class="meaning masked" onclick={(e) => { e.stopPropagation(); onReveal?.(card); }}>
          遮罩中 · 点击揭晓
        </button>
      {:else}
        <button
          type="button"
          class="meaning"
          class:is-empty={!card.meaning?.trim()}
          title={card.meaning?.trim() ? `${card.meaning} · 单击原地修改` : '单击原地修改释义'}
          onclick={(e) => {
            e.stopPropagation();
            void startInline(card);
          }}
        >
          {card.meaning?.trim() || '点击补充释义'}
        </button>
      {/if}

      <div class="card-foot">
        {#each (card.tags ?? []).slice(0, 3) as tag (tag)}
          <button
            type="button"
            class="tag-pill"
            class:on={lexicon.tag === tag}
            title={lexicon.tag === tag ? `取消「${tag}」筛选` : `只看标签「${tag}」`}
            onclick={(e) => filterByTag(tag, e)}
          >
            {tag}
          </button>
        {/each}
        {#if (card.examples?.length ?? 0) > 0 || (card.encounters ?? 1) > 1}
          <span
            class="meta meta-trigger"
            title="查看全部例句与原声"
            role="button"
            tabindex="0"
            onclick={(e) => {
              if (lexicon.selecting) return;
              e.stopPropagation();
              openLexiconDrawer(card.id);
            }}
            onkeydown={(e) => {
              if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                e.stopPropagation();
                openLexiconDrawer(card.id);
              }
            }}
          >
            <Icon name="film" size={9} />
            {filmCount(card)}部片 · {card.examples?.length ?? 0}例
          </span>
        {/if}
        {#if (card.encounters ?? 1) >= 2}
          <span
            class="meta enc"
            title="遇见过 {card.encounters} 次{card.last_seen_at
              ? ` · 最近：${formatSeen(card.last_seen_at)}`
              : ''}"
          >
            ×{card.encounters}
          </span>
        {/if}
        {#if families[card.id]?.length || card.parent_id}
          <button
            type="button"
            class="family-pill"
            title={families[card.id]?.length
              ? `这个母卡下有 ${families[card.id].length} 条衍生词块，点击进入词族`
              : '查看母卡词族'}
            onclick={(e) => {
              e.stopPropagation();
              onAskFamily?.(card);
            }}
          >
            <Icon name="family" size={9} />
            {families[card.id]?.length ? `家族 ${families[card.id].length}` : '词族'}
          </button>
        {/if}
        <span class="mastery" title="掌握度 {card.mastery ?? 0}/3">
          {#each [0, 1, 2] as level}
            <i class:on={Number(card.mastery ?? 0) > level}></i>
          {/each}
        </span>
      </div>
    </article>
{/snippet}

<div class="grid-host" bind:clientWidth={rawGridWidth}>
  {#if useFlatGrid}
    <div class="grid-scroll flat-scroll">
      <div class="flat-grid">
        {#each cards as card (card.id)}
          {@render cardTile(card)}
        {/each}
      </div>
    </div>
  {:else}
    <VirtualList
      class="grid-scroll"
      items={cardRows}
      estimateSize={() => 126}
      gap={8}
      paddingBottom={16}
      measure={false}
      getKey={(_row, idx) => idx}
      resetKey={`${lexicon.filter}:${lexicon.query}:${lexicon.tag}:${lexicon.sort}`}
    >
      {#snippet children(rowCards)}
        <div class="grid-row" style:grid-template-columns="repeat({settledCols}, minmax(0, 1fr))">
          {#each rowCards as card (card.id)}
            {@render cardTile(card)}
          {/each}
        </div>
      {/snippet}
    </VirtualList>
  {/if}
</div>

<style>
  .grid-host {
    flex: 1;
    min-height: 0;
    display: flex;
    flex-direction: column;
    contain: layout style;
  }
  .grid-row {
    display: grid;
    gap: var(--sp-2);
    align-items: stretch;
  }
  .flat-scroll {
    flex: 1;
    min-height: 0;
    overflow-y: auto;
    padding-bottom: var(--sp-4);
  }
  .flat-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(224px, 1fr));
    gap: var(--sp-2);
    align-items: stretch;
  }
  .flat-grid .card {
    content-visibility: auto;
    contain-intrinsic-size: auto 126px;
  }
  /* 4E：卡片压高提密（约 115px），Hover 操作条浮在右上不占正文宽度。 */
  .card {
    position: relative;
    display: flex;
    flex-direction: column;
    gap: 2px;
    padding: var(--sp-2) var(--sp-3);
    border-radius: var(--rad-card);
    background: var(--surface);
    box-shadow: var(--shadow-card);
    min-width: 0;
    transition: box-shadow var(--dur-fast) var(--ease), transform var(--dur-fast) var(--ease);
  }
  .card:hover {
    box-shadow: var(--shadow-card), 0 0 0 0.5px var(--line-2);
  }
  .card.selected {
    outline: 1.5px solid var(--accent-ring-color);
    background: var(--accent-soft);
  }
  .card-acts {
    position: absolute;
    top: 4px;
    right: 6px;
    z-index: 1;
    display: inline-flex;
    align-items: center;
    gap: 1px;
    padding: 1px var(--sp-1);
    border-radius: var(--rad-control);
    background: var(--raise);
    box-shadow: var(--shadow-btn);
    opacity: 0;
    pointer-events: none;
    transition: opacity var(--dur-fast) var(--ease);
  }
  .card:hover .card-acts,
  .card:focus-within .card-acts {
    opacity: 1;
    pointer-events: auto;
  }
  .term {
    margin: 0;
    padding-right: var(--sp-1);
    font-family: var(--font-cue);
    font-size: 16px;
    font-weight: 650;
    line-height: 1.25;
    color: var(--ink);
    overflow-wrap: anywhere;
    cursor: default;
  }
  .term.masked {
    color: var(--ink-3);
  }
  .romaji {
    font-size: 11px;
    line-height: 1.3;
    color: var(--ink-3);
    overflow-wrap: anywhere;
  }
  .romaji.is-empty {
    opacity: 0.5;
  }
  .meaning {
    appearance: none;
    border: 0;
    margin-top: var(--sp-1);
    padding: 0;
    background: none;
    text-align: left;
    font: inherit;
    font-size: 12.5px;
    line-height: 1.45;
    color: var(--ink-2);
    cursor: default;
    overflow-wrap: anywhere;
    display: -webkit-box;
    -webkit-line-clamp: 2;
    -webkit-box-orient: vertical;
    overflow: hidden;
    min-height: 36px;
  }
  .meaning:hover {
    color: var(--ink);
  }
  .meaning.is-empty,
  .meaning.masked {
    color: var(--ink-3);
    font-style: italic;
  }
  .inline-edit {
    width: 100%;
    height: 24px;
    margin-top: var(--sp-1);
    padding: 0 var(--sp-2);
    border-radius: var(--rad-control);
    border: 1px solid var(--accent-ring-color);
    background: var(--input-bg);
    color: var(--ink);
    font: inherit;
    font-size: var(--fs-sm);
    outline: none;
    box-sizing: border-box;
  }
  .card-foot {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    flex-wrap: nowrap;
    overflow: hidden;
    margin-top: auto;
    padding-top: var(--sp-1);
    min-height: 18px;
  }
  .tag-pill,
  .family-pill {
    appearance: none;
    display: inline-flex;
    align-items: center;
    gap: 3px;
    height: 17px;
    padding: 0 6px;
    border: 0;
    border-radius: var(--rad-pill);
    font: inherit;
    font-size: 11px;
    line-height: 1;
    white-space: nowrap;
    cursor: default;
  }
  .tag-pill {
    background: var(--fill);
    color: var(--ink-2);
  }
  .tag-pill:hover,
  .tag-pill.on {
    background: var(--accent-soft);
    color: var(--accent-text);
  }
  .family-pill {
    background: var(--accent-soft);
    color: var(--accent-text);
  }
  .meta {
    display: inline-flex;
    align-items: center;
    gap: 3px;
    font-size: 11px;
    line-height: 1.4;
    color: var(--ink-3);
    white-space: nowrap;
  }
  .mastery {
    display: inline-flex;
    gap: 3px;
    margin-left: auto;
    flex: 0 0 auto;
  }
  .mastery i {
    width: 5px;
    height: 5px;
    border-radius: var(--rad-pill);
    background: var(--line);
  }
  .mastery i.on {
    background: var(--accent);
  }
</style>
