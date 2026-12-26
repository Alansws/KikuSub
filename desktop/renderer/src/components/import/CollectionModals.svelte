<script lang="ts">
  import { MacButton, ModalSheet } from '../ui';
  import type { CollectionItem } from '../../lib/collectionApi';

  let {
    collections = [],
    renameTarget = $bindable(null),
    styleTarget = $bindable(null),
    moveTarget = $bindable(null),
    disbandTarget = $bindable(null),
    styleProfiles = [],
    disbanding = false,
    onSubmitRename,
    onSubmitStyle,
    onMoveToCollection,
    onConfirmDisband,
  }: {
    collections?: CollectionItem[];
    renameTarget?: { collectionId: string; name: string } | null;
    styleTarget?: { collectionId: string; name: string; styleProfileId: string } | null;
    moveTarget?: { path: string; name: string } | null;
    disbandTarget?: CollectionItem | null;
    styleProfiles?: Array<{ id: string; name: string }>;
    disbanding?: boolean;
    onSubmitRename: () => void;
    onSubmitStyle: (profileId: string) => void;
    onMoveToCollection: (collectionId: string) => void;
    onConfirmDisband: () => void;
  } = $props();
</script>

<ModalSheet
  open={Boolean(renameTarget)}
  title="重命名作品文件夹"
  width={380}
  onclose={() => (renameTarget = null)}
>
  {#if renameTarget}
    <div class="col-modal-body">
      <input
        type="text"
        class="col-modal-input"
        bind:value={renameTarget.name}
        placeholder="输入作品文件夹名称"
        onkeydown={(e) => {
          if (e.key === 'Enter') onSubmitRename();
        }}
      />
    </div>
  {/if}
  {#snippet footer()}
    <MacButton variant="secondary" size="md" onclick={() => (renameTarget = null)}>
      取消
    </MacButton>
    <MacButton variant="primary" size="md" onclick={onSubmitRename}>
      保存
    </MacButton>
  {/snippet}
</ModalSheet>

<ModalSheet
  open={Boolean(styleTarget)}
  title="选择绑定风格分组"
  subtitle={styleTarget?.name ?? ''}
  width={380}
  onclose={() => (styleTarget = null)}
>
  {#if styleTarget}
    <div class="col-modal-list">
      <button
        type="button"
        class="col-modal-opt"
        class:is-active={!styleTarget.styleProfileId}
        onclick={() => onSubmitStyle('')}
      >
        <span>不绑定（跟随全局风格）</span>
      </button>
      {#each styleProfiles as pf (pf.id)}
        <button
          type="button"
          class="col-modal-opt"
          class:is-active={styleTarget.styleProfileId === pf.id}
          onclick={() => onSubmitStyle(pf.id)}
        >
          <span>{pf.name}</span>
        </button>
      {/each}
    </div>
  {/if}
</ModalSheet>

<ModalSheet
  open={Boolean(moveTarget)}
  title="移入作品文件夹"
  subtitle={moveTarget?.name ?? ''}
  width={380}
  onclose={() => (moveTarget = null)}
>
  <div class="col-modal-list">
    {#each collections as col (col.collection_id)}
      <button
        type="button"
        class="col-modal-opt"
        onclick={() => onMoveToCollection(col.collection_id)}
      >
        <span>{col.name}</span>
        <span class="col-modal-sub">{col.track_count} 轨</span>
      </button>
    {/each}
  </div>
</ModalSheet>

<ModalSheet
  open={Boolean(disbandTarget)}
  title="解散作品文件夹"
  subtitle={disbandTarget?.name ?? ''}
  width={420}
  closeOnBackdrop={!disbanding}
  escapeGuard={() => disbanding}
  onclose={() => {
    if (!disbanding) disbandTarget = null;
  }}
>
  {#if disbandTarget}
    <div class="col-modal-body">
      <p class="col-disband-desc">
        {#if disbandTarget.track_count > 0}
          将取消此文件夹归组，其中 {disbandTarget.track_count} 个工程会回到「最近打开」列表。
        {:else}
          将移除此空作品文件夹。
        {/if}
      </p>
      <p class="col-safe-note">
        原始媒体文件、工程字幕进度，以及已绑定的译文风格分组与个人词库（含原声切片）都会永久保留，不受影响。
      </p>
    </div>
  {/if}
  {#snippet footer()}
    <MacButton
      variant="secondary"
      size="md"
      disabled={disbanding}
      onclick={() => {
        if (!disbanding) disbandTarget = null;
      }}
    >
      取消
    </MacButton>
    <MacButton
      variant="destructive"
      destructiveSolid={true}
      size="md"
      disabled={disbanding}
      onclick={onConfirmDisband}
    >
      {disbanding ? '正在解散' : '确认解散'}
    </MacButton>
  {/snippet}
</ModalSheet>

<style>
  .col-modal-body {
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
  }
  .col-disband-desc {
    margin: 0;
    font-size: var(--fs-sm);
    color: var(--ink);
    line-height: 1.55;
  }
  .col-safe-note {
    background: var(--input-bg);
    border: 1px solid var(--line-2);
    border-radius: var(--rad-control);
    padding: var(--sp-2) var(--sp-3);
    font-size: var(--fs-sm);
    color: var(--ink-2);
    line-height: 1.45;
    margin: 0;
  }
  .col-modal-input {
    width: 100%;
    height: 28px;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-control);
    border: 1px solid var(--well-line);
    background: var(--input-bg);
    box-shadow: var(--input-shadow);
    color: var(--ink);
    font-size: var(--fs-sm);
    box-sizing: border-box;
  }
  .col-modal-input:focus-visible {
    outline: 2px solid var(--accent-ring);
    outline-offset: 1px;
  }
  .col-modal-list {
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
  }
  .col-modal-opt {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: var(--sp-2) var(--sp-3);
    border-radius: var(--rad-sm);
    border: 1px solid var(--line-2);
    background: var(--surface);
    color: var(--ink);
    font-size: var(--fs-body);
    cursor: pointer;
    text-align: left;
  }
  .col-modal-opt:hover {
    background: var(--fill);
  }
  .col-modal-opt.is-active {
    background: var(--accent-soft);
    color: var(--accent-text);
  }
  .col-modal-sub {
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
</style>
