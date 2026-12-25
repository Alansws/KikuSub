<script lang="ts">
  import Icon from '../Icon.svelte';
  import { MacButton, PopoverControl } from '../ui';
  import {
    activeExamples,
    activeProfileName,
    activeTermPrefs,
    copyVisibleExamples,
    effectiveInheritedTermPrefs,
    exportStyleMemory,
    openStyleDistill,
    openStyleHarvest,
    openStyleImport,
    openStyleNew,
    setViewingStyleProfile,
    styleMemory,
  } from '../../lib/styleMemory.svelte';
  import { app } from '../../lib/store.svelte';

  let { inHub = false }: { inHub?: boolean } = $props();

  let moreOpen = $state(false);
  const allActive = $derived(activeExamples());
  const pinnedCount = $derived(allActive.filter((row) => row.pinned).length);
  const ownRuleCount = $derived(activeTermPrefs().length);
  const inheritedRuleCount = $derived(effectiveInheritedTermPrefs().length);
  const boundProfileName = $derived(
    styleMemory.profiles.find((row) => row.id === styleMemory.projectBoundProfile)?.name ??
      styleMemory.projectBoundProfile,
  );
  const showBoundHint = $derived(
    Boolean(
      styleMemory.projectBoundProfile &&
        styleMemory.projectBoundProfile !== styleMemory.active,
    ),
  );
</script>

<header class="sty-head">
  <div class="titles">
    <div class="title-row">
      {#if !inHub}
        <h1>译文风格</h1>
      {/if}
      <span class="lead">
        {activeProfileName()} · {allActive.length} 条对比样本 · {ownRuleCount} 条规则{#if inheritedRuleCount}（+{inheritedRuleCount} 继承）{/if} · {pinnedCount} 黄金置顶
      </span>
      {#if showBoundHint}
        <MacButton
          size="sm"
          variant="ghost"
          class="bound-hint"
          data-sty-bound-hint
          title="点击查看作品集绑定分组"
          onclick={() => setViewingStyleProfile(styleMemory.projectBoundProfile)}
        >
          当前片由作品集「{styleMemory.projectBoundCollectionName || '未命名'}」绑定「{boundProfileName}」
        </MacButton>
      {/if}
    </div>
  </div>
  <div class="head-actions">
    <MacButton
      size="sm"
      variant="secondary"
      data-sty-distill
      title="提炼为可复用风格规则"
      onclick={() => void openStyleDistill()}
    >
      <Icon name="sparkle" size={11} />
      提炼风格规则
    </MacButton>
    {#if app.cues.length}
      <MacButton
        size="sm"
        variant="primary"
        data-sty-harvest
        title="从当前影片收割差异句"
        onclick={() => void openStyleHarvest(styleMemory.viewing)}
      >
        <Icon name="sparkle" size={11} />
        从本片收割
      </MacButton>
    {/if}
    {#if styleMemory.activeTab === 'examples'}
      <MacButton
        size="sm"
        variant={app.cues.length ? 'secondary' : 'primary'}
        data-sty-new
        title="新建对比样本"
        onclick={openStyleNew}
      >
        <Icon name="plus" size={11} />
        新建
      </MacButton>
    {/if}
    <PopoverControl
      bind:open={moreOpen}
      align="right"
      width={184}
      variant="menu"
      panelClass="sty-more-pop"
      ariaLabel="风格库更多操作"
      onclose={() => (moreOpen = false)}
    >
      {#snippet trigger({ open: isOpen, toggle })}
        <MacButton
          size="sm"
          variant="ghost"
          icon
          active={isOpen}
          data-sty-more
          ariaHaspopup="menu"
          ariaExpanded={isOpen}
          title="更多操作"
          ariaLabel="风格库更多操作"
          onclick={toggle}
        >
          <Icon name="more" size={14} />
        </MacButton>
      {/snippet}
      {#snippet children()}
        <div class="menu" role="menu" data-sty-menu>
          <button
            type="button"
            role="menuitem"
            data-sty-import
            onclick={() => {
              moreOpen = false;
              openStyleImport();
            }}
          >
            <Icon name="tray" size={11} />粘贴导入
          </button>
          <button
            type="button"
            role="menuitem"
            data-sty-copy-all
            onclick={() => {
              moreOpen = false;
              void copyVisibleExamples();
            }}
          >
            <Icon name="copy" size={11} />复制当前列表
          </button>
          <div class="menu-sep" role="separator"></div>
          <button
            type="button"
            role="menuitem"
            data-sty-export
            onclick={() => {
              moreOpen = false;
              void exportStyleMemory('json');
            }}
          >
            <Icon name="export" size={11} />导出 JSON 备份
          </button>
          <button
            type="button"
            role="menuitem"
            onclick={() => {
              moreOpen = false;
              void exportStyleMemory('tsv');
            }}
          >
            <Icon name="export" size={11} />导出 TSV 表格
          </button>
          <button
            type="button"
            role="menuitem"
            onclick={() => {
              moreOpen = false;
              void exportStyleMemory('md');
            }}
          >
            <Icon name="export" size={11} />导出 Markdown 表格
          </button>
        </div>
      {/snippet}
    </PopoverControl>
  </div>
</header>

<style>
  .sty-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-4);
    flex-wrap: wrap;
  }
  .titles {
    flex: 1 1 auto;
    min-width: 240px;
  }
  .title-row {
    display: flex;
    align-items: baseline;
    gap: var(--sp-2);
    flex-wrap: wrap;
  }
  .titles h1 {
    margin: 0;
    font-size: var(--fs-display);
    font-weight: 650;
    letter-spacing: -0.01em;
    color: var(--ink);
  }
  .lead {
    font-size: var(--fs-label);
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
  .bound-hint {
    appearance: none;
    border: 0;
    background: var(--fill);
    color: var(--ink-2);
    font: inherit;
    font-size: var(--fs-label);
    padding: 2px var(--sp-2);
    border-radius: var(--rad-pill);
    cursor: default;
    transition:
      background var(--dur-fast) var(--ease),
      color var(--dur-fast) var(--ease);
  }
  .bound-hint:hover {
    background: var(--accent-soft);
    color: var(--accent-text);
  }
  .head-actions {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-2);
    flex: 0 0 auto;
  }
  .head-actions :global(.ui-btn) {
    flex: 0 0 auto;
    white-space: nowrap;
  }
  .menu {
    display: flex;
    flex-direction: column;
    gap: 1px;
  }
  .menu button {
    appearance: none;
    border: 0;
    background: transparent;
    font: inherit;
    font-size: 12px;
    text-align: left;
    padding: 6px 9px;
    border-radius: 6px;
    color: var(--ink-2);
    cursor: default;
    display: flex;
    align-items: center;
    gap: 6px;
    white-space: nowrap;
  }
  .menu button:hover:not(:disabled) {
    background: var(--fill);
    color: var(--ink);
  }
  .menu-sep {
    height: 0.5px;
    margin: var(--sp-1);
    background: var(--line-2);
  }
</style>
