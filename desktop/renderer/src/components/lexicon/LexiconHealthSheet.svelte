<script lang="ts">
  /** 词库体检（P1）：近形重复 / 括号标签转正 / 缺释义速补 三区块。 */
  import Icon from '../Icon.svelte';
  import { MacButton, ModalSheet, SegmentedControl, type SegmentOption } from '../ui';
  import {
    closeLexiconHealth,
    lexicon,
    mergeLexiconCards,
    relateLexiconCards,
    migrateBracketTags,
    openLexiconDrawer,
    sweepLexiconOrphanAudio,
    isIncomplete,
  } from '../../lib/lexicon.svelte';
  import { extractBracketTags } from '../../lib/lexiconReview';

  const tabs: SegmentOption[] = [
    { value: 'near', label: '近形重复' },
    { value: 'brackets', label: '括号标签转正' },
    { value: 'missing', label: '缺释义速补' },
    { value: 'audio', label: '原声切片' },
  ];
  let tab = $state('near');

  function formatBytes(bytes: number): string {
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  }

  const bracketCards = $derived(
    lexicon.cards.filter((card) => extractBracketTags(card.meaning ?? '').length > 0),
  );
  const missingCards = $derived(lexicon.cards.filter((card) => isIncomplete(card)));
</script>

<ModalSheet
  bind:open={lexicon.healthOpen}
  title="词库体检"
  subtitle="近形重复、括号标签、缺释义都集中在这里"
  width={720}
  onclose={closeLexiconHealth}
