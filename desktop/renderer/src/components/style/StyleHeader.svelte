<script lang="ts">
  import Icon from '../Icon.svelte';
  import { MacButton, PopoverControl } from '../ui';
  import {
    exportStyleMemory,
    openStyleDistill,
    openStyleHarvest,
    openStyleImport,
  } from '../../lib/styleMemory.svelte';
  import { app } from '../../lib/store.svelte';

  let moreOpen = $state(false);
</script>

<header class="sty-head">
  <div class="titles">
    <h1>风格校准库</h1>
    <p class="lead">把你精修过的译文变成对比范本 · 翻译时会按「✓ 理想」对齐</p>
  </div>
  <div class="head-actions">
    {#if app.cues.length}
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
      <MacButton
        size="sm"
        variant="primary"
        data-sty-harvest
        title="从当前影片收割差异句"
        onclick={() => void openStyleHarvest()}
      >
        <Icon name="sparkle" size={11} />
        从本片收割
      </MacButton>
    {:else}
      <MacButton
        size="sm"
        variant="primary"
        data-sty-distill
        title="提炼为可复用风格规则"
        onclick={() => void openStyleDistill()}
      >
        <Icon name="sparkle" size={11} />
        提炼风格规则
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
    align-items: flex-end;
    justify-content: space-between;
    gap: var(--sp-4);
    flex-wrap: wrap;
  }
  .titles {
    flex: 1 1 auto;
    min-width: 240px;
  }
  .titles h1 {
    margin: 0;
    font-size: 20px;
    font-weight: 650;
    letter-spacing: -0.01em;
    color: var(--ink);
  }
  .lead {
    margin: 3px 0 0;
    font-size: 11.5px;
    color: var(--ink-3);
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
