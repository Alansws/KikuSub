<script lang="ts">
  /**
   * 风格校准库（一级独立页）。
   *
   * 各区块已拆至 `components/style/*`，本文件只保留分组切换、筛选工具条与状态编排。
   */
  import { onMount } from 'svelte';
  import Icon from '../components/Icon.svelte';
  import { MacButton, SegmentedControl, SelectControl, type SegmentOption } from '../components/ui';
  import StyleBulkBar from '../components/style/StyleBulkBar.svelte';
  import StyleCapsModal from '../components/style/StyleCapsModal.svelte';
  import StyleHeader from '../components/style/StyleHeader.svelte';
  import StyleImportModal from '../components/style/StyleImportModal.svelte';
  import StyleInspector from '../components/style/StyleInspector.svelte';
  import StyleQuickAdd from '../components/style/StyleQuickAdd.svelte';
  import StyleRuleList from '../components/style/StyleRuleList.svelte';
  import { confirmSheet } from '../lib/confirmSheet.svelte';
  import {
    activeExamples,
    activeTermPrefs,
    clearStyleSelect,
    copyVisibleExamples,
    createStyleProfile,
    loadStyleMemory,
    recordCurrentPassRate,
    removeStyleProfile,
    setActiveStyleProfile,
    setStyleFilter,
    setStyleQuery,
    setStyleSort,
    styleMemory,
    styleSources,
    visibleStyleExamples,
  } from '../lib/styleMemory.svelte';
  import {
    STYLE_FILTER_LABELS,
    STYLE_SORT_LABELS,
    type StyleFilterKey,
    type StyleSortKey,
  } from '../lib/styleList';
  import { filmName } from '../lib/filmName';

  let newProfileOpen = $state(false);
  let newProfileName = $state('');
  let profileSaving = $state(false);
  let newProfileEl = $state<HTMLInputElement | null>(null);
  let sourceFilter = $state('');

  const allActive = $derived(activeExamples());
  const sourceFilms = $derived(styleSources(allActive));
  const allVisible = $derived(visibleStyleExamples());
  const examples = $derived(
    sourceFilter
      ? allVisible.filter((row) => filmName(row.source) === sourceFilter)
      : allVisible,
  );
  const prefs = $derived(activeTermPrefs());
  const profiles = $derived(styleMemory.profiles);
  const stats = $derived(styleMemory.stats);
  const pinnedCount = $derived(allActive.filter((row) => row.pinned).length);
  const passPercent = $derived(Math.round(stats.avg_pass_rate * 100));
  const profileOptions = $derived(
    profiles.map((row) => ({ value: row.id, label: row.name, title: row.description || row.name })),
  );
  const filterOptions: SegmentOption[] = [
    { value: 'all', label: STYLE_FILTER_LABELS.all, title: '不筛选' },
    { value: 'pinned', label: STYLE_FILTER_LABELS.pinned, title: '只看黄金置顶示范' },
    { value: 'with_bad', label: STYLE_FILTER_LABELS.with_bad, title: '只看带反例的样本' },
  ];
  const sortOptions: { value: StyleSortKey; label: string }[] = (
    Object.keys(STYLE_SORT_LABELS) as StyleSortKey[]
  ).map((key) => ({ value: key, label: STYLE_SORT_LABELS[key] }));

  onMount(() => {
    void loadStyleMemory(true);
    void recordCurrentPassRate();
  });

  async function toggleProfileMenu() {
    newProfileOpen = true;
    newProfileName = '';
    await Promise.resolve();
    newProfileEl?.focus();
  }

  async function commitProfile() {
    if (profileSaving || !newProfileOpen) return;
    const name = newProfileName.trim();
    if (!name) {
      cancelProfile();
      return;
    }
    profileSaving = true;
    newProfileOpen = false;
    newProfileName = '';
    try {
      await createStyleProfile(name);
    } finally {
      profileSaving = false;
    }
  }

  function cancelProfile() {
    newProfileName = '';
    newProfileOpen = false;
  }

  async function confirmDeleteProfile() {
    if (styleMemory.active === 'default') return;
    const ok = await confirmSheet({
      title: '删除这个风格分组？',
      message: '分组里的样本不会删除，会归到「通用默认」。',
      confirmLabel: '删除分组',
      destructive: true,
    });
    if (ok) await removeStyleProfile(styleMemory.active);
  }
