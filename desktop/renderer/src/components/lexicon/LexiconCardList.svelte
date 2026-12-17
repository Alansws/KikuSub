<script lang="ts">
  /** 词库高密度紧凑列表（P1-1）：补齐 ×N / 标签 / 掌握度 / 多选与 Shift 连选，整行打开详情。 */
  import Icon from '../Icon.svelte';
  import { CheckBox, MacButton, VirtualList } from '../ui';
  import { lexicon, familyIndex, toggleSelectCard, selectAllVisible, openLexiconDrawer, setLexiconTag } from '../../lib/lexicon.svelte';
  import type { LexiconCard } from '../../lib/lexiconApi';

  let {
    cards = [],
    mask = 'off',
    visibleIds = [],
    onReveal = undefined,
    onEdit = undefined,
    onDelete = undefined,
  }: {
    cards?: LexiconCard[];
    mask?: 'off' | 'meaning' | 'term';
    visibleIds?: string[];
    onReveal?: (card: LexiconCard) => void;
    onEdit?: (card: LexiconCard) => void;
    onDelete?: (card: LexiconCard) => void;
  } = $props();

  const families = $derived(familyIndex());
  const allSelected = $derived(cards.length > 0 && cards.every((card) => lexicon.selectedIds.includes(card.id)));

  function masked(card: LexiconCard, field: 'term' | 'meaning'): boolean {
    return mask === field && !(lexicon.drawerId === card.id);
  }
</script>

