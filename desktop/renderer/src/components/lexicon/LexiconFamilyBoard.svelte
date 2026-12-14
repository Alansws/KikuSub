<script lang="ts">
  /**
   * 词族独立工作区（P2-2）：顶部「发现 N 组潜在词族」折叠条 + 建议簇操作
   * （采纳建族 / 设为横向关联 / 合并重复 / 忽略），主区词族容器卡（母词头 +
   * 树枝子卡 + 构词差异高亮 + 横向关联胶囊 + 单族复习），未归组词条。
   */
  import Icon from '../Icon.svelte';
  import { MacButton } from '../ui';
  import { confirmSheet } from '../../lib/confirmSheet.svelte';
  import {
    lexicon,
    linkLexiconParent,
    linkLexiconRelated,
    mergeLexiconCards,
    ignoreFamilySuggestion,
    openLexiconDrawer,
  } from '../../lib/lexicon.svelte';
  import { buildFamilyTree, diffTermParts } from '../../lib/lexiconFamily';
  import { openReviewStage } from '../../lib/lexiconReviewStore.svelte';
  import { api } from '../../lib/api';
  import type { LexiconFamilySuggestion } from '../../lib/lexiconApi';
  import { toast } from '../../lib/store.svelte';

  let {
    focusId = '',
    onFocusConsumed = undefined,
  }: { focusId?: string; onFocusConsumed?: () => void } = $props();

  let suggestions = $state<LexiconFamilySuggestion[]>([]);
  let clusters = $state<{ parent_id: string; parent_term: string; children: LexiconFamilySuggestion[] }[]>([]);
  let loading = $state(false);
  let open = $state(true);
  let busyKey = $state('');

  const tree = $derived(buildFamilyTree(lexicon.cards));

  async function loadSuggestions() {
    loading = true;
    try {
      const data = await api.lexiconFamilySuggestions();
      suggestions = data.pairs ?? [];
      clusters = (data.clusters ?? []) as typeof clusters;
    } catch (err) {
      toast((err as Error).message, 'error');
    } finally {
      loading = false;
    }
  }

  async function adopt(row: LexiconFamilySuggestion) {
    busyKey = row.key;
    try {
      if (row.action === 'merge') {
        const ok = await confirmSheet({
          title: '合并重复词条？',
          message: `把「${row.child_term}」并进「${row.parent_term}」？\n\n例句、遇见次数、标签、子卡与关联都会迁移，⌘Z 可撤回。`,
          confirmLabel: '合并',
        });
        if (ok) await mergeLexiconCards(row.parent_id, row.child_id);
      } else {
        await linkLexiconParent(row.child_id, row.parent_id);
      }
      await loadSuggestions();
    } finally {
      busyKey = '';
    }
  }

  async function relate(row: LexiconFamilySuggestion) {
    busyKey = row.key;
    try {
      await linkLexiconRelated(row.parent_id, row.child_id);
      await loadSuggestions();
    } finally {
      busyKey = '';
    }
  }

  async function ignore(row: LexiconFamilySuggestion) {
    busyKey = row.key;
    try {
      await ignoreFamilySuggestion(row.parent_id, row.child_id);
      await loadSuggestions();
      toast('已忽略这条建议');
    } finally {
      busyKey = '';
    }
  }

  function parts(parentTerm: string, childTerm: string) {
    return diffTermParts(parentTerm, childTerm);
  }

  let focused = $state('');
  $effect(() => {
    if (!focusId) return;
    focused = focusId;
    onFocusConsumed?.();
    if (typeof document !== 'undefined') {
      document.querySelector(`[data-lex-family-root="${CSS.escape(focusId)}"]`)?.scrollIntoView({ block: 'center' });
    }
  });

  $effect(() => {
    void loadSuggestions();
  });
</script>