>
  <div class="health-sheet" data-lex-health>
    <SegmentedControl options={tabs} value={tab} size="sm" ariaLabel="体检区块" onchange={(value) => (tab = value)} />

    {#if tab === 'near'}
      {#if lexicon.healthBusy}
        <p class="muted">正在比对…</p>
      {:else if !lexicon.healthRows.length}
        <p class="muted">没有发现近形重复，词库挺干净的。</p>
      {:else}
        {#each lexicon.healthRows as row (row.left_id + ':' + row.right_id)}
          <div class="health-row" data-lex-health-row>
            <span class="health-pair">
              <span class="health-term">{row.left_term}</span>
              <span class="health-vs">↔</span>
              <span class="health-term">{row.right_term}</span>
            </span>
            <span class="health-sim mono">{Math.round(row.similarity * 100)}%</span>
            {#if row.prefix}<span class="health-kind">派生关系</span>{/if}
            <div class="health-acts">
              <MacButton size="sm" variant="ghost" onclick={() => void mergeLexiconCards(row.left_id, row.right_id)}>
                并进「{row.left_term}」
              </MacButton>
              <MacButton size="sm" variant="ghost" onclick={() => void mergeLexiconCards(row.right_id, row.left_id)}>
                并进「{row.right_term}」
              </MacButton>
              <MacButton size="sm" variant="ghost" onclick={() => void relateLexiconCards(row.left_id, row.right_id)}>
                设为关联词
              </MacButton>
            </div>
          </div>
        {/each}
      {/if}
    {:else if tab === 'brackets'}
      <p class="muted">
        有 {bracketCards.length} 条词的释义里还写着「【...】」手写标签。一键抽取为正式标签并清理括号（一步撤销）。
      </p>
      {#if bracketCards.length}
        <div class="bracket-preview">
          {#each bracketCards.slice(0, 12) as card (card.id)}
            <div class="bracket-row">
              <span class="bracket-term">{card.term}</span>
              <span class="bracket-tags">{extractBracketTags(card.meaning ?? '').join(' / ')}</span>
            </div>
          {/each}
          {#if bracketCards.length > 12}
            <p class="muted">另有 {bracketCards.length - 12} 条</p>
          {/if}
        </div>
        <MacButton variant="primary" onclick={() => void migrateBracketTags()}>
          一键转正 {bracketCards.length} 条
        </MacButton>
      {:else}
        <p class="muted">没有需要转正的括号标签。</p>
      {/if}
    {:else if tab === 'missing'}
      {#if !missingCards.length}
        <p class="muted">所有词条都写好释义了。</p>
      {:else}
        <p class="muted">还差 {missingCards.length} 条没有中文释义，点开直接补。</p>
        <div class="missing-list">
          {#each missingCards.slice(0, 30) as card (card.id)}
            <button type="button" class="missing-row" onclick={() => { closeLexiconHealth(); openLexiconDrawer(card.id); }}>
              <span class="missing-term">{card.term}</span>
              <span class="missing-romaji mono">{card.romaji || '—'}</span>
              <Icon name="chevron-right" size={10} />
            </button>
          {/each}
          {#if missingCards.length > 30}
            <p class="muted">另有 {missingCards.length - 30} 条</p>
          {/if}
        </div>
      {/if}
    {:else}
      {#if lexicon.audioStats}
        <div class="bracket-preview" data-lex-health-audio>
          <div class="bracket-row">
            <span>本地切片总数</span>
            <span class="mono">{lexicon.audioStats.clips} 个 · {formatBytes(lexicon.audioStats.total_bytes)}</span>
          </div>
          <div class="bracket-row">
            <span>当前词卡引用</span>
            <span class="mono">{lexicon.audioStats.referenced} 个</span>
          </div>
          <div class="bracket-row">
            <span>孤儿切片（已无词卡引用，默认保留 7 天以供撤销）</span>
            <span class="mono">{lexicon.audioStats.orphans} 个</span>
          </div>
        </div>
        {#if lexicon.audioStats.orphans > 0}
          <MacButton variant="primary" size="sm" onclick={() => void sweepLexiconOrphanAudio()}>
            立即清理 {lexicon.audioStats.orphans} 个孤儿切片
          </MacButton>
        {:else}
          <p class="muted">没有孤儿原声切片需要清理。</p>
        {/if}
      {:else}
        <p class="muted">尚未生成原声切片。</p>
      {/if}
    {/if}
  </div>

  {#snippet footer()}
    <div class="health-foot">
      <span class="muted">合并 / 转正都可 ⌘Z 撤回</span>
      <MacButton size="sm" variant="ghost" onclick={closeLexiconHealth}>关闭</MacButton>
    </div>
  {/snippet}
</ModalSheet>

<style>
  .health-sheet {
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
    padding: var(--sp-3) var(--sp-4);
    max-height: 60vh;
    overflow: auto;
  }
  .muted {
    margin: 0;
    font-size: var(--fs-sm);
    color: var(--ink-3);
  }
  .health-row {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding: var(--sp-2);
    border-radius: var(--rad-control);
    background: var(--well);
    flex-wrap: wrap;
  }
  .health-pair {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    font-family: var(--font-cue);
    color: var(--ink);
  }
  .health-vs {
    color: var(--ink-3);
  }
  .health-sim {
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .health-kind {
    font-size: var(--fs-label);
    color: var(--accent-text);
  }
  .health-acts {
    margin-left: auto;
    display: inline-flex;
    gap: var(--sp-1);
    flex-wrap: wrap;
  }
  .bracket-preview,
  .missing-list {
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
  }
  .bracket-row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
    padding: var(--sp-2);
    border-radius: var(--rad-control);
    background: var(--well);
    font-size: var(--fs-sm);
  }
  .bracket-term,
  .missing-term {
    font-family: var(--font-cue);
    color: var(--ink);
  }
  .bracket-tags,
  .missing-romaji {
    color: var(--ink-3);
    font-size: var(--fs-label);
  }
  .missing-row {
    appearance: none;
    border: 0;
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding: var(--sp-2);
    border-radius: var(--rad-control);
    background: var(--well);
    font: inherit;
    text-align: left;
    cursor: default;
  }
  .missing-row:hover {
    background: var(--well-hover);
  }
  .missing-row :global(svg) {
    margin-left: auto;
    color: var(--ink-3);
  }
  .health-foot {
    display: flex;
    align-items: center;
    justify-content: space-between;
    width: 100%;
  }
</style>