<div class="lex-list" class:selecting={lexicon.selecting}>
<div class="list-head">
  {#if lexicon.selecting}
    <CheckBox
      size="sm"
      ariaLabel="全选当前列表"
      checked={allSelected}
      onclick={() => selectAllVisible(visibleIds)}
    />
  {/if}
  <span class="col-term">词条</span>
  <span class="col-romaji">罗马音</span>
  <span class="col-meaning">释义</span>
  <span class="col-tags">标签</span>
  <span class="col-meta">掌握度</span>
</div>
<VirtualList
  class="rows"
  items={cards}
  estimateSize={() => 40}
  gap={1}
  getKey={(card) => card.id}
  resetKey={`${lexicon.filter}:${lexicon.query}:${lexicon.tag}:${lexicon.sort}`}
>
  {#snippet children(card)}
    <div
      class="row"
      class:selected={lexicon.selectedIds.includes(card.id)}
      data-lex-row={card.id}
      role="button"
      tabindex="0"
      onclick={(e) => {
        if (lexicon.selecting) toggleSelectCard(card.id, visibleIds, e);
        else openLexiconDrawer(card.id);
      }}
      onkeydown={(e) => {
        if (e.target === e.currentTarget && (e.key === 'Enter' || e.key === ' ')) {
          e.preventDefault();
          if (lexicon.selecting) toggleSelectCard(card.id, visibleIds, e as unknown as MouseEvent);
          else openLexiconDrawer(card.id);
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
      <div class="r-term" class:masked={masked(card, 'term')}>
        {masked(card, 'term') ? '•••••' : card.term}
        {#if (card.encounters ?? 1) >= 2}
          <span class="encounter-meta mono" title="遇见过 {card.encounters} 次">×{card.encounters}</span>
        {/if}
      </div>
      <div class="r-romaji mono">{card.romaji?.trim() || '—'}</div>
      <button
        type="button"
        class="r-meaning"
        class:is-empty={!card.meaning?.trim()}
        onclick={(e) => {
          e.stopPropagation();
          if (masked(card, 'meaning')) onReveal?.(card);
          else openLexiconDrawer(card.id);
        }}
      >
        {masked(card, 'meaning') ? '遮罩中' : card.meaning?.trim() || '点击补充释义'}
      </button>
      <div class="r-tags">
        {#each (card.tags ?? []).slice(0, 2) as tag (tag)}
          <button
            type="button"
            class="tag-pill"
            class:on={lexicon.tag === tag}
            title={lexicon.tag === tag ? `取消「${tag}」筛选` : `只看标签「${tag}」`}
            onclick={(e) => {
              e.stopPropagation();
              setLexiconTag(lexicon.tag === tag ? '' : tag);
            }}
          >
            {tag}
          </button>
        {/each}
        {#if families[card.id]?.length}
          <span class="family-pill"><Icon name="family" size={9} />{families[card.id].length}</span>
        {/if}
      </div>
      <div class="r-meta">
        <span class="mastery" title="掌握度 {card.mastery ?? 0}/3">
          {#each [0, 1, 2] as level}
            <i class:on={Number(card.mastery ?? 0) > level}></i>
          {/each}
        </span>
        <span class="example-count" title="例句数">{card.examples?.length ?? 0}例</span>
        <span class="row-acts" onclick={(e) => e.stopPropagation()}>
          <MacButton size="sm" variant="ghost" title="编辑词条" onclick={() => onEdit?.(card)}>
            编辑
          </MacButton>
          <MacButton size="sm" variant="ghost" title="删除词条" onclick={() => onDelete?.(card)}>
            删除
          </MacButton>
        </span>
      </div>
    </div>
  {/snippet}
</VirtualList>
</div>

<style>
  .lex-list {
    flex: 1;
    min-height: 0;
    display: flex;
    flex-direction: column;
  }
  .list-head,
  .row {
    display: grid;
    /* 非多选态没有勾选列：列数必须真的少一列，否则首列会被挤进 34px 里折成竖排。 */
    grid-template-columns:
      minmax(170px, 1.25fr) minmax(110px, 0.8fr) minmax(180px, 1.4fr)
      minmax(110px, 0.7fr) minmax(150px, 0.8fr);
    align-items: center;
    gap: var(--sp-3);
    padding: var(--sp-2) var(--sp-3);
  }
  .lex-list.selecting .list-head,
  .lex-list.selecting .row {
    grid-template-columns:
      34px minmax(170px, 1.25fr) minmax(110px, 0.8fr) minmax(180px, 1.4fr)
      minmax(110px, 0.7fr) minmax(150px, 0.8fr);
  }
  .list-head {
    flex-shrink: 0;
    font-size: var(--fs-label);
    color: var(--ink-3);
    padding-bottom: var(--sp-1);
  }
  .list-head > span {
    min-width: 0;
    white-space: nowrap;
  }
  .row {
    border-radius: var(--rad-control);
    background: var(--surface);
    min-height: 38px;
    cursor: default;
  }
  .row:hover {
    background: var(--raise);
  }
  .row.selected {
    background: var(--accent-soft);
  }
  .r-term {
    font-family: var(--font-cue);
    font-size: var(--fs-heading);
    color: var(--ink);
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    min-width: 0;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .r-term.masked {
    color: var(--ink-3);
    letter-spacing: 0.08em;
  }
  .encounter-meta {
    font-size: var(--fs-label);
    color: var(--ink-3);
    white-space: nowrap;
  }
  .r-romaji {
    font-size: var(--fs-mono);
    color: var(--ink-3);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .r-meaning {
    appearance: none;
    border: 0;
    padding: 0;
    background: none;
    text-align: left;
    font: inherit;
    font-size: var(--fs-sm);
    color: var(--ink-2);
    cursor: default;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .r-meaning.is-empty {
    color: var(--ink-3);
    font-style: italic;
  }
  .r-tags,
  .r-meta {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    min-width: 0;
    flex-wrap: wrap;
  }
  .tag-pill,
  .family-pill {
    display: inline-flex;
    align-items: center;
    gap: 3px;
    padding: 1px var(--sp-2);
    border: 0;
    border-radius: var(--rad-pill);
    background: var(--fill);
    font: inherit;
    font-size: var(--fs-label);
    color: var(--ink-2);
    white-space: nowrap;
    cursor: default;
  }
  .tag-pill:hover,
  .tag-pill.on {
    background: var(--accent-soft);
    color: var(--accent-text);
  }
  .family-pill {
    color: var(--accent-text);
    background: var(--accent-soft);
  }
  .mastery {
    display: inline-flex;
    gap: 3px;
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
  .example-count {
    font-size: var(--fs-label);
    color: var(--ink-3);
    white-space: nowrap;
  }
  .row-acts {
    margin-left: auto;
    display: inline-flex;
    gap: 2px;
    opacity: 0;
    transition: opacity var(--dur-fast) var(--ease);
  }
  .row:hover .row-acts,
  .row:focus-within .row-acts {
    opacity: 1;
  }
  @media (max-width: 1080px) {
    .list-head,
    .row {
      grid-template-columns: minmax(130px, 1.2fr) minmax(140px, 1.4fr) minmax(140px, 0.8fr);
    }
    .lex-list.selecting .list-head,
    .lex-list.selecting .row {
      grid-template-columns: 34px minmax(130px, 1.2fr) minmax(140px, 1.4fr) minmax(140px, 0.8fr);
    }
    .r-tags,
    .col-tags,
    .r-romaji,
    .col-romaji {
      display: none;
    }
  }
</style>
