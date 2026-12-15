<script lang="ts">
  /**
   * 词库工具栏（P1-1，2026-12-15 瘦身为单行工具条）：
   * 顶部轻量「快速收录」折叠入口（默认折叠）+ 单行工具条：
   * 搜索（白底细边）· 筛选 · 排序 / 影片 / 标签（紧凑下拉）· 多选 / 卡片列表 / 背诵遮罩。
   */
  import { tick } from 'svelte';
  import Icon from '../Icon.svelte';
  import { IconButton, MacButton, SegmentedControl, SelectControl, type SegmentOption } from '../ui';
  import { findDuplicate, duplicateMessage, lexicon, localRomaji, fetchRomaji, openLexiconEdit, addQuickEntry, searchLexiconCards, setLexiconFilter, setLexiconSort, setLexiconSource, setLexiconTag, lexiconSourceOptions, lexiconTagOptions, toggleSelecting, selectAllVisible } from '../../lib/lexicon.svelte';
  import { acceptAutoRomaji, applyManualRomaji, createRomajiState, planRomajiForTerm, shouldApplyRomaji } from '../../lib/lexiconRomaji';
  import { isKanaOnly } from '../../lib/lexiconKana';
  import type { LexiconFilter, LexiconMask, LexiconSort, LexiconViewMode, LexiconDuplicateHint } from '../../lib/lexicon.svelte';

  let {
    viewMode = $bindable('grid'),
    mask = $bindable('off'),
    visibleIds = [],
  }: {
    viewMode?: LexiconViewMode;
    mask?: LexiconMask;
    visibleIds?: string[];
  } = $props();

  const filterOptions: { value: LexiconFilter; label: string }[] = [
    { value: 'all', label: '全部' },
    { value: 'due', label: '今日待复习' },
    { value: 'repeated', label: '高频 ×2' },
    { value: 'incomplete', label: '待补释义' },
    { value: 'recent', label: '近 7 天' },
  ];
  const viewOptions: SegmentOption[] = [
    { value: 'grid', label: '卡片', title: '卡片网格：大字日语 + 罗马音 + 释义' },
    { value: 'list', label: '列表', title: '紧凑列表：高密度翻查' },
  ];
  const maskOptions: SegmentOption[] = [
    { value: 'off', label: '正常', title: '不遮挡' },
    { value: 'meaning', label: '遮释义', title: '遮住释义，悬停或点击单卡揭晓' },
    { value: 'term', label: '遮日语', title: '遮住日语，练「看到中文想日语」' },
  ];
  const sortOptions: { value: LexiconSort; label: string }[] = [
    { value: 'updated_desc', label: '最近更新' },
    { value: 'created_desc', label: '最近添加' },
    { value: 'romaji_asc', label: '罗马音 A–Z' },
    { value: 'missing_meaning_first', label: '待补释义优先' },
  ];

  let searchTimer: ReturnType<typeof setTimeout> | null = null;
  let quickTerm = $state('');
  let quickRomaji = $state('');
  let quickMeaning = $state('');
  let quickBusy = $state(false);
  let quickTimer: ReturnType<typeof setTimeout> | null = null;
  let quickTermEl = $state<HTMLInputElement | null>(null);
  const quickRomajiState = createRomajiState();
  let quickDuplicate = $state<LexiconDuplicateHint | null>(null);
  /** 快速收录默认折叠，释放首屏空间。 */
  let quickOpen = $state(false);

  const sourceOptions = $derived(lexiconSourceOptions());
  const tagOptions = $derived(lexiconTagOptions());

  function onSearch(value: string) {
    if (searchTimer) clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      searchTimer = null;
      void searchLexiconCards(value);
    }, 140);
  }

  function onQuickTerm(value: string) {
    quickTerm = value;
    quickDuplicate = findDuplicate(lexicon.cards, value);
    const plan = planRomajiForTerm(quickRomajiState, value, quickRomaji, isKanaOnly(value.trim()));
    if (!plan.compute) return;
    if (quickTimer) clearTimeout(quickTimer);
    if (plan.debounce <= 0) {
      void applyQuickRomaji(value, plan.seq);
      return;
    }
    quickTimer = setTimeout(() => {
      quickTimer = null;
      void applyQuickRomaji(value, plan.seq);
    }, plan.debounce);
  }

  async function applyQuickRomaji(term: string, seq: number) {
    const value = term.trim();
    if (!value) return;
    let romaji = localRomaji(value);
    if (!romaji) romaji = await fetchRomaji(value);
    if (!romaji) return;
    if (!shouldApplyRomaji(quickRomajiState, seq, value, quickTerm, quickRomaji)) return;
    quickRomaji = romaji;
    acceptAutoRomaji(quickRomajiState, romaji);
  }

  function onQuickRomaji(value: string) {
    quickRomaji = value;
    applyManualRomaji(quickRomajiState, value);
  }

  async function submitQuick() {
    if (!quickTerm.trim() || quickBusy) return;
    quickBusy = true;
    const ok = await addQuickEntry({ term: quickTerm, romaji: quickRomaji, meaning: quickMeaning });
    quickBusy = false;
    if (!ok) return;
    quickTerm = '';
    quickRomaji = '';
    quickMeaning = '';
    quickDuplicate = null;
    quickRomajiState.manual = false;
    quickRomajiState.lastAuto = '';
    await tick();
    quickTermEl?.focus();
  }

  async function toggleQuick() {
    quickOpen = !quickOpen;
    if (quickOpen) {
      await tick();
      quickTermEl?.focus();
    }
  }
