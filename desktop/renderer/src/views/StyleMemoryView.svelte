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
  import StyleDetailDrawer from '../components/style/StyleDetailDrawer.svelte';
  import StyleHeader from '../components/style/StyleHeader.svelte';
  import StyleImportModal from '../components/style/StyleImportModal.svelte';
  import StyleProfileModal from '../components/style/StyleProfileModal.svelte';
  import StyleRuleList from '../components/style/StyleRuleList.svelte';
  import StyleRulesPanel from '../components/style/StyleRulesPanel.svelte';
  import { hasBlockingModalOpen } from '../lib/modalGuard.svelte';
  import {
    activeExamples,
    activeTermPrefs,
    closeStyleDrawer,
    effectiveInheritedTermPrefs,
    inheritedBannedZh,
    loadStyleMemory,
    openStyleDrawer,
    setActiveStyleProfile,
    setStyleFilter,
    setStyleQuery,
    setStyleSort,
    setStyleTab,
    setViewingStyleProfile,
    styleMemory,
    styleSources,
    toggleStyleSelecting,
    viewingProfile,
    visibleStyleExamples,
  } from '../lib/styleMemory.svelte';
  import { app } from '../lib/store.svelte';
  import {
    STYLE_FILTER_LABELS,
    STYLE_SORT_LABELS,
    type StyleFilterKey,
    type StyleSortKey,
  } from '../lib/styleList';
  import { filmName } from '../lib/filmName';

  let { inHub = false }: { inHub?: boolean } = $props();

  let profileModalOpen = $state(false);
  let profileModalMode = $state<'create' | 'edit'>('create');
  let editingProfileId = $state('');
  let editingProfileName = $state('');
  let editingProfileInherit = $state(false);
  let sourceFilter = $state('');

  const allActive = $derived(activeExamples());
  const sourceFilms = $derived(styleSources(allActive));
  const allVisible = $derived(visibleStyleExamples());
  const examples = $derived(
    sourceFilter
      ? allVisible.filter((row) => filmName(row.source) === sourceFilter)
      : allVisible,
  );
  const hasActiveFilter = $derived(
    Boolean(styleMemory.query.trim() || styleMemory.filter !== 'all' || sourceFilter),
  );
  const profiles = $derived(styleMemory.profiles);
  const countByProfile = $derived.by(() => {
    const map: Record<string, number> = {};
    for (const row of styleMemory.examples) {
      map[row.profile] = (map[row.profile] ?? 0) + 1;
    }
    return map;
  });
  const drawerIndex = $derived(
    styleMemory.drawerId && styleMemory.drawerId !== '__new__'
      ? examples.findIndex((row) => row.id === styleMemory.drawerId)
      : -1,
  );
  const filterOptions: SegmentOption[] = [
    { value: 'all', label: STYLE_FILTER_LABELS.all, title: '不筛选' },
    { value: 'pinned', label: STYLE_FILTER_LABELS.pinned, title: '只看黄金置顶示范' },
  ];
  const sortOptions: { value: StyleSortKey; label: string }[] = (
    Object.keys(STYLE_SORT_LABELS) as StyleSortKey[]
  ).map((key) => ({ value: key, label: STYLE_SORT_LABELS[key] }));
  const rulesBadgeCount = $derived(
    activeTermPrefs().length +
      effectiveInheritedTermPrefs().length +
      (viewingProfile()?.banned_zh?.length ?? 0) +
      inheritedBannedZh().length,
  );
  const tabOptions: SegmentOption[] = $derived([
    { value: 'examples', label: '对比样本', badge: allActive.length },
    { value: 'rules', label: '规则与禁词', badge: rulesBadgeCount },
  ]);

  onMount(() => {
    void loadStyleMemory(true);
  });

  $effect(() => {
    void styleMemory.viewing;
    sourceFilter = '';
  });

  $effect(() => {
    const view = app.view;
    const mediaId = app.media?.id ?? '';
    const connected = app.connected;
    if (view === 'style' && connected) {
      void mediaId;
      void loadStyleMemory(true);
    }
  });

  function stepDrawer(delta: -1 | 1) {
    if (drawerIndex < 0) return;
    const next = examples[drawerIndex + delta];
    if (next) openStyleDrawer(next);
  }

  function openCreateProfileModal() {
    profileModalMode = 'create';
    editingProfileId = '';
    editingProfileName = '';
    editingProfileInherit = false;
    profileModalOpen = true;
  }

  function openEditProfileModal(id: string, name: string, inheritDefault = false) {
    if (id === 'default') return;
    profileModalMode = 'edit';
    editingProfileId = id;
    editingProfileName = name;
    editingProfileInherit = Boolean(inheritDefault);
    profileModalOpen = true;
  }
</script>

