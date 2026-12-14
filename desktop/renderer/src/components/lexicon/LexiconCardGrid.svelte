<script lang="ts">
  /**
   * 词库卡片网格（P1-1）：清爽 4 要素——词条 + ×N + 掌握度点 / 罗马音 /
   * 释义（单击原地改 + Tab 连打）/ 底栏（标签 + 影片/例句数 + 词族 N）。
   */
  import { tick } from 'svelte';
  import Icon from '../Icon.svelte';
  import { IconButton } from '../ui';
  import {
    isIncomplete,
    lexicon,
    nextIncompleteCard,
    saveInlineMeaning,
    openLexiconDrawer,
    toggleSelectCard,
  } from '../../lib/lexicon.svelte';
  import { familyIndex } from '../../lib/lexicon.svelte';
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
  let lastSelectEvent = null as MouseEvent | null;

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
    if (!lexicon.selecting) return;
    toggleSelectCard(card.id, visibleIds, e);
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
</script>

<div class="grid">
  {#each cards as card (card.id)}
    <article
      class="card"
      class:is-masked={mask !== 'off'}
      class:selected={lexicon.selectedIds.includes(card.id)}
      data-lex-card={card.id}
      data-lex-depth="0"
      onclick={(e) => selectCard(card, e)}
    >
      <div class="card-head">
        {#if lexicon.selecting}
          <input
            type="checkbox"
            class="sel-box"
            aria-label="选择「{card.term}」"
            checked={lexicon.selectedIds.includes(card.id)}
            onclick={(e) => e.stopPropagation()}
            onchange={(e) => toggleSelectCard(card.id, visibleIds, e as unknown as MouseEvent)}
          />
        {/if}
        <h2
          class="term"
          class:masked={masked(card, 'term')}
          title={masked(card, 'term') ? '点击揭晓' : card.term}
          onclick={(e) => {
            e.stopPropagation();
            if (masked(card, 'term')) onReveal?.(card);
            else openLexiconDrawer(card.id);
          }}
        >
          {masked(card, 'term') ? '•••••' : card.term}
        </h2>
        {#if (card.encounters ?? 1) >= 2}
          <span
            class="encounter-badge mono"
            title="遇见过 {card.encounters} 次{card.last_seen_at
              ? ` · 最近：${formatSeen(card.last_seen_at)}`
              : ''}"
          >
            ×{card.encounters}
          </span>
        {/if}
        <div class="card-acts" onclick={(e) => e.stopPropagation()}>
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
      </div>

      <div class="sub-row">
        <span class="romaji mono" class:is-empty={!card.romaji?.trim()}>
          {card.romaji?.trim() || '—'}
        </span>
        <span class="mastery" title="掌握度 {card.mastery ?? 0}/3">
          {#each [0, 1, 2] as level}
            <i class:on={Number(card.mastery ?? 0) > level}></i>
          {/each}
        </span>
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
          title="单击原地修改释义"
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
          <span class="tag-pill">{tag}</span>
        {/each}
        {#if (card.examples?.length ?? 0) > 0 || (card.encounters ?? 1) > 1}
          <span class="meta">
            <Icon name="film" size={9} />
            {filmCount(card)}部片 · {card.examples?.length ?? 0}例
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
      </div>
    </article>
  {/each}
</div>

<style>
  .grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(238px, 1fr));
    gap: var(--sp-3);
    align-content: start;
    padding-bottom: var(--sp-4);
  }
  .card {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    padding: var(--sp-3);
    border-radius: var(--rad-card);
    background: var(--surface);
    box-shadow: var(--shadow-card);
    min-width: 0;
  }
  .card.selected {
    outline: 1.5px solid var(--accent-ring-color);
    background: var(--accent-soft);
  }
  .card-head {
    display: flex;
    align-items: flex-start;
    gap: var(--sp-2);
    min-width: 0;
  }
  .sel-box {
    margin: 3px 0 0;
    accent-color: var(--accent);
  }
  .term {
    flex: 1;
    min-width: 0;
    margin: 0;
    font-family: var(--font-cue);
    font-size: 20px;
    font-weight: 600;
    line-height: 1.25;
    color: var(--ink);
    overflow-wrap: anywhere;
  }
  .term.masked {
    color: var(--ink-3);
  }
  .encounter-badge {
    flex: 0 0 auto;
    padding: 1px var(--sp-2);
    border-radius: var(--rad-pill);
    background: var(--well);
    color: var(--ink-2);
    font-size: var(--fs-mono);
  }
  .card-acts {
    display: inline-flex;
    gap: 1px;
    opacity: 0.15;
    transition: opacity var(--dur-fast) var(--ease);
  }
  .card:hover .card-acts,
  .card:focus-within .card-acts {
    opacity: 1;
  }
  .sub-row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
  }
  .romaji {
    font-size: var(--fs-mono);
    color: var(--ink-3);
    overflow-wrap: anywhere;
  }
  .romaji.is-empty {
    opacity: 0.5;
  }
  .mastery {
    display: inline-flex;
    gap: 3px;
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
  .meaning {
    appearance: none;
    border: 0;
    padding: 0;
    background: none;
    text-align: left;
    font: inherit;
    font-size: var(--fs-ui);
    line-height: 1.45;
    color: var(--ink-2);
    cursor: default;
    white-space: pre-wrap;
    overflow-wrap: anywhere;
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
    padding: 0 var(--sp-2);
    border-radius: var(--rad-control);
    border: 0.5px solid var(--accent-ring-color);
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
    flex-wrap: wrap;
    margin-top: auto;
  }
  .tag-pill,
  .meta,
  .family-pill {
    display: inline-flex;
    align-items: center;
    gap: 3px;
    padding: 1px var(--sp-2);
    border-radius: var(--rad-pill);
    font-size: var(--fs-label);
    line-height: 1.4;
    color: var(--ink-3);
    background: var(--well);
    white-space: nowrap;
  }
  .family-pill {
    appearance: none;
    border: 0;
    font: inherit;
    font-size: var(--fs-label);
    color: var(--accent-text);
    background: var(--accent-soft);
  }
</style>
