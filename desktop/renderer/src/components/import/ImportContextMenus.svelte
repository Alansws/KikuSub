<script lang="ts">
  import Icon from '../Icon.svelte';
  import { portal } from '../../lib/portal';
  import type { CollectionItem } from '../../lib/collectionApi';
  import type { ImportMenuItem, RecentItem } from '../../lib/recentProjects';

  let {
    ctxMenu = null,
    colMenu = null,
    ctxCollectionMember = null,
    hasCollections = false,
    menuItemsFor,
    onCloseCtx,
    onCloseCol,
    onCtxAction,
    onRemoveFromCollection,
    onRequestMove,
    onRequestRename,
    onOpenStylePicker,
    onBatchSetCover,
    onRequestDisband,
  }: {
    ctxMenu?: { x: number; y: number; item: RecentItem; isCurrent: boolean } | null;
    colMenu?: { x: number; y: number; collection: CollectionItem } | null;
    ctxCollectionMember?: { collectionId: string; projectId: string } | null;
    hasCollections?: boolean;
    menuItemsFor: (item: RecentItem, isCurrent: boolean) => ImportMenuItem[];
    onCloseCtx: () => void;
    onCloseCol: () => void;
    onCtxAction: (action: ImportMenuItem['action'], item: RecentItem) => void;
    onRemoveFromCollection: (collectionId: string, projectId: string) => void;
    onRequestMove: (item: RecentItem) => void;
    onRequestRename: (col: CollectionItem) => void;
    onOpenStylePicker: (col: CollectionItem) => void;
    onBatchSetCover: (col: CollectionItem) => void;
    onRequestDisband: (col: CollectionItem) => void;
  } = $props();
</script>