</script>

<svelte:window
  onkeydown={(e) => {
    if (e.key !== 'Escape') return;
    if (!styleMemory.selectedIds.length) return;
    if (styleMemory.editOpen || styleMemory.importOpen || newProfileOpen) return;
    const el = e.target as HTMLElement | null;
    if (el?.closest('input, textarea, select, [contenteditable="true"]')) return;
    clearStyleSelect();
  }}
/>

<main class="sty-page" class:has-bulk={styleMemory.selectedIds.length > 0} data-sty-page>
  <StyleHeader />

  <div class="profile-bar">
    <SegmentedControl
      options={profileOptions}
      value={styleMemory.active}
      size="sm"
      ariaLabel="风格分组"
      onchange={(value) => {
        setActiveStyleProfile(value);
        sourceFilter = '';
      }}
    />
    {#if newProfileOpen}
      <input
        bind:this={newProfileEl}
        class="profile-new"
        bind:value={newProfileName}
        placeholder="新分组名（如：成人互动）"
        onkeydown={(e) => {
          if (e.key === 'Enter' && !e.isComposing) {
            e.preventDefault();
            void commitProfile();
          } else if (e.key === 'Escape') {
            e.preventDefault();
            cancelProfile();
          }
        }}
        onblur={() => void commitProfile()}
      />
    {:else}
      <button type="button" class="profile-add" title="新建风格分组" onclick={() => void toggleProfileMenu()}>
        + 新建分组
      </button>
    {/if}
    {#if styleMemory.active !== 'default'}
      <button type="button" class="profile-del" title="删除当前分组" onclick={() => void confirmDeleteProfile()}>
        删除分组
      </button>
    {/if}

    <div class="stats">
      <span class="stat"><b>{allActive.length}</b> 条对比样本</span>
      <span class="dot"></span>
      <span class="stat"><b>{pinnedCount}</b> 黄金置顶</span>
      <span class="dot"></span>
      <span class="stat" class:tone-accent={stats.films > 0}>
        近 5 片平均初译通过率 <b>{passPercent}%</b>
      </span>
      {#if prefs.length}
        <span class="dot"></span>
        <span class="stat"><b>{prefs.length}</b> 条词偏好</span>
      {/if}
    </div>
  </div>

  <StyleQuickAdd />

  <section class="tools" aria-label="筛选与排序">
    <div class="search">
      <Icon name="search" size={12} />
      <input
        value={styleMemory.query}
        data-sty-search
        placeholder="搜原文、反例、理想译文、备注、词锚"
        autocomplete="off"
        spellcheck="false"
        oninput={(e) => setStyleQuery(e.currentTarget.value)}
      />
      {#if styleMemory.query}
        <button type="button" class="clear" title="清空搜索" aria-label="清空搜索" onclick={() => setStyleQuery('')}>
          <Icon name="close" size={10} />
        </button>
      {/if}
    </div>
    <SegmentedControl
      options={filterOptions}
      value={styleMemory.filter}
      size="sm"
      ariaLabel="分段筛选"
      onchange={(value) => setStyleFilter(value as StyleFilterKey)}
    />
    {#if sourceFilms.length > 1 || sourceFilter}
      <label class="sort">
        <span>来源</span>
        <SelectControl
          class="sort-select"
          selectClass="sty-source"
          size="md"
          value={sourceFilter}
          ariaLabel="按来源影片筛选"
          data-sty-source
          onchange={(e) => (sourceFilter = e.currentTarget.value)}
        >
          <option value="">全部影片</option>
          {#each sourceFilms as film (film.source)}
            <option value={film.source}>{film.source}（{film.count}）</option>
          {/each}
        </SelectControl>
      </label>
    {/if}
    <label class="sort">
      <span>排序</span>
      <SelectControl
        class="sort-select"
        selectClass="sty-sort"
        size="md"
        value={styleMemory.sort}
        ariaLabel="排序方式"
        onchange={(e) => setStyleSort(e.currentTarget.value as StyleSortKey)}
      >
        {#each sortOptions as option (option.value)}
          <option value={option.value}>{option.label}</option>
        {/each}
      </SelectControl>
    </label>
    <MacButton
      size="sm"
      variant="ghost"
      data-sty-copy-all
      disabled={!examples.length}
      title="复制对照文本"
      onclick={() => void copyVisibleExamples()}
    >
      <Icon name="copy" size={13} />
      复制列表
    </MacButton>
    <span class="count">{examples.length} / {allActive.length}</span>
  </section>

  <StyleBulkBar />

  <div class="list-scroll">
    <StyleRuleList {examples} {allActive} />
    <StyleInspector />
  </div>
</main>

<StyleImportModal />
<StyleCapsModal />

<style>
  .sty-page {
    position: relative;
    flex: 1;
    min-height: 0;
    height: 100%;
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    padding: var(--sp-4) var(--sp-5) var(--sp-3);
    background: var(--canvas);
    overflow: hidden;
  }
  .profile-bar {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    flex-wrap: wrap;
  }
  .profile-add,
  .profile-del {
    appearance: none;
    border: 0;
    background: transparent;
    font: inherit;
    font-size: 11px;
    color: var(--ink-3);
    padding: 2px var(--sp-1);
    cursor: default;
  }
  .profile-add:hover,
  .profile-del:hover {
    color: var(--ink);
  }
  .profile-del {
    color: var(--danger);
    opacity: 0.8;
  }
  .profile-new {
    width: 170px;
    height: 24px;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-control);
    border: 1px solid var(--accent-ui);
    background: var(--input-bg);
    box-shadow: 0 0 0 3px var(--accent-soft);
    font: inherit;
    font-size: 11.5px;
    color: var(--ink);
    outline: none;
  }
  .stats {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-2);
    margin-left: auto;
    font-size: 11px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
  .stat b {
    font-family: var(--font-mono);
    font-weight: 600;
    color: var(--ink-2);
  }
  .stat.tone-accent b {
    color: var(--accent-text);
  }
  .dot {
    width: 3px;
    height: 3px;
    border-radius: 50%;
    background: var(--line-2);
  }
  .tools {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    flex-wrap: wrap;
  }
  .search {
    position: relative;
    flex: 1 1 260px;
    min-width: 200px;
    display: flex;
    align-items: center;
    gap: 6px;
    height: 28px;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-control);
    background: var(--input-bg);
    border: 1px solid var(--well-line);
    box-shadow: var(--input-shadow);
    color: var(--ink-3);
    transition:
      background var(--dur) var(--ease),
      border-color var(--dur) var(--ease),
      box-shadow var(--dur) var(--ease);
  }
  .search:hover {
    background: var(--input-bg-hover);
  }
  .search:focus-within {
    background: var(--input-bg-focus);
    border-color: var(--accent-ui);
    box-shadow: 0 0 0 3px var(--accent-soft);
  }
  .search input {
    flex: 1;
    min-width: 0;
    appearance: none;
    border: 0;
    background: transparent;
    outline: none;
    font: inherit;
    font-size: 12px;
    color: var(--ink);
  }
  .search .clear {
    appearance: none;
    border: 0;
    background: transparent;
    padding: 2px;
    display: grid;
    place-items: center;
    color: var(--ink-3);
    border-radius: 50%;
  }
  .search .clear:hover {
    color: var(--ink);
    background: var(--fill);
  }
  .sort {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    font-size: 11px;
    color: var(--ink-3);
  }
  .sort :global(.sty-sort) {
    height: 26px;
    font-size: 11.5px;
    color: var(--ink-2);
  }
  .count {
    margin-left: auto;
    font-family: var(--font-mono);
    font-size: var(--fs-label);
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
  .list-scroll {
    flex: 1;
    min-height: 0;
    display: flex;
    flex-direction: column;
    overflow: hidden;
    padding-right: 2px;
    padding-bottom: var(--sp-3);
  }
  .sty-page.has-bulk .list-scroll {
    padding-bottom: 56px;
  }
</style>