<svelte:window
  onkeydown={(e) => {
    if (e.isComposing || hasBlockingModalOpen()) return;
    if (e.key === 'Escape') {
      if (styleMemory.drawerId) {
        e.preventDefault();
        closeStyleDrawer();
        return;
      }
      if (styleMemory.selecting) {
        const el = e.target as HTMLElement | null;
        if (el?.closest('input, textarea, select, [contenteditable="true"]')) return;
        e.preventDefault();
        toggleStyleSelecting(false);
      }
      return;
    }
    if (
      (e.key === 'ArrowDown' || e.key === 'ArrowUp') &&
      styleMemory.drawerId &&
      styleMemory.drawerId !== '__new__'
    ) {
      const el = e.target as HTMLElement | null;
      if (el?.closest('input, textarea, select, [contenteditable="true"]')) return;
      e.preventDefault();
      stepDrawer(e.key === 'ArrowDown' ? 1 : -1);
    }
  }}
/>

<main class="sty-page" class:has-bulk={styleMemory.selectedIds.length > 0} data-sty-page>
  <StyleHeader {inHub} />

  <div class="profile-bar">
    <div class="profile-rail-wrap">
      <div class="profile-rail" role="tablist" aria-label="风格分组">
        {#each profiles as profile (profile.id)}
          {@const isViewing = styleMemory.viewing === profile.id}
          {@const isDefaultActive = styleMemory.active === profile.id}
          <div class="profile-pill" class:active={isViewing}>
            <button
              type="button"
              role="tab"
              aria-selected={isViewing}
              class="profile-tab"
              title={(profile.id !== 'default' && isViewing ? '双击编辑分组' : profile.name) +
                (profile.id !== 'default' && profile.inherit_default ? ' · 已继承通用默认' : '')}
              onclick={() => {
                setViewingStyleProfile(profile.id);
                sourceFilter = '';
              }}
              ondblclick={() => {
                if (profile.id !== 'default') {
                  openEditProfileModal(profile.id, profile.name, Boolean(profile.inherit_default));
                }
              }}
            >
              {#if isDefaultActive}
                <span class="default-dot" title="当前默认生效分组"></span>
              {/if}
              <span class="profile-name">{profile.name}</span>
              <span class="profile-count">{countByProfile[profile.id] ?? 0}</span>
            </button>
            {#if isViewing && profile.id !== 'default'}
              <button
                type="button"
                class="profile-edit"
                title="编辑分组"
                aria-label="编辑分组"
                onclick={() =>
                  openEditProfileModal(profile.id, profile.name, Boolean(profile.inherit_default))}
              >
                <Icon name="pencil" size={10} />
              </button>
            {/if}
          </div>
        {/each}
      </div>
    </div>
    <button
      type="button"
      class="profile-add-btn"
      title="新建分组"
      aria-label="新建分组"
      data-sty-profile-add
      onclick={openCreateProfileModal}
    >
      <Icon name="plus" size={11} />
    </button>
    {#if styleMemory.viewing !== styleMemory.active}
      <MacButton
        size="sm"
        variant="secondary"
        data-sty-set-default
        onclick={() => setActiveStyleProfile(styleMemory.viewing)}
      >
        设为默认使用
      </MacButton>
    {:else}
      <span class="default-badge" title="当前默认生效分组">✓ 默认生效</span>
    {/if}
  </div>

  <section class="tools" aria-label="筛选与排序">
    <SegmentedControl
      options={tabOptions}
      value={styleMemory.activeTab}
      size="sm"
      ariaLabel="视图切换"
      onchange={(value) => setStyleTab(value as 'examples' | 'rules')}
    />
    <div class="search">
      <Icon name="search" size={12} />
      <input
        value={styleMemory.query}
        data-sty-search
        placeholder={styleMemory.activeTab === 'rules'
          ? '搜日语原词、推荐译法、避开词'
          : '搜原文、反例、理想译文、备注、词锚'}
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
    {#if styleMemory.activeTab === 'examples'}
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
        variant={styleMemory.selecting ? 'primary' : 'ghost'}
        data-sty-selecting
        title={styleMemory.selecting ? '退出多选' : '开启批量多选'}
        onclick={() => toggleStyleSelecting()}
      >
        <Icon name="listcheck" size={13} />
        多选
      </MacButton>
      {#if hasActiveFilter}
        <span class="count">显示 {examples.length} / {allActive.length}</span>
      {/if}
    {/if}
  </section>

  {#if styleMemory.activeTab === 'examples'}
    <StyleBulkBar />
  {/if}

  <div class="list-stage">
    {#if styleMemory.activeTab === 'rules'}
      <StyleRulesPanel query={styleMemory.query} />
    {:else}
      <StyleRuleList
        {examples}
        {allActive}
        activeId={styleMemory.drawerId}
        selecting={styleMemory.selecting}
        onSelect={openStyleDrawer}
      />
      {#if styleMemory.drawerId}
        <StyleDetailDrawer
          canPrev={drawerIndex > 0}
          canNext={drawerIndex >= 0 && drawerIndex < examples.length - 1}
          onPrev={() => stepDrawer(-1)}
          onNext={() => stepDrawer(1)}
        />
      {/if}
    {/if}
  </div>
</main>

<StyleImportModal />
<StyleProfileModal
  bind:open={profileModalOpen}
  mode={profileModalMode}
  profileId={editingProfileId}
  initialName={editingProfileName}
  initialInheritDefault={editingProfileInherit}
  sampleCount={countByProfile[editingProfileId] ?? 0}
/>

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
    flex-wrap: nowrap;
    min-width: 0;
  }
  .profile-rail-wrap {
    position: relative;
    min-width: 0;
    flex: 0 1 auto;
  }
  .profile-rail-wrap::after {
    content: '';
    position: absolute;
    top: 0;
    right: 0;
    bottom: 0;
    width: var(--sp-4);
    pointer-events: none;
    background: linear-gradient(to right, transparent, var(--canvas));
  }
  .profile-rail {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    overflow-x: auto;
    overflow-y: hidden;
    max-width: 100%;
    padding: 2px var(--sp-4) 2px 0;
    scrollbar-width: none;
  }
  .profile-rail::-webkit-scrollbar {
    display: none;
  }
  .profile-pill {
    display: inline-flex;
    align-items: center;
    height: 26px;
    box-sizing: border-box;
    border-radius: var(--rad-pill);
    background: var(--raise);
    border: 1px solid var(--btn-line);
    box-shadow: var(--shadow-btn);
    transition:
      background var(--dur-fast) var(--ease),
      border-color var(--dur-fast) var(--ease);
  }
  .profile-pill:hover:not(.active) {
    background: var(--raise-hover);
    border-color: var(--btn-line-hover);
  }
  .profile-pill.active {
    background: var(--accent-soft);
    border-color: var(--accent-line);
    box-shadow: none;
  }
  .profile-tab {
    appearance: none;
    border: 0;
    background: transparent;
    display: inline-flex;
    align-items: center;
    gap: 5px;
    height: 100%;
    padding: 0 var(--sp-2);
    font: inherit;
    font-size: 11.5px;
    color: var(--ink-2);
    cursor: default;
    white-space: nowrap;
  }
  .profile-pill.active .profile-tab {
    color: var(--accent-text);
    font-weight: 550;
  }
  .profile-count {
    font-family: var(--font-mono);
    font-size: var(--fs-mono);
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
  .profile-pill.active .profile-count {
    color: var(--accent-text);
    opacity: 0.85;
  }
  .profile-edit {
    appearance: none;
    border: 0;
    background: transparent;
    display: grid;
    place-items: center;
    width: 18px;
    height: 18px;
    margin-right: var(--sp-1);
    border-radius: 50%;
    color: var(--accent-text);
    opacity: 0.72;
    cursor: default;
  }
  .profile-edit:hover {
    opacity: 1;
    background: color-mix(in srgb, var(--accent-ui) 16%, transparent);
  }
  .profile-add-btn {
    appearance: none;
    height: 26px;
    width: 26px;
    border-radius: var(--rad-pill);
    flex: 0 0 auto;
    display: grid;
    place-items: center;
    border: 1px dashed var(--btn-line);
    background: transparent;
    color: var(--ink-3);
    cursor: default;
    transition:
      background var(--dur-fast) var(--ease),
      border-color var(--dur-fast) var(--ease),
      color var(--dur-fast) var(--ease);
  }
  .profile-add-btn:hover {
    background: var(--fill);
    border-color: var(--btn-line-hover);
    border-style: solid;
    color: var(--ink);
  }
  .default-dot {
    width: 6px;
    height: 6px;
    border-radius: 50%;
    background: var(--ok, var(--success));
    flex: 0 0 auto;
  }
  .default-badge {
    flex: 0 0 auto;
    font-size: var(--fs-label);
    color: var(--ink-3);
    padding: 0 var(--sp-2);
    height: 24px;
    display: inline-flex;
    align-items: center;
    border-radius: var(--rad-pill);
    background: var(--fill);
    white-space: nowrap;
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
  .sort :global(.sty-source),
  .sort :global(.sty-sort) {
    height: 26px;
    font-size: 11.5px;
    color: var(--ink-2);
  }
  .sort :global(.sty-source) {
    max-width: 180px;
  }
  .count {
    margin-left: auto;
    font-family: var(--font-mono);
    font-size: var(--fs-label);
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
  .list-stage {
    position: relative;
    flex: 1;
    min-height: 0;
    display: flex;
    flex-direction: column;
    padding-right: 2px;
    padding-bottom: var(--sp-3);
  }
  .sty-page.has-bulk .list-stage {
    padding-bottom: 56px;
  }
</style>