{#if ctxMenu}
  {@const item = ctxMenu.item}
  {@const isCurrent = ctxMenu.isCurrent}
  {@const items = menuItemsFor(item, isCurrent)}
  <button
    type="button"
    class="ctx-backdrop"
    use:portal
    aria-label="关闭菜单"
    onclick={onCloseCtx}
    oncontextmenu={(e) => {
      e.preventDefault();
      onCloseCtx();
    }}
  ></button>
  <div
    class="ctx-menu"
    use:portal
    style="left:{ctxMenu.x}px;top:{ctxMenu.y}px"
    role="menu"
    aria-label={isCurrent ? '当前工程操作' : '媒体文件操作'}
  >
    <div class="ctx-head" title={item.path}>
      <span class="ctx-title">{item.name}</span>
      {#if isCurrent}
        <span class="ctx-badge">当前</span>
      {/if}
    </div>
    {#each items as entry (entry.action)}
      {#if entry.sep}
        <div class="ctx-sep" role="separator"></div>
      {/if}
      <button
        type="button"
        class="ctx-item"
        class:danger={entry.danger === true}
        role="menuitem"
        disabled={entry.disabled === true}
        onclick={() => onCtxAction(entry.action, item)}
      >
        <Icon name={entry.icon} size={13} />
        <span class="ctx-label">{entry.label}</span>
        {#if entry.hint}
          <span class="ctx-hint">{entry.hint}</span>
        {/if}
      </button>
    {/each}
    {#if ctxCollectionMember}
      <div class="ctx-sep" role="separator"></div>
      <button
        type="button"
        class="ctx-item"
        role="menuitem"
        onclick={() => {
          const target = ctxCollectionMember;
          if (target) onRemoveFromCollection(target.collectionId, target.projectId);
        }}
      >
        <Icon name="folder" size={13} />
        <span class="ctx-label">移出作品文件夹</span>
      </button>
    {:else if hasCollections}
      <div class="ctx-sep" role="separator"></div>
      <button
        type="button"
        class="ctx-item"
        role="menuitem"
        onclick={() => {
          onCloseCtx();
          onRequestMove(item);
        }}
      >
        <Icon name="folder" size={13} />
        <span class="ctx-label">移入作品文件夹</span>
      </button>
    {/if}
  </div>
{/if}

{#if colMenu}
  {@const col = colMenu.collection}
  <button
    type="button"
    class="ctx-backdrop"
    use:portal
    aria-label="关闭菜单"
    onclick={onCloseCol}
    oncontextmenu={(e) => {
      e.preventDefault();
      onCloseCol();
    }}
  ></button>
  <div
    class="ctx-menu"
    use:portal
    style="left:{colMenu.x}px;top:{colMenu.y}px"
    role="menu"
    aria-label="作品文件夹操作"
  >
    <div class="ctx-head" title={col.root_dir || col.name}>
      <span class="ctx-title">{col.name}</span>
    </div>
    <button
      type="button"
      class="ctx-item"
      role="menuitem"
      onclick={() => {
        onCloseCol();
        onRequestRename(col);
      }}
    >
      <Icon name="doc" size={13} />
      <span class="ctx-label">重命名文件夹</span>
    </button>
    <button
      type="button"
      class="ctx-item"
      role="menuitem"
      onclick={() => onOpenStylePicker(col)}
    >
      <Icon name="list" size={13} />
      <span class="ctx-label">切换绑定风格分组</span>
    </button>
    <button
      type="button"
      class="ctx-item"
      role="menuitem"
      onclick={() => onBatchSetCover(col)}
    >
      <Icon name="film" size={13} />
      <span class="ctx-label">批量给音频设封面</span>
    </button>
    <div class="ctx-sep" role="separator"></div>
    <button
      type="button"
      class="ctx-item danger"
      role="menuitem"
      onclick={() => {
        onCloseCol();
        onRequestDisband(col);
      }}
    >
      <Icon name="trash" size={13} />
      <span class="ctx-label">解散文件夹</span>
    </button>
  </div>
{/if}

<style>
  .ctx-backdrop {
    position: fixed;
    inset: 0;
    z-index: 70;
    border: 0;
    padding: 0;
    margin: 0;
    background: transparent;
    cursor: default;
  }
  .ctx-menu {
    position: fixed;
    z-index: 71;
    width: 228px;
    padding: var(--sp-1);
    border-radius: var(--rad-sheet);
    background: var(--raise);
    border: 1px solid var(--line);
    box-shadow: var(--shadow-pop);
  }
  .ctx-head {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding: var(--sp-1) var(--sp-2) 5px;
    margin-bottom: var(--sp-1);
    border-bottom: 0.5px solid var(--line-2);
    font-size: var(--fs-label);
    color: var(--ink-3);
    min-width: 0;
  }
  .ctx-title {
    flex: 1;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .ctx-badge {
    flex: 0 0 auto;
    padding: 1px 5px;
    border-radius: var(--rad-xs);
    background: color-mix(in srgb, var(--accent) 16%, transparent);
    color: var(--accent);
    font-size: var(--fs-label);
    font-weight: 600;
  }
  .ctx-item {
    appearance: none;
    border: 0;
    background: transparent;
    color: var(--ink);
    font: inherit;
    width: 100%;
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    height: 28px;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-control);
    cursor: default;
    text-align: left;
  }
  .ctx-item:hover:not(:disabled) {
    background: var(--accent);
    color: var(--on-accent);
  }
  .ctx-item:disabled {
    opacity: 0.45;
  }
  .ctx-item.danger {
    color: var(--danger);
  }
  .ctx-item.danger:hover:not(:disabled) {
    background: var(--danger);
    color: var(--on-accent);
  }
  .ctx-label {
    flex: 0 0 auto;
    font-size: 12.5px;
    white-space: nowrap;
  }
  .ctx-hint {
    flex: 1;
    min-width: 0;
    font-size: var(--fs-label);
    color: var(--ink-3);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    text-align: right;
  }
  .ctx-item:hover:not(:disabled) .ctx-hint {
    color: var(--on-accent);
    opacity: 0.78;
  }
  .ctx-sep {
    height: 0.5px;
    margin: var(--sp-1) 6px;
    background: var(--line-2);
  }
</style>
