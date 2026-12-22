<script lang="ts">
  import Icon from '../Icon.svelte';
  import { MacButton, PopoverControl, SegmentedControl } from '../ui';
  import { confirmSheet } from '../../lib/confirmSheet.svelte';
  import {
    clearStyleSelect,
    copySelectedExamples,
    createProfileAndTransfer,
    deleteSelectedExamples,
    moveSelectedExamples,
    pinSelectedExamples,
    styleMemory,
  } from '../../lib/styleMemory.svelte';

  let bulkMoveOpen = $state(false);
  let transferMode = $state<'move' | 'copy'>('move');
  let bulkNewGroup = $state('');
  let bulkCreating = $state(false);

  const otherProfiles = $derived(styleMemory.profiles.filter((row) => row.id !== styleMemory.viewing));
  const transferOptions = [
    { value: 'move', label: '移动（原组移除）' },
    { value: 'copy', label: '复制（原组保留）' },
  ];

  async function submitBulkNewGroup(close: () => void): Promise<void> {
    const name = bulkNewGroup.trim();
    if (bulkCreating || !name) return;
    bulkCreating = true;
    try {
      const ok = await createProfileAndTransfer([...styleMemory.selectedIds], name, transferMode);
      if (ok) {
        bulkNewGroup = '';
        close();
      }
    } finally {
      bulkCreating = false;
    }
  }

  async function removeSelected() {
    const count = styleMemory.selectedIds.length;
    if (!count) return;
    const ok = await confirmSheet({
      title: `删除选中的 ${count} 条样本？`,
      message: '删除后不再参与动态召回。',
      confirmLabel: `删除 ${count} 条`,
      destructive: true,
    });
    if (ok) await deleteSelectedExamples();
  }
</script>

{#if styleMemory.selectedIds.length}
  <div class="bulk-bar" data-sty-bulk>
    <span>已选 {styleMemory.selectedIds.length} 条</span>
    <MacButton
      size="sm"
      variant="ghost"
      data-sty-bulk-copy
      title="复制已选文本"
      onclick={() => void copySelectedExamples()}
    >
      <Icon name="copy" size={13} />
      复制
    </MacButton>
    <MacButton
      size="sm"
      variant="ghost"
      data-sty-bulk-pin
      title="设为黄金置顶"
      onclick={() => void pinSelectedExamples(true)}
    >
      <Icon name="star" size={11} />
      置顶
    </MacButton>
    <MacButton
      size="sm"
      variant="ghost"
      data-sty-bulk-unpin
      title="取消黄金置顶"
      onclick={() => void pinSelectedExamples(false)}
    >
      取消置顶
    </MacButton>
    <PopoverControl
      bind:open={bulkMoveOpen}
      align="right"
      width={264}
      ariaLabel="移动或复制到分组"
      panelClass="sty-move-pop"
    >
      {#snippet trigger({ toggle })}
        <MacButton
          size="sm"
          variant="secondary"
          data-sty-bulk-move-trigger
          data-sty-bulk-target
          onclick={toggle}
        >
          <Icon name="folder" size={12} />
          移到或复制
          <Icon name="chevron-down" size={10} />
        </MacButton>
      {/snippet}
      {#snippet children({ close })}
        <div class="move-panel" data-sty-transfer-mode>
          <SegmentedControl
            size="sm"
            value={transferMode}
            options={transferOptions}
            ariaLabel="转移方式"
            onchange={(v) => (transferMode = v as 'move' | 'copy')}
          />
          <div class="move-list">
            {#each otherProfiles as profile (profile.id)}
              <button
                type="button"
                class="move-opt"
                data-sty-move-option={profile.id}
                onclick={() => {
                  void moveSelectedExamples(profile.id, transferMode);
                  close();
                }}
              >
                <Icon name="folder" size={12} />
                <span>{profile.name}</span>
              </button>
            {:else}
              <p class="move-empty">还没有其他分组，在下方新建即可</p>
            {/each}
          </div>
          <div class="move-new">
            <input
              class="move-new-input"
              data-sty-move-new-input
              bind:value={bulkNewGroup}
              placeholder="新分组名（回车即执行）"
              onkeydown={(e) => {
                if (e.key === 'Enter' && !e.isComposing) {
                  e.preventDefault();
                  e.stopPropagation();
                  void submitBulkNewGroup(close);
                }
              }}
            />
            <MacButton
              size="sm"
              variant="secondary"
              disabled={bulkCreating || !bulkNewGroup.trim()}
              onclick={() => void submitBulkNewGroup(close)}
            >
              创建
            </MacButton>
          </div>
        </div>
      {/snippet}
    </PopoverControl>
    <MacButton
      size="sm"
      variant="destructive"
      data-sty-bulk-del
      title="删除已选样本"
      onclick={() => void removeSelected()}
    >
      <Icon name="trash" size={13} />
      删除
    </MacButton>
    <MacButton size="sm" variant="ghost" onclick={clearStyleSelect}>取消选择</MacButton>
  </div>
{/if}

<style>
  .bulk-bar {
    position: absolute;
    left: 50%;
    bottom: var(--sp-4);
    transform: translateX(-50%);
    z-index: 20;
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    max-width: calc(100% - var(--sp-8));
    padding: 6px var(--sp-3);
    border-radius: var(--rad-card);
    border: 0.5px solid var(--line);
    background: var(--raise);
    box-shadow: var(--shadow-pop);
    font-size: var(--fs-label);
    color: var(--ink-2);
    white-space: nowrap;
  }
  .bulk-bar > span {
    flex: 0 1 auto;
    margin-right: var(--sp-1);
  }
  .move-panel {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
  .move-list {
    display: flex;
    flex-direction: column;
    gap: 2px;
    max-height: 220px;
    overflow-y: auto;
  }
  .move-opt {
    appearance: none;
    border: 0;
    background: transparent;
    font: inherit;
    font-size: var(--fs-sm);
    color: var(--ink-2);
    text-align: left;
    padding: 6px var(--sp-2);
    border-radius: var(--rad-control);
    display: flex;
    align-items: center;
    gap: 6px;
    cursor: default;
  }
  .move-opt:hover {
    background: var(--fill);
    color: var(--ink);
  }
  .move-empty {
    margin: 0;
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .move-new {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
  }
  .move-new-input {
    flex: 1 1 auto;
    min-width: 0;
    height: 26px;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-control);
    border: 1px solid var(--well-line);
    background: var(--input-bg);
    font: inherit;
    font-size: var(--fs-sm);
    color: var(--ink);
    outline: none;
  }
  .move-new-input:focus {
    border-color: var(--accent-ui);
    box-shadow: 0 0 0 3px var(--accent-soft);
  }
</style>
