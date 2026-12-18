<script lang="ts">
  import Icon from '../Icon.svelte';
  import { IconButton } from '../ui';
  import {
    tabsByGroup,
    type SettingsTabId,
  } from '../../lib/settings/tabs';
  import {
    filterSettingsSearch,
    type SettingsSearchItem,
  } from '../../lib/settings/searchIndex';

  let {
    tab,
    engineCount = null,
    searchQuery = $bindable(''),
    onselect,
    onjump,
  }: {
    tab: SettingsTabId;
    engineCount?: number | null;
    searchQuery?: string;
    onselect: (id: SettingsTabId) => void;
    onjump: (item: SettingsSearchItem) => void;
  } = $props();

  let searchInputEl = $state<HTMLInputElement | null>(null);
  let activeIdx = $state(0);

  const groups = $derived(tabsByGroup());
  const trimmedQuery = $derived(searchQuery.trim());
  const results = $derived(filterSettingsSearch(trimmedQuery));

  $effect(() => {
    void trimmedQuery;
    activeIdx = 0;
  });

  export function focusSearch() {
    searchInputEl?.focus();
    searchInputEl?.select();
  }

  function clearSearch() {
    searchQuery = '';
    activeIdx = 0;
    searchInputEl?.focus();
  }

  function onSearchKeydown(e: KeyboardEvent) {
    if (e.key === 'Escape') {
      if (trimmedQuery) {
        e.preventDefault();
        e.stopPropagation();
        searchQuery = '';
        activeIdx = 0;
      }
      return;
    }
    if (!trimmedQuery || !results.length) return;
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      activeIdx = (activeIdx + 1) % results.length;
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      activeIdx = (activeIdx - 1 + results.length) % results.length;
    } else if (e.key === 'Enter') {
      e.preventDefault();
      const target = results[activeIdx] ?? results[0];
      if (target) onjump(target);
    }
  }
</script>

