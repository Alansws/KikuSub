<script lang="ts">
  /**
   * 词库工具栏（2026-12-18 轻量化重构）：
   * 顶行：搜索 · 筛选弹层 · 多选 · 网格/列表切换；
   * 下方：一行横向可滚动的一级胶囊筛选条（影片列表 + 用户自定义标签）。
   */
  import Icon from '../Icon.svelte';
  import {
    IconButton,
    MacButton,
    PopoverControl,
    SegmentedControl,
    SelectControl,
    TagChip,
    type SegmentOption,
  } from '../ui';
  import {
    lexicon,
    openLexiconTagManager,
    searchLexiconCards,
    setLexiconFilter,
    setLexiconSort,
    setLexiconSource,
    setLexiconTag,
    lexiconSourceOptions,
    lexiconTagOptions,
    toggleSelecting,
    selectAllVisible,
  } from '../../lib/lexicon.svelte';
  import type { LexiconFilter, LexiconSort, LexiconViewMode } from '../../lib/lexicon.svelte';

  let {
    viewMode = $bindable('grid'),
    visibleIds = [],
  }: {
    viewMode?: LexiconViewMode;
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
    { value: 'grid', label: '', icon: 'grid', title: '卡片网格：大字日语 + 罗马音 + 释义' },
    { value: 'list', label: '', icon: 'rows', title: '双栏目录：按影片分组 + 常驻详情' },
  ];
  const sortOptions: { value: LexiconSort; label: string }[] = [
    { value: 'updated_desc', label: '最近更新' },
    { value: 'created_desc', label: '最近添加' },
    { value: 'romaji_asc', label: '罗马音 A–Z' },
    { value: 'missing_meaning_first', label: '待补释义优先' },
  ];

  const TAG_COLLAPSE_LIMIT = 8;
  let searchTimer: ReturnType<typeof setTimeout> | null = null;
  let filterOpen = $state(false);
  let tagsExpanded = $state(false);

  const sourceOptions = $derived(lexiconSourceOptions());
  const tagOptions = $derived(lexiconTagOptions());
  const visibleTagOptions = $derived.by(() => {
    if (tagsExpanded || tagOptions.length <= TAG_COLLAPSE_LIMIT) return tagOptions;
    const head = tagOptions.slice(0, TAG_COLLAPSE_LIMIT);
    if (!lexicon.tag || head.some((o) => o.tag === lexicon.tag)) return head;
    const activeOpt = tagOptions.find((o) => o.tag === lexicon.tag);
    return activeOpt ? [activeOpt, ...head.slice(0, TAG_COLLAPSE_LIMIT - 1)] : head;
  });
  const hiddenTagCount = $derived(Math.max(0, tagOptions.length - visibleTagOptions.length));
  const filterActiveCount = $derived(
    (lexicon.filter !== 'all' ? 1 : 0) +
      (lexicon.sort !== 'updated_desc' ? 1 : 0) +
      (lexicon.source ? 1 : 0) +
      (lexicon.tag ? 1 : 0),
  );

  function resetFilters() {
    setLexiconFilter('all');
    setLexiconSort('updated_desc');
    setLexiconSource('');
    setLexiconTag('');
  }

  function onSearch(value: string) {
    if (searchTimer) clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      searchTimer = null;
      void searchLexiconCards(value);
    }, 140);
  }
</script>

