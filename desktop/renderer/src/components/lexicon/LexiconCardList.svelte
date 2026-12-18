<script lang="ts">
  /**
   * 方案 B 左侧按影片分组目录列（2026-12-18 重构）：
   * 配合右侧常驻 `LexiconDetailDrawer mode="pane"`，支持高亮选中、自动滚动到可见、
   * 单行词条 + 罗马音 + 释义 + 笔记/原声微标，以及多选模式复选框与 Shift 连选。
   */
  import { tick } from 'svelte';
  import Icon from '../Icon.svelte';
  import { CheckBox, VirtualList } from '../ui';
  import { lexicon, toggleSelectCard, selectAllVisible, openLexiconDrawer } from '../../lib/lexicon.svelte';
  import { groupCardsByFilm } from '../../lib/lexiconFamily';
  import { filmName } from '../../lib/filmName';
  import type { LexiconCard } from '../../lib/lexiconApi';

  let {
    cards = [],
    mask = 'off',
    visibleIds = [],
    activeId = '',
    onSelect = undefined,
    onReveal = undefined,
  }: {
    cards?: LexiconCard[];
    mask?: 'off' | 'meaning' | 'term';
    visibleIds?: string[];
    activeId?: string;
    onSelect?: (card: LexiconCard) => void;
    onReveal?: (card: LexiconCard) => void;
  } = $props();

  type ListEntry =
    | { kind: 'header'; key: string; film: string; count: number }
    | { kind: 'card'; key: string; card: LexiconCard };

  let listEl = $state<HTMLDivElement | null>(null);

  const groups = $derived(groupCardsByFilm(cards, filmName));
  const useFlatList = $derived(cards.length <= 400);
  const flatEntries = $derived.by<ListEntry[]>(() => {
    if (useFlatList) return [];
    const out: ListEntry[] = [];
    for (const group of groups) {
      out.push({ kind: 'header', key: `hdr:${group.film}`, film: group.film, count: group.cards.length });
      for (const card of group.cards) {
        out.push({ kind: 'card', key: card.id, card });
      }
    }
    return out;
  });
  const allSelected = $derived(cards.length > 0 && cards.every((card) => lexicon.selectedIds.includes(card.id)));

  function masked(card: LexiconCard, field: 'term' | 'meaning'): boolean {
    return mask === field && activeId !== card.id;
  }

  function hasAudioClip(card: LexiconCard): boolean {
    return Boolean(card.examples?.some((ex) => Boolean(ex.audio_clip)));
  }

  function pickCard(card: LexiconCard, e: MouseEvent) {
    if (lexicon.selecting) {
      toggleSelectCard(card.id, visibleIds, e);
      return;
    }
    if (onSelect) onSelect(card);
    else openLexiconDrawer(card.id);
  }

  $effect(() => {
    const id = activeId;
    if (!id || !listEl) return;
    void tick().then(() => {
      const target = listEl?.querySelector<HTMLElement>(`[data-lex-row="${CSS.escape(id)}"]`);
      target?.scrollIntoView({ block: 'nearest' });
    });
  });
</script>

