<script lang="ts">
  /**
   * 顶栏最右的「···」溢出菜单（润色 / 翻译 / 重排三页共用同一枚）。
   *
   * 2026-12-11 起这里是**唯一**的溢出入口：以前重排页在正中放一个只装 ops JSON
   * 的 `···`，润色页在右侧另放一个 `ProposalMenu`，同一屏出现两个 `···`。
   * 现在低频动作（重新加载 / 另存 / 导入 / 丢弃 / 去设置配 API）全收在这里。
   */
  import type { Snippet } from 'svelte';
  import Icon from '../Icon.svelte';
  import { MacButton, PopoverControl } from '../ui';

  let {
    loading = false,
    generating = false,
    saving = false,
    apiReady = true,
    showProposal = true,
    showImport = true,
    sourceNote = '',
    sourceTitle = '',
    onReload,
    onSaveAs,
    onDiscard,
    onImport,
    onSettings,
    extra = undefined,
  }: {
    loading?: boolean;
    generating?: boolean;
    saving?: boolean;
    /** 软件内直调 API 是否就绪；未就绪时给出「配置直调 API…」入口（Q2）。 */
    apiReady?: boolean;
    showProposal?: boolean;
    showImport?: boolean;
    /** 建议来源 / 模型（4D：不再外露在工具栏，收进 ⋯ 菜单顶部一行）。 */
    sourceNote?: string;
    sourceTitle?: string;
    onReload?: () => void;
    onSaveAs?: () => void;
    onDiscard?: () => void;
    onImport?: () => void;
    onSettings?: () => void;
    /** 页面自带的低频项（插在「导入建议文件」之后）。参数是 `close`，点完自己收菜单。 */
    extra?: Snippet<[() => void]>;
  } = $props();

  let open = $state(false);
</script>

<PopoverControl bind:open align="right" width={188} ariaLabel="更多操作">
  {#snippet trigger({ open: isOpen, toggle })}
    <MacButton
      variant="ghost"
      size="sm"
      icon
      active={isOpen}
      onclick={toggle}
      title="更多操作"
      ariaLabel="更多操作"
      ariaExpanded={isOpen}
      ariaHaspopup="menu"
    >
      <Icon name="more" size={14} />
    </MacButton>
  {/snippet}

  {#snippet children({ close })}
    <div class="pm-menu" role="menu">
      {#if sourceNote}
        <div class="pm-meta" title={sourceTitle || sourceNote}>{sourceNote}</div>
        <div class="pm-sep" role="separator"></div>
      {/if}
      {#if showProposal}
        <button
          type="button"
          class="pm-item"
          role="menuitem"
          onclick={() => {
            close();
            onReload?.();
          }}
          disabled={loading || generating}
        >
          重新加载建议
        </button>
        <button
          type="button"
          class="pm-item"
          role="menuitem"
          onclick={() => {
            close();
            onSaveAs?.();
          }}
          disabled={saving}
        >
          另存建议
        </button>
        {#if showImport}
          <button
            type="button"
            class="pm-item"
            role="menuitem"
            onclick={() => {
              close();
              onImport?.();
            }}
          >
            导入建议文件
          </button>
        {/if}
        <div class="pm-sep" role="separator"></div>
      {/if}

      {#if extra}{@render extra(close)}{/if}

      {#if !apiReady}
        <button
          type="button"
          class="pm-item"
          role="menuitem"
          onclick={() => {
            close();
            onSettings?.();
          }}
        >
          配置直调 API
        </button>
      {/if}

      {#if showProposal}
        <button
          type="button"
          class="pm-item danger"
          role="menuitem"
          onclick={() => {
            close();
            onDiscard?.();
          }}
        >
          丢弃建议
        </button>
      {/if}
    </div>
  {/snippet}
</PopoverControl>

<style>
  .pm-menu {
    display: flex;
    flex-direction: column;
    gap: 2px;
    margin: calc(-1 * var(--sp-2));
    padding: var(--sp-1);
  }

  .pm-meta {
    max-width: 100%;
    padding: 2px var(--sp-2) 4px;
    font-size: var(--fs-label);
    line-height: 15px;
    color: var(--ink-3);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  .pm-item {
    appearance: none;
    border: 0;
    background: transparent;
    color: var(--ink);
    font: inherit;
    font-size: 12.5px;
    line-height: 18px;
    text-align: left;
    padding: 6px var(--sp-2);
    border-radius: var(--rad-xs);
    cursor: default;
    white-space: nowrap;
  }

  .pm-item:hover:not(:disabled) {
    background: var(--accent-soft);
    color: var(--accent-text);
  }

  .pm-item:disabled {
    opacity: 0.45;
  }

  .pm-item.danger {
    color: var(--danger);
  }

  .pm-item.danger:hover:not(:disabled) {
    background: var(--danger-soft);
    color: var(--danger);
  }

  .pm-sep {
    height: 0.5px;
    margin: 2px var(--sp-1);
    background: var(--line-2);
  }
</style>
