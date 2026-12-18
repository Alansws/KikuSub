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
  import StyleRuleList from '../components/style/StyleRuleList.svelte';
  import { confirmSheet } from '../lib/confirmSheet.svelte';
  import { hasBlockingModalOpen } from '../lib/modalGuard.svelte';
  import {
    activeExamples,
    closeStyleDrawer,
    createStyleProfile,
    loadStyleMemory,
    openStyleDrawer,
    removeStyleProfile,
    renameStyleProfile,
    setActiveStyleProfile,
    setStyleFilter,
    setStyleQuery,
    setStyleSort,
    styleMemory,
    styleSources,
    toggleStyleSelecting,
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
  let renamingProfileId = $state('');
  let renamingName = $state('');
  let renamingEl = $state<HTMLInputElement | null>(null);
  let sourceFilter = $state('');

  const allActive = $derived(activeExamples());
  const sourceFilms = $derived(styleSources(allActive));
  const allVisible = $derived(visibleStyleExamples());
  const examples = $derived(
    sourceFilter
      ? allVisible.filter((row) => filmName(row.source) === sourceFilter)
      : allVisible,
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

  onMount(() => {
    void loadStyleMemory(true);
  });

  function stepDrawer(delta: -1 | 1) {
    if (drawerIndex < 0) return;
    const next = examples[drawerIndex + delta];
    if (next) openStyleDrawer(next);
  }

  async function startRenameProfile(id: string, currentName: string) {
    if (id === 'default') return;
    renamingProfileId = id;
    renamingName = currentName;
    await Promise.resolve();
    renamingEl?.focus();
    renamingEl?.select();
  }

  async function commitRenameProfile() {
    const id = renamingProfileId;
    const next = renamingName;
    if (!id) return;
    renamingProfileId = '';
    renamingName = '';
    await renameStyleProfile(id, next);
  }

  function cancelRenameProfile() {
    renamingProfileId = '';
    renamingName = '';
  }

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
    if (e.isComposing || hasBlockingModalOpen() || newProfileOpen || Boolean(renamingProfileId)) return;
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
  <StyleHeader />

  <div class="profile-bar">
    <div class="profile-rail" role="tablist" aria-label="风格分组">
      {#each profiles as profile (profile.id)}
        {@const isActive = styleMemory.active === profile.id}
        {#if renamingProfileId === profile.id}
          <input
            bind:this={renamingEl}
            class="profile-new"
            bind:value={renamingName}
            aria-label="重命名分组"
            onkeydown={(e) => {
              if (e.key === 'Enter' && !e.isComposing) {
                e.preventDefault();
                void commitRenameProfile();
              } else if (e.key === 'Escape') {
                e.preventDefault();
                cancelRenameProfile();
              }
            }}
            onblur={() => void commitRenameProfile()}
          />
        {:else}
          <div class="profile-pill" class:active={isActive}>
            <button
              type="button"
              role="tab"
              aria-selected={isActive}
              class="profile-tab"
              title={profile.id !== 'default' && isActive ? '双击重命名分组' : profile.name}
              onclick={() => {
                setActiveStyleProfile(profile.id);
                sourceFilter = '';
              }}
              ondblclick={() => {
                if (profile.id !== 'default') void startRenameProfile(profile.id, profile.name);
              }}
            >
              <span class="profile-name">{profile.name}</span>
              <span class="profile-count">{countByProfile[profile.id] ?? 0}</span>
            </button>
            {#if isActive && profile.id !== 'default'}
              <button
                type="button"
                class="profile-edit"
                title="重命名当前分组"
                aria-label="重命名当前分组"
                onclick={() => void startRenameProfile(profile.id, profile.name)}
              >
                <Icon name="pencil" size={10} />
              </button>
            {/if}
          </div>
        {/if}
      {/each}
    </div>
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
  </div>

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
      variant={styleMemory.selecting ? 'primary' : 'ghost'}
      data-sty-selecting
      title={styleMemory.selecting ? '退出多选' : '开启批量多选'}
      onclick={() => toggleStyleSelecting()}
    >
      <Icon name="listcheck" size={13} />
      多选
    </MacButton>
    <span class="count">{examples.length} / {allActive.length}</span>
  </section>

  <StyleBulkBar />

  <div class="list-stage">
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
  </div>
</main>

<StyleImportModal />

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
  .profile-rail {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    overflow-x: auto;
    max-width: 100%;
    padding: 2px 0;
  }
  .profile-pill {
    display: inline-flex;
    align-items: center;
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
    padding: 3px var(--sp-2);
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