{#snippet cardRow(card: LexiconCard)}
  <div
    class="row"
    class:active={activeId === card.id}
    class:selected={lexicon.selectedIds.includes(card.id)}
    data-lex-row={card.id}
    role="button"
    tabindex="0"
    onclick={(e) => pickCard(card, e)}
    onkeydown={(e) => {
      if (e.target === e.currentTarget && (e.key === 'Enter' || e.key === ' ')) {
        e.preventDefault();
        pickCard(card, e as unknown as MouseEvent);
      }
    }}
  >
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
    <div class="row-main">
      <div class="row-top">
        <span class="r-term" class:masked={masked(card, 'term')}>
          {masked(card, 'term') ? '•••••' : card.term}
        </span>
        {#if card.romaji?.trim()}
          <span class="r-romaji mono">{card.romaji.trim()}</span>
        {/if}
      </div>
      <div class="row-sub">
        {#if masked(card, 'meaning')}
          <button
            type="button"
            class="r-meaning masked"
            onclick={(e) => {
              e.stopPropagation();
              onReveal?.(card);
            }}
          >
            遮罩中 · 点击揭晓
          </button>
        {:else}
          <span class="r-meaning" class:is-empty={!card.meaning?.trim()}>
            {card.meaning?.trim() || '暂无释义'}
          </span>
        {/if}
      </div>
    </div>
    <div class="row-badges">
      {#if card.note?.trim()}
        <span class="r-badge" title="有深度笔记"><Icon name="doc" size={11} /></span>
      {/if}
      {#if hasAudioClip(card)}
        <span class="r-badge" title="有原声切片"><Icon name="wave" size={11} /></span>
      {/if}
    </div>
  </div>
{/snippet}

<div class="lex-list" class:selecting={lexicon.selecting} bind:this={listEl}>
  {#if lexicon.selecting}
    <div class="select-head">
      <CheckBox
        size="sm"
        ariaLabel="全选当前列表"
        checked={allSelected}
        onclick={() => selectAllVisible(visibleIds)}
      />
      <span>全选（{cards.length}）</span>
    </div>
  {/if}

  {#if useFlatList}
    <div class="flat-list">
      {#each groups as group (group.film)}
        <div class="group-hdr" data-lex-film-group={group.film}>
          <span class="group-name">{group.film}</span>
          <span class="group-count">{group.cards.length}</span>
        </div>
        {#each group.cards as card (card.id)}
          {@render cardRow(card)}
        {/each}
      {/each}
    </div>
  {:else}
    <VirtualList
      class="rows"
      items={flatEntries}
      estimateSize={(idx) => (flatEntries[idx]?.kind === 'header' ? 28 : 50)}
      gap={2}
      getKey={(entry) => entry.key}
      resetKey={`${lexicon.filter}:${lexicon.query}:${lexicon.tag}:${lexicon.source}:${lexicon.sort}`}
    >
      {#snippet children(entry)}
        {#if entry.kind === 'header'}
          <div class="group-hdr" data-lex-film-group={entry.film}>
            <span class="group-name">{entry.film}</span>
            <span class="group-count">{entry.count}</span>
          </div>
        {:else}
          {@render cardRow(entry.card)}
        {/if}
      {/snippet}
    </VirtualList>
  {/if}
</div>

<style>
  .lex-list {
    flex: 1;
    min-height: 0;
    display: flex;
    flex-direction: column;
  }
  .select-head {
    flex-shrink: 0;
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding: var(--sp-1) var(--sp-3);
    font-size: var(--fs-label);
    color: var(--ink-3);
    border-bottom: 0.5px solid var(--line-2);
  }
  .flat-list {
    flex: 1;
    min-height: 0;
    overflow-y: auto;
    display: flex;
    flex-direction: column;
    gap: 2px;
    padding: var(--sp-1) var(--sp-2) var(--sp-3);
  }
  .group-hdr {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
    padding: var(--sp-2) var(--sp-2) var(--sp-1);
    font-size: var(--fs-label);
    font-weight: 600;
    color: var(--ink-3);
  }
  .group-name {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .group-count {
    flex: 0 0 auto;
    font-variant-numeric: tabular-nums;
    opacity: 0.8;
  }
  .row {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding: var(--sp-2) var(--sp-2);
    border-radius: var(--rad-control);
    background: transparent;
    cursor: default;
    min-width: 0;
  }
  .row:hover {
    background: var(--hover);
  }
  .row.active {
    background: var(--accent-soft);
  }
  .row.selected {
    outline: 1.5px solid var(--accent-ring-color);
  }
  .row-main {
    flex: 1 1 0;
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: 2px;
  }
  .row-top {
    display: flex;
    align-items: baseline;
    gap: var(--sp-2);
    min-width: 0;
  }
  .r-term {
    font-family: var(--font-cue);
    font-size: var(--fs-ui);
    font-weight: 600;
    color: var(--ink);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .row.active .r-term {
    color: var(--accent-text);
  }
  .r-term.masked {
    color: var(--ink-3);
    letter-spacing: 0.08em;
  }
  .r-romaji {
    flex: 0 1 auto;
    font-size: var(--fs-label);
    color: var(--ink-3);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .row-sub {
    min-width: 0;
  }
  .r-meaning {
    appearance: none;
    border: 0;
    padding: 0;
    background: none;
    display: block;
    width: 100%;
    text-align: left;
    font: inherit;
    font-size: var(--fs-sm);
    color: var(--ink-2);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .r-meaning.is-empty,
  .r-meaning.masked {
    color: var(--ink-3);
    font-style: italic;
  }
  .row-badges {
    flex: 0 0 auto;
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    color: var(--ink-3);
  }
  .r-badge {
    display: inline-flex;
    align-items: center;
    opacity: 0.78;
  }
</style>