<aside class="sb-root" aria-label="偏好设置导航">
  <div class="sb-search-box">
    <div class="sb-search-field">
      <span class="sb-search-ico" aria-hidden="true">
        <Icon name="search" size={13} />
      </span>
      <input
        bind:this={searchInputEl}
        type="text"
        class="sb-search-input"
        bind:value={searchQuery}
        onkeydown={onSearchKeydown}
        placeholder="搜索设置"
        aria-label="搜索设置项"
      />
      {#if trimmedQuery}
        <IconButton
          label="清除搜索"
          size="sm"
          onclick={clearSearch}
        >
          <Icon name="close" size={11} />
        </IconButton>
      {/if}
    </div>
  </div>

  <div class="sb-scroll">
    {#if trimmedQuery}
      <div class="sb-hits" role="listbox" aria-label="设置搜索结果">
        {#if !results.length}
          <div class="sb-empty">未找到匹配的设置项</div>
        {:else}
          {#each results as item, i (item.anchorId)}
            <button
              type="button"
              role="option"
              aria-selected={i === activeIdx}
              class="sb-hit"
              class:is-active={i === activeIdx}
              onclick={() => {
                activeIdx = i;
                onjump(item);
              }}
            >
              <span class="sb-hit-top">
                <span class="sb-hit-title">{item.title}</span>
                <span class="sb-hit-tab">{item.tabLabel}</span>
              </span>
              <span class="sb-hit-desc">{item.desc}</span>
            </button>
          {/each}
        {/if}
      </div>
    {:else}
      <nav class="sb-nav" role="tablist" aria-label="偏好设置分类" aria-orientation="vertical">
        {#each groups as grp (grp.group.id)}
          <div class="sb-group">
            <div class="sb-group-title">{grp.group.label}</div>
            <div class="sb-group-list">
              {#each grp.items as item (item.id)}
                {@const active = tab === item.id}
                <button
                  type="button"
                  id={`set-tab-${item.id}`}
                  role="tab"
                  aria-selected={active}
                  aria-controls={`set-pane-${item.id}`}
                  class="sb-item"
                  class:is-active={active}
                  style={`--sb-tone: var(${item.iconTone});`}
                  onclick={() => onselect(item.id)}
                >
                  <span class="sb-squircle" aria-hidden="true">
                    <Icon name={item.icon} size={13} />
                  </span>
                  <span class="sb-item-label">{item.label}</span>
                  {#if item.id === 'engines' && engineCount !== null}
                    <span class="sb-badge">{engineCount}</span>
                  {/if}
                </button>
              {/each}
            </div>
          </div>
        {/each}
      </nav>
    {/if}
  </div>

  <div class="sb-footer">
    <span class="sb-footer-text">KikuSub · 本地优先，不上传</span>
  </div>
</aside>

<style>
  .sb-root {
    flex: 0 0 220px;
    width: 220px;
    min-height: 0;
    display: flex;
    flex-direction: column;
    background: var(--bg-sidebar);
    border-right: 0.5px solid var(--line);
    user-select: none;
  }

  .sb-search-box {
    flex: 0 0 auto;
    padding: var(--sp-3) var(--sp-3) var(--sp-2);
  }
  .sb-search-field {
    height: var(--ctl-h);
    display: flex;
    align-items: center;
    gap: 6px;
    padding: 0 6px 0 var(--sp-2);
    border-radius: 7px;
    background: var(--input-bg);
    border: 1px solid var(--line);
    box-shadow: var(--input-shadow);
  }
  .sb-search-field:focus-within {
    border-color: var(--accent-ui);
    box-shadow: 0 0 0 3px var(--accent-soft);
    outline: none;
  }
  .sb-search-ico {
    display: inline-flex;
    align-items: center;
    color: var(--ink-3);
    flex: 0 0 auto;
  }
  .sb-search-input {
    flex: 1;
    min-width: 0;
    border: 0;
    background: transparent;
    color: var(--ink);
    font-size: var(--fs-sm);
    line-height: 18px;
    outline: none;
  }
  .sb-search-input::placeholder {
    color: var(--ink-3);
  }

  .sb-scroll {
    flex: 1;
    min-height: 0;
    overflow-y: auto;
    padding: var(--sp-1) var(--sp-2) var(--sp-3);
  }

  .sb-nav {
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
  }
  .sb-group {
    display: flex;
    flex-direction: column;
    gap: 2px;
  }
  .sb-group-title {
    padding: var(--sp-1) var(--sp-2) 2px;
    font-size: var(--fs-label);
    font-weight: 600;
    line-height: 15px;
    color: var(--ink-3);
  }
  .sb-group-list {
    display: flex;
    flex-direction: column;
    gap: 1px;
  }

  .sb-item {
    width: 100%;
    height: 30px;
    appearance: none;
    border: 0;
    background: transparent;
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding: 0 var(--sp-2);
    border-radius: 7px;
    color: var(--ink-2);
    font-family: var(--font-sans);
    font-size: var(--fs-ui);
    font-weight: 450;
    line-height: 18px;
    text-align: left;
    cursor: default;
    transition:
      background var(--dur-fast) var(--ease),
      color var(--dur-fast) var(--ease);
  }
  .sb-item:hover {
    background: var(--row-hover);
    color: var(--ink);
  }
  .sb-item.is-active {
    background: var(--sb-active-bg);
    color: var(--accent-text);
    font-weight: 600;
  }
  .sb-item:focus:not(:focus-visible) {
    outline: none;
  }
  .sb-item:focus-visible {
    outline: 2px solid var(--accent-ring);
    outline-offset: -2px;
  }

  .sb-squircle {
    width: 22px;
    height: 22px;
    flex: 0 0 22px;
    border-radius: 6px;
    display: grid;
    place-items: center;
    background: color-mix(in srgb, var(--sb-tone) 14%, transparent);
    color: var(--sb-tone);
  }
  .sb-item.is-active .sb-squircle {
    background: var(--sb-tone);
    color: #ffffff;
  }
  :global([data-theme='dark']) .sb-item.is-active .sb-squircle {
    background: color-mix(in srgb, var(--sb-tone) 24%, transparent);
    color: var(--sb-tone);
  }

  .sb-item-label {
    flex: 1;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .sb-badge {
    flex: 0 0 auto;
    padding: 1px 6px;
    border-radius: var(--rad-pill);
    background: var(--fill);
    color: var(--ink-3);
    font-size: var(--fs-label);
    font-weight: 500;
    font-variant-numeric: tabular-nums;
  }
  .sb-item.is-active .sb-badge {
    background: var(--accent-soft);
    color: var(--accent-text);
  }

  .sb-hits {
    display: flex;
    flex-direction: column;
    gap: 2px;
  }
  .sb-empty {
    padding: var(--sp-4) var(--sp-2);
    text-align: center;
    font-size: var(--fs-sm);
    color: var(--ink-3);
  }
  .sb-hit {
    width: 100%;
    appearance: none;
    border: 0;
    background: transparent;
    display: flex;
    flex-direction: column;
    gap: 2px;
    padding: 6px var(--sp-2);
    border-radius: var(--rad-control);
    text-align: left;
    font-family: var(--font-sans);
    cursor: default;
    transition: background var(--dur-fast) var(--ease);
  }
  .sb-hit:hover,
  .sb-hit.is-active {
    background: var(--sb-active-bg);
  }
  .sb-hit:focus-visible {
    outline: 2px solid var(--accent-ring);
    outline-offset: -2px;
  }
  .sb-hit-top {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: var(--sp-2);
    min-width: 0;
  }
  .sb-hit-title {
    font-size: var(--fs-sm);
    font-weight: 550;
    color: var(--ink);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .sb-hit.is-active .sb-hit-title {
    color: var(--accent-text);
  }
  .sb-hit-tab {
    flex: 0 0 auto;
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .sb-hit-desc {
    font-size: var(--fs-label);
    line-height: 15px;
    color: var(--ink-3);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .sb-footer {
    flex: 0 0 auto;
    padding: var(--sp-2) var(--sp-3);
    border-top: 0.5px solid var(--line-2);
  }
  .sb-footer-text {
    display: block;
    font-size: var(--fs-label);
    line-height: 15px;
    color: var(--ink-3);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
</style>
