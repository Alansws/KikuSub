<script lang="ts">
  import Icon from '../Icon.svelte';
  import { MacButton, PopoverControl } from '../ui';

  let {
    loading = false,
    generating = false,
    saving = false,
    onReload,
    onSaveAs,
    onDiscard,
  }: {
    loading?: boolean;
    generating?: boolean;
    saving?: boolean;
    onReload: () => void;
    onSaveAs: () => void;
    onDiscard: () => void;
  } = $props();

  let open = $state(false);
</script>

<PopoverControl bind:open align="right" width={160} ariaLabel="提案操作">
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
      <button
        type="button"
        class="pm-item"
        role="menuitem"
        onclick={() => {
          close();
          onReload();
        }}
        disabled={loading || generating}
      >
        重新加载
      </button>
      <button
        type="button"
        class="pm-item"
        role="menuitem"
        onclick={() => {
          close();
          onSaveAs();
        }}
        disabled={saving}
      >
        另存
      </button>
      <div class="pm-sep" role="separator"></div>
      <button
        type="button"
        class="pm-item danger"
        role="menuitem"
        onclick={() => {
          close();
          onDiscard();
        }}
      >
        丢弃
      </button>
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