<section class="toolbar-wrap" aria-label="查找与筛选">
  <section class="controls" aria-label="查找与展示">
    <div class="search">
      <Icon name="search" size={12} />
      <input
        value={lexicon.query}
        placeholder="搜日语、罗马音、释义"
        title="搜日语、罗马音、释义、备注、出处"
        autocomplete="off"
        spellcheck="false"
        data-lex-search
        oninput={(e) => onSearch(e.currentTarget.value)}
      />
      {#if lexicon.query}
        <IconButton
          label="清空搜索"
          size="sm"
          onclick={() => void searchLexiconCards('')}
        >
          <Icon name="close" size={10} />
        </IconButton>
      {/if}
    </div>

    <PopoverControl
      bind:open={filterOpen}
      align="right"
      width={304}
      ariaLabel="筛选与排序"
      panelClass="lex-filter-pop"
    >
      {#snippet trigger({ open: isOpen, toggle })}
        <MacButton
          variant="secondary"
          size="sm"
          class="lex-filter-btn"
          active={isOpen || filterActiveCount > 0}
          ariaExpanded={isOpen}
          ariaHaspopup="dialog"
          data-lex-filter-trigger
          title="筛选、排序、影片与标签"
          onclick={toggle}
        >
          <Icon name="sliders" size={11} />
          <span>筛选</span>
          {#if filterActiveCount > 0}
            <span class="filter-badge">{filterActiveCount}</span>
          {/if}
          <Icon name="chevron-down" size={10} />
        </MacButton>
      {/snippet}
      {#snippet children()}
        <div class="filter-panel" data-lex-filter-panel>
          <div class="fp-row">
            <span class="fp-k">筛选</span>
            <SelectControl
              class="compact-select"
              selectClass="lex-filter"
              value={lexicon.filter}
              ariaLabel="筛选"
              title="快捷筛选"
              onchange={(e) => setLexiconFilter(e.currentTarget.value as LexiconFilter)}
            >
              {#each filterOptions as option (option.value)}
                <option value={option.value}>{option.label}</option>
              {/each}
            </SelectControl>
          </div>
          <div class="fp-row">
            <span class="fp-k">排序</span>
            <SelectControl
              class="compact-select"
              selectClass="lex-sort"
              value={lexicon.sort}
              ariaLabel="排序方式"
              title="排序"
              onchange={(e) => setLexiconSort(e.currentTarget.value as LexiconSort)}
            >
              {#each sortOptions as option (option.value)}
                <option value={option.value}>{option.label}</option>
              {/each}
            </SelectControl>
          </div>
          {#if sourceOptions.length > 1 || lexicon.source}
            <div class="fp-row">
              <span class="fp-k">影片</span>
              <SelectControl
                class="compact-select"
                selectClass="lex-source"
                value={lexicon.source}
                ariaLabel="按来源影片筛选"
                title="按来源影片筛选"
                data-lex-source
                onchange={(e) => setLexiconSource(e.currentTarget.value)}
              >
                <option value="">全部影片</option>
                {#each sourceOptions as option (option.source)}
                  <option value={option.source}>{option.source}（{option.count}）</option>
                {/each}
              </SelectControl>
            </div>
          {/if}
          {#if tagOptions.length || lexicon.tag}
            <div class="fp-row">
              <span class="fp-k">标签</span>
              <SelectControl
                class="compact-select"
                selectClass="lex-tag"
                value={lexicon.tag}
                ariaLabel="按标签筛选"
                title="按标签筛选"
                data-lex-tag-filter
                onchange={(e) => setLexiconTag(e.currentTarget.value)}
              >
                <option value="">全部标签</option>
                {#each tagOptions as option (option.tag)}
                  <option value={option.tag}>{option.tag}（{option.count}）</option>
                {/each}
              </SelectControl>
            </div>
          {/if}
          {#if filterActiveCount > 0 || tagOptions.length > 0}
            <div class="fp-foot">
              {#if tagOptions.length > 0}
                <MacButton variant="link" size="sm" onclick={openLexiconTagManager}>管理标签</MacButton>
              {/if}
              {#if filterActiveCount > 0}
                <MacButton variant="link" size="sm" onclick={resetFilters}>重置筛选</MacButton>
              {/if}
            </div>
          {/if}
        </div>
      {/snippet}
    </PopoverControl>

    <div class="right-controls">
      <MacButton
        variant="ghost"
        size="sm"
        active={lexicon.selecting}
        title="多选：勾选后可批量打标签、导出或删除"
        ariaPressed={lexicon.selecting}
        data-lex-select-mode
        onclick={toggleSelecting}
      >
        <Icon name="listcheck" size={11} />
        多选
      </MacButton>
      {#if lexicon.selecting}
        <MacButton
          variant="ghost"
          size="sm"
          title="全选当前筛选结果"
          onclick={() => selectAllVisible(visibleIds)}
        >
          全选
        </MacButton>
      {/if}
      <SegmentedControl
        class="view-seg"
        options={viewOptions}
        value={viewMode}
        size="sm"
        ariaLabel="展示模式"
        onchange={(value) => (viewMode = value as LexiconViewMode)}
      />
    </div>
  </section>

  {#if sourceOptions.length > 0 || tagOptions.length > 0}
    <div class="filter-rails">
      {#if sourceOptions.length > 0}
        <div class="rail-wrap source-rail-wrap">
          <div class="pill-bar source-rail" role="region" aria-label="按影片筛选" data-lex-pill-bar>
            <TagChip
              variant="surface"
              icon="film"
              label="全部影片"
              active={!lexicon.source}
              data-lex-source-pill=""
              onclick={() => setLexiconSource('')}
            />
            {#each sourceOptions as option (option.source)}
              <TagChip
                variant="surface"
                label={option.source}
                count={option.count}
                active={lexicon.source === option.source}
                title={option.source}
                data-lex-source-pill={option.source}
                onclick={() => setLexiconSource(lexicon.source === option.source ? '' : option.source)}
              />
            {/each}
          </div>
        </div>
      {/if}

      {#if tagOptions.length > 0}
        <div class="tag-rail" role="region" aria-label="按标签筛选">
          {#each visibleTagOptions as option (option.tag)}
            <TagChip
              variant="tag"
              label={option.tag}
              count={option.count}
              active={lexicon.tag === option.tag}
              data-lex-tag-pill={option.tag}
              onclick={() => setLexiconTag(lexicon.tag === option.tag ? '' : option.tag)}
            />
          {/each}
          {#if hiddenTagCount > 0 || (tagsExpanded && tagOptions.length > TAG_COLLAPSE_LIMIT)}
            <MacButton
              variant="ghost"
              size="sm"
              class="tag-expand-btn"
              ariaExpanded={tagsExpanded}
              onclick={() => (tagsExpanded = !tagsExpanded)}
            >
              {tagsExpanded ? '收起' : `展开 +${hiddenTagCount}`}
              <span class="expand-chevron" class:open={tagsExpanded}>
                <Icon name="chevron-down" size={10} />
              </span>
            </MacButton>
          {/if}
        </div>
      {/if}
    </div>
  {/if}
</section>

<style>
  .toolbar-wrap {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    min-width: 0;
  }
  .controls {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    flex-wrap: nowrap;
    min-width: 0;
  }
  .search {
    position: relative;
    flex: 1 1 0;
    min-width: 80px;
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
    text-overflow: ellipsis;
  }
  .right-controls {
    flex: 0 0 auto;
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
  }
  .view-seg :global(.ui-seg-label:empty) {
    display: none;
  }
  .view-seg :global(.ui-seg-item) {
    padding: 0 7px;
  }
  .filter-badge {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    min-width: 15px;
    height: 15px;
    padding: 0 var(--sp-1);
    border-radius: var(--rad-pill);
    background: var(--accent-soft);
    color: var(--accent-text);
    font-size: var(--fs-label);
    font-weight: 600;
    font-variant-numeric: tabular-nums;
  }
  .filter-panel {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    padding: var(--sp-1);
  }
  .fp-row {
    display: grid;
    grid-template-columns: 40px minmax(0, 1fr);
    align-items: center;
    gap: var(--sp-2);
  }
  .fp-k {
    font-size: var(--fs-label);
    color: var(--ink-3);
    white-space: nowrap;
  }
  .fp-row :global(.ui-select) {
    width: 100%;
  }
  .fp-row :global(select) {
    width: 100%;
    height: 28px;
    border-radius: var(--rad-control);
    border: 1px solid var(--line-2);
    background-color: var(--input-bg);
    box-shadow: var(--shadow-card);
    font-size: var(--fs-sm);
    color: var(--ink-2);
  }
  .fp-foot {
    display: flex;
    justify-content: flex-end;
    padding-top: var(--sp-1);
    border-top: 0.5px solid var(--line-2);
  }
  .filter-rails {
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
    min-width: 0;
  }
  .rail-wrap {
    position: relative;
    min-width: 0;
  }
  .rail-wrap::after {
    content: '';
    position: absolute;
    top: 0;
    right: 0;
    bottom: 0;
    width: var(--sp-6);
    pointer-events: none;
    background: linear-gradient(to right, transparent, var(--canvas));
  }
  .pill-bar {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    overflow-x: auto;
    overflow-y: hidden;
    padding-right: var(--sp-5);
    padding-bottom: 2px;
    scrollbar-width: none;
  }
  .pill-bar::-webkit-scrollbar {
    display: none;
  }
  .tag-rail {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 6px;
  }
  .tag-rail :global(.ui-btn.tag-expand-btn) {
    height: var(--sp-6);
    padding: 0 10px;
    gap: var(--sp-1);
    border-radius: var(--rad-pill);
    border: 1px dashed var(--btn-line);
    background: transparent;
    color: var(--ink-3);
    font-size: var(--fs-label);
    font-weight: 500;
  }
  .tag-rail :global(.ui-btn.tag-expand-btn:hover:not(:disabled)) {
    background: var(--fill);
    border-color: var(--btn-line-hover);
    border-style: solid;
    color: var(--ink);
  }
  .expand-chevron {
    display: inline-flex;
    align-items: center;
    transition: transform var(--dur-fast) var(--ease);
  }
  .expand-chevron.open {
    transform: rotate(180deg);
  }
</style>