</script>

<section class="quick-wrap" aria-label="快速收录与查找">
  {#if quickOpen}
    <section class="quick" aria-label="快速收录">
      <div class="quick-fields">
        <label class="qf">
          <span class="qf-label">日语词汇 / 语块</span>
          <input
            bind:this={quickTermEl}
            value={quickTerm}
            data-lex-quick-term
            placeholder="気持ちよくしてあげる"
            autocomplete="off"
            spellcheck="false"
            oninput={(e) => onQuickTerm(e.currentTarget.value)}
            onkeydown={(e) => {
              if (e.key === 'Enter' && !e.isComposing) void submitQuick();
            }}
          />
        </label>
        <label class="qf qf-romaji">
          <span class="qf-label">罗马音</span>
          <input
            value={quickRomaji}
            data-lex-quick-romaji
            placeholder="自动生成，可改"
            autocomplete="off"
            spellcheck="false"
            class="mono"
            oninput={(e) => onQuickRomaji(e.currentTarget.value)}
            onkeydown={(e) => {
              if (e.key === 'Enter' && !e.isComposing) void submitQuick();
            }}
          />
        </label>
        <label class="qf qf-meaning">
          <span class="qf-label">我的中文释义（选填）</span>
          <input
            value={quickMeaning}
            data-lex-quick-meaning
            placeholder="以后补也可以"
            autocomplete="off"
            oninput={(e) => (quickMeaning = e.currentTarget.value)}
            onkeydown={(e) => {
              if (e.key === 'Enter' && !e.isComposing) void submitQuick();
            }}
          />
        </label>
      </div>
      <MacButton
        variant="primary"
        size="md"
        title="添加（Enter）"
        data-lex-quick-add
        disabled={!quickTerm.trim() || quickBusy}
        onclick={() => void submitQuick()}
      >
        添加 ↵
      </MacButton>
    </section>
    {#if quickDuplicate}
      {@const hint = quickDuplicate}
      <div class="dup-banner" class:near={hint.kind === 'near'} data-lex-dup>
        <Icon name="info" size={11} />
        <span>{duplicateMessage(hint, quickTerm)}</span>
        {#if hint.kind === 'near'}
          <MacButton size="sm" variant="ghost" onclick={() => onQuickTerm(hint.term)}>
            改回「{hint.term}」
          </MacButton>
        {:else}
          <MacButton
            size="sm"
            variant="ghost"
            onclick={() => {
              const card = lexicon.cards.find((item) => item.id === hint.id);
              if (card) openLexiconEdit(card);
            }}
          >
            查看旧卡
          </MacButton>
        {/if}
      </div>
    {/if}
  {/if}

  <section class="controls" aria-label="查找与展示">
    <div class="search">
      <Icon name="search" size={12} />
      <input
        value={lexicon.query}
        placeholder="搜日语、罗马音、释义、备注、出处"
        autocomplete="off"
        spellcheck="false"
        data-lex-search
        oninput={(e) => onSearch(e.currentTarget.value)}
      />
      {#if lexicon.query}
        <IconButton
          label="清空搜索"
          small
          onclick={() => void searchLexiconCards('')}
        >
          <Icon name="close" size={10} />
        </IconButton>
      {/if}
    </div>

    <button
      type="button"
      class="quick-toggle"
      class:open={quickOpen}
      aria-expanded={quickOpen}
      data-lex-quick-toggle
      onclick={() => void toggleQuick()}
    >
      <Icon name="plus" size={10} />
      快速收录
    </button>

    <SelectControl
      class="compact-select"
      selectClass="lex-filter"
      value={lexicon.filter}
      ariaLabel="筛选"
      title="快捷筛选"
      onchange={(e) => setLexiconFilter(e.currentTarget.value as LexiconFilter)}
    >
      {#each filterOptions as option (option.value)}
        <option value={option.value}>筛选：{option.label}</option>
      {/each}
    </SelectControl>

    <SelectControl
      class="compact-select"
      selectClass="lex-sort"
      value={lexicon.sort}
      ariaLabel="排序方式"
      title="排序"
      onchange={(e) => setLexiconSort(e.currentTarget.value as LexiconSort)}
    >
      {#each sortOptions as option (option.value)}
        <option value={option.value}>排序：{option.label}</option>
      {/each}
    </SelectControl>

    {#if sourceOptions.length > 1 || lexicon.source}
      <SelectControl
        class="compact-select"
        selectClass="lex-source"
        value={lexicon.source}
        ariaLabel="按来源影片筛选"
        title="按来源影片筛选"
        data-lex-source
        onchange={(e) => setLexiconSource(e.currentTarget.value)}
      >
        <option value="">影片：全部</option>
        {#each sourceOptions as option (option.source)}
          <option value={option.source}>{option.source}（{option.count}）</option>
        {/each}
      </SelectControl>
    {/if}

    {#if tagOptions.length || lexicon.tag}
      <SelectControl
        class="compact-select"
        selectClass="lex-tag"
        value={lexicon.tag}
        ariaLabel="按标签筛选"
        title="按标签筛选"
        data-lex-tag-filter
        onchange={(e) => setLexiconTag(e.currentTarget.value)}
      >
        <option value="">标签：全部</option>
        {#each tagOptions as option (option.tag)}
          <option value={option.tag}>{option.tag}（{option.count}）</option>
        {/each}
      </SelectControl>
    {/if}

    <div class="right-controls">
      <MacButton
        size="sm"
        active={lexicon.selecting}
        title="多选：勾选后可批量打标签 / 设为词族 / 导出 / 删除"
        ariaPressed={lexicon.selecting}
        data-lex-select-mode
        onclick={toggleSelecting}
      >
        <Icon name="listcheck" size={11} />
        多选
      </MacButton>
      {#if lexicon.selecting}
        <MacButton
          size="sm"
          variant="ghost"
          title="全选当前筛选结果"
          onclick={() => selectAllVisible(visibleIds)}
        >
          全选
        </MacButton>
      {/if}
      <SegmentedControl
        options={viewOptions}
        value={viewMode}
        size="sm"
        ariaLabel="展示模式"
        onchange={(value) => (viewMode = value as LexiconViewMode)}
      />
      <SegmentedControl
        options={maskOptions}
        value={mask}
        size="sm"
        ariaLabel="背诵遮罩"
        onchange={(value) => (mask = value as LexiconMask)}
      />
    </div>
  </section>
</section>

<style>
  .quick-wrap {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
  .quick-toggle {
    appearance: none;
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    height: 30px;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-control);
    border: 1px solid var(--line-2);
    background: transparent;
    color: var(--ink-2);
    font: inherit;
    font-size: var(--fs-label);
    white-space: nowrap;
    cursor: default;
  }
  .quick-toggle:hover,
  .quick-toggle.open {
    background: var(--fill);
    color: var(--ink);
  }
  .quick {
    display: flex;
    align-items: flex-end;
    gap: var(--sp-2);
    padding: var(--sp-2) var(--sp-3);
    border-radius: var(--rad-card);
    background: var(--surface);
    box-shadow: var(--shadow-card);
  }
  .quick-fields {
    flex: 1;
    display: flex;
    align-items: flex-end;
    gap: var(--sp-3);
    min-width: 0;
  }
  .qf {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
  }
  .qf-romaji {
    flex: 0.8;
  }
  .qf-meaning {
    flex: 1.2;
  }
  .qf-label {
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .qf input {
    width: 100%;
    height: 28px;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-control);
    border: 1px solid var(--line-2);
    background: var(--input-bg);
    color: var(--ink);
    font: inherit;
    font-size: var(--fs-ui);
    outline: none;
  }
  .qf input:focus {
    border-color: var(--accent-ring-color);
    box-shadow: 0 0 0 2px var(--accent-ring);
  }
  .qf .mono {
    font-family: var(--font-mono);
    font-size: var(--fs-mono);
  }
  .dup-banner {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding: var(--sp-2) var(--sp-3);
    border-radius: var(--rad-control);
    background: var(--accent-soft);
    color: var(--accent-text);
    font-size: var(--fs-sm);
  }
  .dup-banner.near {
    background: var(--danger-soft);
    color: var(--danger);
  }
  .controls {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    flex-wrap: wrap;
  }
  .search {
    position: relative;
    flex: 1 1 200px;
    min-width: 160px;
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    height: 30px;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-control);
    border: 1px solid var(--line-2);
    background: var(--input-bg);
    box-shadow: var(--shadow-card);
    color: var(--ink-3);
  }
  .search:focus-within {
    border-color: var(--accent-ring-color);
    box-shadow: 0 0 0 2px var(--accent-ring);
  }
  .search input {
    flex: 1;
    min-width: 0;
    border: 0;
    background: none;
    outline: none;
    color: var(--ink);
    font: inherit;
    font-size: var(--fs-sm);
  }
  .compact-select {
    flex: 0 0 auto;
  }
  .controls :global(.compact-select select),
  .controls :global(.lex-filter),
  .controls :global(.lex-sort),
  .controls :global(.lex-source),
  .controls :global(.lex-tag) {
    height: 30px;
    border-radius: var(--rad-control);
    border: 1px solid var(--line-2);
    background-color: var(--input-bg);
    box-shadow: var(--shadow-card);
    font-size: var(--fs-label);
    color: var(--ink-2);
  }
  .right-controls {
    margin-left: auto;
    display: inline-flex;
    align-items: center;
    gap: var(--sp-2);
  }
</style>
