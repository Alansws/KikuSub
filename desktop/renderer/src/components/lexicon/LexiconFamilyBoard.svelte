<script lang="ts">
  /**
   * 词族独立工作区（P2-2，2026-12-15 重排主次）：
   * - 首屏 C 位：用户已建的父子词族树（无词族时给清晰空态 + 「+ 新建词族」）；
   * - 「潜在词族建议」默认折叠为顶部轻量次级入口，支持「全部忽略」；
   * - 母卡头部直达「+ 添子卡 / + 挂已有词」；
   * - 「未归组词条」默认折叠，展开后支持搜索过滤、点击看详情与一键挂入母卡；
   * - 去灰砖：建议簇 / 子卡统一用 `--surface` + 极细 `--line-2` 分隔与清晰树形连线。
   */
  import Icon from '../Icon.svelte';
  import { MacButton, ModalSheet, SelectControl } from '../ui';
  import { confirmSheet } from '../../lib/confirmSheet.svelte';
  import {
    captureDerivedFrom,
    createLexiconFamily,
    ignoreAllFamilySuggestions,
    ignoreFamilySuggestion,
    lexicon,
    lexiconParentCandidates,
    linkLexiconParent,
    linkLexiconRelated,
    mergeLexiconCards,
    openLexiconDrawer,
  } from '../../lib/lexicon.svelte';
  import { buildFamilyTree, diffTermParts } from '../../lib/lexiconFamily';
  import { openReviewStage } from '../../lib/lexiconReviewStore.svelte';
  import { api } from '../../lib/api';
  import type { LexiconCard, LexiconFamilySuggestion } from '../../lib/lexiconApi';
  import { toast } from '../../lib/store.svelte';

  let {
    focusId = '',
    onFocusConsumed = undefined,
  }: { focusId?: string; onFocusConsumed?: () => void } = $props();

  let suggestions = $state<LexiconFamilySuggestion[]>([]);
  let clusters = $state<{ parent_id: string; parent_term: string; children: LexiconFamilySuggestion[] }[]>([]);
  let loading = $state(false);
  /** 潜在词族建议默认折叠，不再占满首屏。 */
  let open = $state(false);
  let busyKey = $state('');

  /** 每张母卡自己的「挂已有词」面板开关 + 搜索词。 */
  let attachFor = $state('');
  let attachQuery = $state('');

  /** 未归组词条默认折叠 + 搜索过滤。 */
  let ungroupedOpen = $state(false);
  let ungroupedQuery = $state('');

  /** 新建词族弹窗。 */
  let createOpen = $state(false);
  let createTerm = $state('');
  let createRomaji = $state('');
  let createMeaning = $state('');
  let createChild = $state('');
  let creating = $state(false);

  const tree = $derived(buildFamilyTree(lexicon.cards));
  const cardById = $derived(new Map(lexicon.cards.map((card) => [card.id, card])));
  const ungroupedCards = $derived(
    tree.ungrouped
      .map((card) => cardById.get(card.id))
      .filter((card): card is LexiconCard => Boolean(card)),
  );

  const ungroupedRows = $derived.by(() => {
    const needle = ungroupedQuery.trim().toLowerCase();
    if (!needle) return ungroupedCards;
    return ungroupedCards.filter((card) =>
      [card.term, card.romaji, card.meaning].some((field) =>
        String(field ?? '').toLowerCase().includes(needle),
      ),
    );
  });

  const attachCandidates = $derived.by(() => {
    if (!attachFor) return [];
    const needle = attachQuery.trim().toLowerCase();
    return ungroupedCards
      .filter((card) => card.id !== attachFor)
      .filter(
        (card) =>
          !needle ||
          [card.term, card.romaji, card.meaning].some((field) =>
            String(field ?? '').toLowerCase().includes(needle),
          ),
      )
      .slice(0, 40);
  });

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

  async function ignoreAll() {
    busyKey = '__all__';
    try {
      const ok = await ignoreAllFamilySuggestions();
      if (ok) await loadSuggestions();
    } finally {
      busyKey = '';
    }
  }

  function parts(parentTerm: string, childTerm: string) {
    return diffTermParts(parentTerm, childTerm);
  }

  function parentCardOf(id: string): LexiconCard | null {
    return cardById.get(id) ?? null;
  }

  function toggleAttach(parentId: string) {
    if (attachFor === parentId) {
      attachFor = '';
      return;
    }
    attachFor = parentId;
    attachQuery = '';
  }

  async function attachChild(parentId: string, childId: string) {
    const ok = await linkLexiconParent(childId, parentId);
    if (ok) {
      await loadSuggestions();
      if (!tree.ungrouped.length) attachFor = '';
    }
  }

  async function assignParent(child: LexiconCard, parentId: string) {
    if (!parentId) return;
    const ok = await linkLexiconParent(child.id, parentId);
    if (ok) await loadSuggestions();
  }

  function openCreate() {
    createTerm = '';
    createRomaji = '';
    createMeaning = '';
    createChild = '';
    createOpen = true;
  }

  async function submitCreate() {
    if (!createTerm.trim() || creating) return;
    creating = true;
    const created = await createLexiconFamily({
      term: createTerm,
      romaji: createRomaji,
      meaning: createMeaning,
      childTerm: createChild,
    });
    creating = false;
    if (!created) return;
    createOpen = false;
    await loadSuggestions();
  }

  /** 未归组词条可选母卡：排除自己与自己的后代（防成环）。 */
  function parentOptionsFor(card: LexiconCard): LexiconCard[] {
    return lexiconParentCandidates(card.id);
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
  <header class="board-head">
    <div class="board-title">
      <b>词族</b>
      <span class="board-sub">{tree.families.length} 个词族 · {tree.ungrouped.length} 个未归组</span>
    </div>
    <div class="board-acts">
      <button
        type="button"
        class="discover-toggle"
        class:pending={clusters.length > 0}
        aria-expanded={open}
        data-lex-discover-toggle
        title={clusters.length > 0
          ? `有 ${clusters.length} 组待处理建议，点击展开`
          : '本地比对词形给出的潜在词族建议'}
        onclick={() => (open = !open)}
      >
        <Icon name={open ? 'chevron-down' : 'chevron-right'} size={11} />
        <span>潜在词族建议</span>
        <span class="discover-count">{loading ? '…' : clusters.length} 组</span>
      </button>
      <MacButton size="sm" variant="primary" data-lex-family-new onclick={openCreate}>
        <Icon name="plus" size={11} />
        新建词族
      </MacButton>
    </div>
  </header>

  {#if open}
    <div class="discover-body" data-lex-discover-body>
      {#if loading}
        <p class="muted">正在本地比对词形…</p>
      {:else if !clusters.length}
        <p class="muted">没有发现新的潜在词族（已忽略或已关联的不会重复推荐）。</p>
      {:else}
        <div class="discover-bar">
          <span class="muted">{suggestions.length} 对建议 · 只差助词尾巴的噪声已过滤</span>
          <MacButton size="sm" variant="ghost" disabled={busyKey === '__all__'} onclick={() => void ignoreAll()}>
            全部忽略
          </MacButton>
        </div>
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

  {#if tree.families.length}
    <div class="families">
      {#each tree.families as family (family.parent.id)}
        {@const fullParent = parentCardOf(family.parent.id)}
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

          <div class="family-actions">
            <MacButton
              size="sm"
              variant="secondary"
              data-lex-family-add-child={family.parent.id}
              title="新建一张衍生子卡并自动挂到这个母卡下"
              onclick={() => fullParent && captureDerivedFrom(fullParent)}
            >
              <Icon name="plus" size={10} />
              添子卡
            </MacButton>
            <MacButton
              size="sm"
              variant="ghost"
              active={attachFor === family.parent.id}
              data-lex-family-attach={family.parent.id}
              title="从已收录但未归组的词条里挑一个挂进来"
              onclick={() => toggleAttach(family.parent.id)}
            >
              <Icon name="family" size={10} />
              挂已有词
            </MacButton>
          </div>

          {#if attachFor === family.parent.id}
            <div class="attach-panel" data-lex-attach-panel>
              <input
                class="attach-search"
                value={attachQuery}
                placeholder="搜索未归组词条，点「挂入」"
                autocomplete="off"
                oninput={(e) => (attachQuery = e.currentTarget.value)}
              />
              {#if attachCandidates.length}
                <div class="attach-list">
                  {#each attachCandidates as candidate (candidate.id)}
                    <button
                      type="button"
                      class="attach-item"
                      title="查看详情"
                      onclick={() => openLexiconDrawer(candidate.id)}
                    >
                      <span class="attach-term">{candidate.term}</span>
                      {#if candidate.meaning}
                        <span class="attach-meaning">{candidate.meaning}</span>
                      {/if}
                    </button>
                    <MacButton
                      size="sm"
                      variant="secondary"
                      data-lex-attach-btn={candidate.id}
                      onclick={() => void attachChild(family.parent.id, candidate.id)}
                    >
                      挂入
                    </MacButton>
                  {/each}
                </div>
              {:else}
                <p class="muted">{attachQuery.trim() ? '没有匹配的未归组词条。' : '没有未归组的词条了。'}</p>
              {/if}
            </div>
          {/if}

          <ul class="branches">
            {#each family.children as child (child.id)}
              {@const split = parts(family.parent.term, child.term)}
              <li class="branch">
                <span class="branch-line" aria-hidden="true"></span>
                <button
                  type="button"
                  class="branch-card"
                  data-row-hit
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
                <MacButton size="sm" variant="ghost" onclick={() => openLexiconDrawer(item.id)}>
                  {item.term}
                </MacButton>
              {/each}
            </footer>
          {/if}
        </article>
      {/each}
    </div>
  {:else}
    <div class="family-empty" data-lex-family-empty>
      <Icon name="family" size={20} />
      <p class="empty-title">还没有词族</p>
      <p class="empty-hint">先建一张母卡，再给它添衍生子卡，或把已收录的未归组词条挂进来。</p>
      <MacButton variant="primary" size="sm" onclick={openCreate}>
        <Icon name="plus" size={11} />
        新建词族
      </MacButton>
    </div>
  {/if}

  {#if tree.ungrouped.length}
    <section class="ungrouped" data-lex-ungrouped>
      <button
        type="button"
        class="ungrouped-head"
        aria-expanded={ungroupedOpen}
        data-lex-ungrouped-toggle
        onclick={() => (ungroupedOpen = !ungroupedOpen)}
      >
        <Icon name={ungroupedOpen ? 'chevron-down' : 'chevron-right'} size={10} />
        <span>未归组词条（{tree.ungrouped.length}）</span>
        <span class="ungrouped-hint">点击看详情 · 或直接挂入已有母卡</span>
      </button>
      {#if ungroupedOpen}
        <div class="ungrouped-body">
          <input
            class="ungrouped-search"
            value={ungroupedQuery}
            placeholder="搜索未归组词条"
            autocomplete="off"
            data-lex-ungrouped-search
            oninput={(e) => (ungroupedQuery = e.currentTarget.value)}
          />
          {#if ungroupedRows.length}
            <ul class="ungrouped-list">
              {#each ungroupedRows.slice(0, 80) as card (card.id)}
                <li class="ungrouped-row" data-lex-ungrouped-row={card.id}>
                  <button
                    type="button"
                    class="ungrouped-term"
                    title="查看详情"
                    onclick={() => openLexiconDrawer(card.id)}
                  >
                    <span class="u-term">{card.term}</span>
                    {#if card.romaji}
                      <span class="u-romaji mono">{card.romaji}</span>
                    {/if}
                  </button>
                  <SelectControl
                    size="sm"
                    value=""
                    ariaLabel="把「{card.term}」挂入母卡"
                    onchange={(e) => {
                      const value = e.currentTarget.value;
                      e.currentTarget.value = '';
                      if (value) void assignParent(card, value);
                    }}
                  >
                    <option value="">挂入母卡</option>
                    {#each parentOptionsFor(card) as option (option.id)}
                      <option value={option.id}>{option.term}</option>
                    {/each}
                  </SelectControl>
                </li>
              {/each}
            </ul>
            {#if ungroupedRows.length > 80}
              <span class="muted">另有 {ungroupedRows.length - 80} 个，请用搜索缩小范围</span>
            {/if}
          {:else}
            <p class="muted">没有匹配「{ungroupedQuery}」的未归组词条。</p>
          {/if}
        </div>
      {/if}
    </section>
  {/if}
</section>

<ModalSheet
  bind:open={createOpen}
  title="新建词族"
  subtitle="先建母卡，再可选顺手填第一张衍生子卡"
  width={480}
>
  <div class="fc" data-lex-family-create>
    <label class="fc-field">
      <span class="fc-label">母卡词条（必填）</span>
      <input
        class="fc-input"
        value={createTerm}
        placeholder="耳元で"
        autocomplete="off"
        data-lex-family-new-term
        oninput={(e) => (createTerm = e.currentTarget.value)}
        onkeydown={(e) => {
          if (e.key === 'Enter' && !e.isComposing) void submitCreate();
        }}
      />
    </label>
    <div class="fc-row">
      <label class="fc-field">
        <span class="fc-label">罗马音（选填，可自动生成）</span>
        <input
          class="fc-input mono"
          value={createRomaji}
          placeholder="mimimoto de"
          autocomplete="off"
          oninput={(e) => (createRomaji = e.currentTarget.value)}
        />
      </label>
      <label class="fc-field">
        <span class="fc-label">中文释义（选填）</span>
        <input
          class="fc-input"
          value={createMeaning}
          placeholder="在耳边"
          autocomplete="off"
          oninput={(e) => (createMeaning = e.currentTarget.value)}
        />
      </label>
    </div>
    <label class="fc-field">
      <span class="fc-label">第一张衍生子卡（选填，稍后也能添）</span>
      <input
        class="fc-input"
        value={createChild}
        placeholder="耳元で囁く"
        autocomplete="off"
        data-lex-family-new-child
        oninput={(e) => (createChild = e.currentTarget.value)}
        onkeydown={(e) => {
          if (e.key === 'Enter' && !e.isComposing) void submitCreate();
        }}
      />
    </label>
  </div>
  {#snippet footer()}
    <div class="fc-foot">
      <MacButton size="sm" variant="ghost" onclick={() => (createOpen = false)}>取消</MacButton>
      <MacButton
        size="sm"
        variant="primary"
        disabled={!createTerm.trim() || creating}
        data-lex-family-create-save
        onclick={() => void submitCreate()}
      >
        创建词族
      </MacButton>
    </div>
  {/snippet}
</ModalSheet>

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
  .board-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
    flex-wrap: wrap;
  }
  .board-title {
    display: inline-flex;
    align-items: baseline;
    gap: var(--sp-2);
  }
  .board-title b {
    font-size: var(--fs-heading);
    color: var(--ink);
  }
  .board-sub {
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .board-acts {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-2);
  }
  .discover-toggle {
    appearance: none;
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    height: 24px;
    padding: 0 var(--sp-2);
    border: 0.5px solid var(--line-2);
    border-radius: var(--rad-control);
    background: transparent;
    color: var(--ink-2);
    font: inherit;
    font-size: var(--fs-label);
    cursor: default;
  }
  .discover-toggle:hover {
    background: var(--fill);
    color: var(--ink);
  }
  .discover-count {
    color: var(--accent-text);
    font-variant-numeric: tabular-nums;
  }
  /* 4E：有未处理建议时高亮整个入口 + 计数胶囊，一眼看出还有待办。 */
  .discover-toggle.pending {
    background: var(--accent-soft);
    border-color: color-mix(in srgb, var(--accent) 32%, transparent);
    color: var(--accent-text);
    font-weight: 550;
  }
  .discover-toggle.pending:hover {
    background: color-mix(in srgb, var(--accent-soft) 72%, var(--surface));
    color: var(--accent-text);
  }
  .discover-toggle.pending .discover-count {
    display: inline-flex;
    align-items: center;
    height: 17px;
    padding: 0 6px;
    border-radius: var(--rad-pill);
    background: var(--accent);
    color: var(--on-accent);
    font-size: var(--fs-label);
    font-weight: 600;
  }
  .discover-body {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    padding: var(--sp-3);
    border-radius: var(--rad-card);
    background: var(--surface);
    border: 1px solid var(--line-2);
  }
  .discover-bar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
  }
  .cluster-row {
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
    padding: var(--sp-2) 0 0;
    border-top: 0.5px solid var(--line-2);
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
    padding: var(--sp-1) 0;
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
  .family-actions {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    flex-wrap: wrap;
  }
  .attach-panel {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    padding: var(--sp-2);
    border-radius: var(--rad-control);
    border: 1px solid var(--line-2);
    background: var(--canvas);
  }
  .attach-search,
  .ungrouped-search {
    height: 26px;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-control);
    border: 1px solid var(--line-2);
    background: var(--input-bg);
    color: var(--ink);
    font: inherit;
    font-size: var(--fs-sm);
    outline: none;
  }
  .attach-search:focus,
  .ungrouped-search:focus {
    border-color: var(--accent-ring-color);
    box-shadow: 0 0 0 2px var(--accent-ring);
  }
  .attach-list {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto;
    gap: var(--sp-1) var(--sp-2);
    align-items: center;
    max-height: 200px;
    overflow: auto;
  }
  .attach-item {
    appearance: none;
    display: inline-flex;
    align-items: baseline;
    gap: var(--sp-2);
    min-width: 0;
    padding: 3px var(--sp-1);
    border: 0;
    border-radius: var(--rad-xs);
    background: transparent;
    font: inherit;
    text-align: left;
    color: var(--ink);
    cursor: default;
  }
  .attach-item:hover {
    background: var(--fill);
  }
  .attach-term {
    font-family: var(--font-cue);
    font-size: var(--fs-sm);
    flex: none;
  }
  .attach-meaning {
    font-size: var(--fs-label);
    color: var(--ink-3);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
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
    border-left: 1.5px solid var(--line);
    border-bottom: 1.5px solid var(--line);
    border-bottom-left-radius: var(--rad-control);
    margin-top: -4px;
    opacity: 0.9;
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
    border: 1px solid var(--line-2);
    border-radius: var(--rad-control);
    background: var(--surface);
    font: inherit;
    text-align: left;
    color: var(--ink);
    cursor: default;
    transition: background var(--dur-fast) var(--ease), border-color var(--dur-fast) var(--ease);
  }
  .branch-card:hover {
    background: var(--raise);
    border-color: var(--accent-line);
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
  .family-empty {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: var(--sp-2);
    padding: var(--sp-8) var(--sp-4);
    border-radius: var(--rad-card);
    background: var(--surface);
    border: 1px dashed var(--line-2);
    color: var(--ink-3);
    text-align: center;
  }
  .empty-title {
    margin: 0;
    font-size: var(--fs-heading);
    font-weight: 600;
    color: var(--ink);
  }
  .empty-hint {
    margin: 0 0 var(--sp-1);
    font-size: var(--fs-sm);
    color: var(--ink-3);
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
    color: var(--ink-2);
    font: inherit;
    font-size: var(--fs-label);
    cursor: default;
    text-align: left;
  }
  .ungrouped-head:hover {
    color: var(--ink);
  }
  .ungrouped-hint {
    color: var(--ink-3);
    margin-left: var(--sp-1);
  }
  .ungrouped-body {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    padding: var(--sp-2);
    border-radius: var(--rad-card);
    background: var(--surface);
    border: 1px solid var(--line-2);
  }
  .ungrouped-list {
    list-style: none;
    margin: 0;
    padding: 0;
    display: flex;
    flex-direction: column;
    max-height: 280px;
    overflow: auto;
  }
  .ungrouped-row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
    padding: var(--sp-1) 0;
    border-bottom: 0.5px solid var(--line-2);
  }
  .ungrouped-row:last-child {
    border-bottom: 0;
  }
  .ungrouped-term {
    appearance: none;
    display: inline-flex;
    align-items: baseline;
    gap: var(--sp-2);
    min-width: 0;
    flex: 1;
    padding: 2px var(--sp-1);
    border: 0;
    border-radius: var(--rad-xs);
    background: transparent;
    font: inherit;
    text-align: left;
    color: var(--ink);
    cursor: default;
  }
  .ungrouped-term:hover {
    background: var(--fill);
  }
  .u-term {
    font-family: var(--font-cue);
    font-size: var(--fs-sm);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .u-romaji {
    font-size: var(--fs-mono);
    color: var(--ink-3);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .fc {
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
    padding: var(--sp-3) var(--sp-4);
  }
  .fc-row {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: var(--sp-3);
  }
  .fc-field {
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
    min-width: 0;
  }
  .fc-label {
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .fc-input {
    height: 30px;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-control);
    border: 1px solid var(--line-2);
    background: var(--input-bg);
    color: var(--ink);
    font: inherit;
    font-size: var(--fs-sm);
    outline: none;
  }
  .fc-input:focus {
    border-color: var(--accent-ring-color);
    box-shadow: 0 0 0 2px var(--accent-ring);
  }
  .fc-input.mono {
    font-family: var(--font-mono);
  }
  .fc-foot {
    display: flex;
    justify-content: flex-end;
    gap: var(--sp-2);
    width: 100%;
  }
</style>