<section class="family-board" data-lex-family-board>
  <div class="discover" class:open>
    <button type="button" class="discover-head" aria-expanded={open} onclick={() => (open = !open)}>
      <Icon name={open ? 'chevron-down' : 'chevron-right'} size={11} />
      <span class="discover-title">
        发现 {loading ? '…' : clusters.length} 组潜在词族
        {#if suggestions.length}
          <span class="discover-sub">· {suggestions.length} 对建议</span>
        {/if}
      </span>
    </button>
    {#if open}
      <div class="discover-body">
        {#if loading}
          <p class="muted">正在本地比对词形…</p>
        {:else if !clusters.length}
          <p class="muted">没有发现新的潜在词族（已忽略或已关联的不会重复推荐）。</p>
        {:else}
          {#each clusters as cluster (cluster.parent_id)}
            <div class="cluster-row" data-lex-family-cluster>
              <div class="cluster-title">
                <span class="cluster-parent">{cluster.parent_term}</span>
                <span class="muted">→ {cluster.children.length} 个建议</span>
              </div>
              {#each cluster.children as row (row.key)}
                <div class="suggestion" data-lex-family-suggestion>
                  <span class="sug-text">
                    <b>{row.parent_term}</b>
                    <span class="muted"> ← {row.child_term}</span>
                    {#if row.kind === 'near_duplicate'}
                      <span class="sug-tag merge">合并</span>
                    {:else if row.kind === 'stem'}
                      <span class="sug-tag">词干</span>
                    {:else}
                      <span class="sug-tag">派生</span>
                    {/if}
                  </span>
                  <div class="sug-acts">
                    <MacButton
                      size="sm"
                      variant={row.action === 'merge' ? 'ghost' : 'secondary'}
                      disabled={busyKey === row.key}
                      onclick={() => void adopt(row)}
                    >
                      {row.action === 'merge' ? '合并重复' : '采纳建族'}
                    </MacButton>
                    {#if row.action !== 'merge'}
                      <MacButton size="sm" variant="ghost" disabled={busyKey === row.key} onclick={() => void relate(row)}>
                        设为横向关联
                      </MacButton>
                    {/if}
                    <MacButton size="sm" variant="ghost" disabled={busyKey === row.key} onclick={() => void ignore(row)}>
                      忽略
                    </MacButton>
                  </div>
                </div>
              {/each}
            </div>
          {/each}
        {/if}
      </div>
    {/if}
  </div>

  {#if tree.families.length}
    <div class="families">
      {#each tree.families as family (family.parent.id)}
        <article
          class="family-card"
          class:focused={family.parent.id === focused}
          data-lex-family-root={family.parent.id}
        >
          <header class="family-head">
            <div class="family-title">
              <h2 class="family-term">{family.parent.term}</h2>
              {#if family.parent.romaji}
                <span class="romaji mono">{family.parent.romaji}</span>
              {/if}
              {#if family.parent.meaning}
                <p class="family-meaning">{family.parent.meaning}</p>
              {/if}
            </div>
            <div class="family-meta">
              <span class="muted">遇见 {family.children.reduce((sum, child) => sum + Number(child.encounters ?? 1), Number(family.parent.encounters ?? 1))} 次</span>
              <MacButton size="sm" variant="ghost" onclick={() => openLexiconDrawer(family.parent.id)}>
                详情
              </MacButton>
              <MacButton size="sm" variant="ghost" onclick={() => void openReviewStage('all', 20)}>
                复习这一族
              </MacButton>
            </div>
          </header>

          <ul class="branches">
            {#each family.children as child (child.id)}
              {@const split = parts(family.parent.term, child.term)}
              <li class="branch">
                <span class="branch-line" aria-hidden="true"></span>
                <button
                  type="button"
                  class="branch-card"
                  title={child.meaning || child.term}
                  onclick={() => openLexiconDrawer(child.id)}
                >
                  <span class="branch-term">
                    {#if split.common && !split.prefix && !split.suffix}
                      <span class="dim">{family.parent.term.slice(0, family.parent.term.indexOf(split.common) >= 0 ? family.parent.term.indexOf(split.common) : 0)}</span>
                      <span class="dim">{split.common}</span>
                      <span class="add">{split.added}</span>
                    {:else if split.common && split.prefix}
                      <span class="dim">{split.common}</span>
                      <span class="add">{split.added}</span>
                    {:else if split.common && split.suffix}
                      <span class="add">{split.added}</span>
                      <span class="dim">{split.common}</span>
                    {:else}
                      {child.term}
                    {/if}
                  </span>
                  <span class="branch-romaji mono">{child.romaji || ''}</span>
                  {#if child.meaning}
                    <span class="branch-meaning">{child.meaning}</span>
                  {/if}
                  {#if (child.encounters ?? 1) >= 2}
                    <span class="enc mono">×{child.encounters}</span>
                  {/if}
                </button>
              </li>
            {/each}
          </ul>

          {#if family.related.length}
            <footer class="related-row">
              <span class="muted">↔ 横向关联</span>
              {#each family.related as item (item.id)}
                <button type="button" class="related-pill" onclick={() => openLexiconDrawer(item.id)}>
                  {item.term}
                </button>
              {/each}
            </footer>
          {/if}
        </article>
      {/each}
    </div>
  {/if}

  {#if tree.ungrouped.length}
    <div class="ungrouped">
      <button type="button" class="ungrouped-head" aria-expanded="false">
        <Icon name="chevron-right" size={10} />
        未归组词条（{tree.ungrouped.length}）
      </button>
      <div class="ungrouped-list">
        {#each tree.ungrouped.slice(0, 60) as card (card.id)}
          <button
            type="button"
            class="ungrouped-chip"
            title="打开详情，可设为已有词族的母卡或衍生"
            onclick={() => openLexiconDrawer(card.id)}
          >
            {card.term}
          </button>
        {/each}
        {#if tree.ungrouped.length > 60}
          <span class="muted">另有 {tree.ungrouped.length - 60} 个</span>
        {/if}
      </div>
    </div>
  {/if}
</section>

<style>
  .family-board {
    flex: 1;
    min-height: 0;
    overflow: auto;
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
    padding-bottom: var(--sp-4);
  }
  .discover {
    border-radius: var(--rad-card);
    background: var(--surface);
    box-shadow: var(--shadow-card);
  }
  .discover-head {
    appearance: none;
    border: 0;
    width: 100%;
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding: var(--sp-2) var(--sp-3);
    background: none;
    color: var(--ink);
    font: inherit;
    font-size: var(--fs-ui);
    font-weight: 550;
    text-align: left;
    cursor: default;
  }
  .discover-title {
    display: inline-flex;
    align-items: baseline;
    gap: var(--sp-2);
  }
  .discover-sub {
    font-size: var(--fs-label);
    font-weight: 400;
    color: var(--ink-3);
  }
  .discover-body {
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
    padding: 0 var(--sp-3) var(--sp-3);
  }
  .cluster-row {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    padding: var(--sp-2) var(--sp-3);
    border-radius: var(--rad-control);
    background: var(--well);
  }
  .cluster-title {
    display: flex;
    align-items: baseline;
    gap: var(--sp-2);
  }
  .cluster-parent {
    font-family: var(--font-cue);
    font-size: var(--fs-heading);
    font-weight: 600;
    color: var(--ink);
  }
  .suggestion {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-3);
    flex-wrap: wrap;
  }
  .sug-text {
    font-size: var(--fs-sm);
    color: var(--ink-2);
    min-width: 0;
    overflow-wrap: anywhere;
  }
  .sug-tag {
    display: inline-block;
    margin-left: var(--sp-2);
    padding: 1px var(--sp-2);
    border-radius: var(--rad-pill);
    background: var(--accent-soft);
    color: var(--accent-text);
    font-size: var(--fs-label);
  }
  .sug-tag.merge {
    background: var(--danger-soft);
    color: var(--danger);
  }
  .sug-acts {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    flex-wrap: wrap;
  }
  .families {
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
  }
  .family-card {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    padding: var(--sp-3);
    border-radius: var(--rad-card);
    background: var(--surface);
    box-shadow: var(--shadow-card);
    min-width: 0;
  }
  .family-card.focused {
    outline: 1.5px solid var(--accent-ring-color);
  }
  .family-head {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: var(--sp-3);
    flex-wrap: wrap;
  }
  .family-title {
    min-width: 0;
  }
  .family-term {
    margin: 0;
    font-family: var(--font-cue);
    font-size: 20px;
    font-weight: 650;
    color: var(--ink);
  }
  .romaji {
    display: block;
    margin-top: 2px;
    font-size: var(--fs-mono);
    color: var(--ink-3);
  }
  .family-meaning {
    margin: var(--sp-1) 0 0;
    font-size: var(--fs-sm);
    color: var(--ink-2);
  }
  .family-meta {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-2);
    flex-wrap: wrap;
  }
  .muted {
    margin: 0;
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .branches {
    list-style: none;
    margin: 0;
    padding: 0 0 0 var(--sp-2);
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
  .branch {
    position: relative;
    display: flex;
    align-items: stretch;
    gap: var(--sp-2);
  }
  .branch-line {
    flex: 0 0 auto;
    width: 14px;
    border-left: 1px solid var(--line);
    border-bottom: 1px solid var(--line);
    border-bottom-left-radius: var(--rad-control);
    margin-top: -4px;
    opacity: 0.8;
  }
  .branch-card {
    appearance: none;
    flex: 1;
    min-width: 0;
    display: flex;
    flex-direction: column;
    align-items: flex-start;
    gap: 2px;
    padding: var(--sp-2) var(--sp-3);
    border: 0;
    border-radius: var(--rad-control);
    background: var(--well);
    font: inherit;
    text-align: left;
    color: var(--ink);
    cursor: default;
  }
  .branch-card:hover {
    background: var(--well-hover);
  }
  .branch-term {
    font-family: var(--font-cue);
    font-size: var(--fs-cue);
    line-height: 1.45;
    overflow-wrap: anywhere;
  }
  .dim {
    color: var(--ink-3);
  }
  .add {
    color: var(--accent-text);
    font-weight: 650;
    background: var(--accent-soft);
    border-radius: var(--rad-xs);
    padding: 0 2px;
  }
  .branch-romaji {
    font-size: var(--fs-mono);
    color: var(--ink-3);
  }
  .branch-meaning {
    font-size: var(--fs-sm);
    color: var(--ink-2);
  }
  .enc {
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .related-row {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    flex-wrap: wrap;
    padding-top: var(--sp-2);
    border-top: 0.5px solid var(--separator-soft);
  }
  .related-pill {
    appearance: none;
    border: 0;
    padding: 1px var(--sp-2);
    border-radius: var(--rad-pill);
    background: var(--accent-soft);
    color: var(--accent-text);
    font: inherit;
    font-size: var(--fs-label);
    cursor: default;
  }
  .ungrouped {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
  .ungrouped-head {
    appearance: none;
    border: 0;
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    padding: 0;
    background: none;
    color: var(--ink-3);
    font: inherit;
    font-size: var(--fs-label);
  }
  .ungrouped-list {
    display: flex;
    flex-wrap: wrap;
    gap: var(--sp-1);
  }
  .ungrouped-chip {
    appearance: none;
    border: 0;
    padding: 2px var(--sp-2);
    border-radius: var(--rad-pill);
    background: var(--well);
    color: var(--ink-2);
    font: inherit;
    font-size: var(--fs-sm);
    cursor: default;
  }
</style>
