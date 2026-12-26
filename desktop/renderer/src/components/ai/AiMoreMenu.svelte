<script lang="ts">
  /**
   * AI 工作台统一 `⋯` 更多菜单（`PolishView` / `ReshapeView` / `TranslateView` 共用）。
   * 收纳低频入口：导入建议、另存副本、结构建议（重排）、启用 API/Agent 与丢弃。
   */
  import Icon from '../Icon.svelte';
  import { IconButton, MacButton, PopoverControl } from '../ui';
  import { openSettings } from '../../lib/settings/nav.svelte';

  let {
    note = '',
    apiReady = false,
    hasProposal = false,
    onImport = undefined,
    onSaveAs = undefined,
    onOpenStructure = undefined,
    onDiscard = undefined,
  }: {
    note?: string;
    apiReady?: boolean;
    hasProposal?: boolean;
    onImport?: () => void;
    onSaveAs?: () => void;
    onOpenStructure?: () => void;
    onDiscard?: () => void;
  } = $props();

  let open = $state(false);
</script>

<PopoverControl bind:open align="right" variant="menu" width={220} ariaLabel="更多操作">
  {#snippet trigger({ open: isOpen, toggle })}
    <IconButton
      size="sm"
      label="更多操作"
      active={isOpen}
      onclick={toggle}
    >
      <Icon name="more" size={14} />
    </IconButton>
  {/snippet}

  {#snippet children()}
    <div class="amm-menu" role="menu">
      {#if note}
        <div class="amm-note">{note}</div>
        <div class="amm-sep" role="separator"></div>
      {/if}
      {#if onImport}
        <MacButton
          variant="ghost"
          size="sm"
          class="amm-item"
          onclick={() => {
            open = false;
            onImport();
          }}
        >
          <Icon name="folder" size={12} />
          <span>导入建议文件…</span>
        </MacButton>
      {/if}
      {#if hasProposal && onSaveAs}
        <MacButton
          variant="ghost"
          size="sm"
          class="amm-item"
          onclick={() => {
            open = false;
            onSaveAs();
          }}
        >
          <Icon name="save" size={12} />
          <span>另存建议副本…</span>
        </MacButton>
      {/if}
      {#if onOpenStructure}
        <MacButton
          variant="ghost"
          size="sm"
          class="amm-item"
          onclick={() => {
            open = false;
            onOpenStructure();
          }}
        >
          <Icon name="split" size={12} />
          <span>结构建议（Agent ops）…</span>
        </MacButton>
      {/if}
      <div class="amm-sep" role="separator"></div>
      {#if !apiReady}
        <MacButton
          variant="ghost"
          size="sm"
          class="amm-item"
          onclick={() => {
            open = false;
            openSettings('ai');
          }}
        >
          <Icon name="sparkle" size={12} />
          <span>启用本机 / 云端自动生成…</span>
        </MacButton>
      {/if}
      <MacButton
        variant="ghost"
        size="sm"
        class="amm-item"
        onclick={() => {
          open = false;
          openSettings('agent');
        }}
      >
        <Icon name="chip" size={12} />
        <span>连接外部 Agent（CLI）…</span>
      </MacButton>
      {#if hasProposal && onDiscard}
        <div class="amm-sep" role="separator"></div>
        <MacButton
          variant="ghost"
          size="sm"
          class="amm-item danger"
          onclick={() => {
            open = false;
            onDiscard();
          }}
        >
          <Icon name="trash" size={12} />
          <span>丢弃当前建议</span>
        </MacButton>
      {/if}
    </div>
  {/snippet}
</PopoverControl>

<style>
  .amm-menu {
    display: flex;
    flex-direction: column;
    gap: 2px;
  }
  .amm-note {
    font-size: 11px;
    color: var(--ink-3);
    padding: 4px var(--sp-2);
    line-height: 15px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .amm-menu :global(.amm-item) {
    width: 100%;
    justify-content: flex-start;
    padding: 0 var(--sp-2);
    gap: 7px;
  }
  .amm-menu :global(.amm-item.danger) {
    color: var(--danger);
  }
  .amm-menu :global(.amm-item.danger:hover) {
    background: var(--danger-soft);
    color: var(--danger);
  }
  .amm-sep {
    height: 0.5px;
    background: var(--line-2);
    margin: 2px var(--sp-1);
  }
</style>
