<script lang="ts">
  import Icon from '../Icon.svelte';
  import { CheckBox, EmptyState, MacButton, PopoverControl, SegmentedControl, VirtualList } from '../ui';
  import { confirmSheet } from '../../lib/confirmSheet.svelte';
  import {
    activeProfileName,
    copyStyleEntry,
    createProfileAndTransfer,
    deleteStyleEntry,
    openStyleEdit,
    selectStyleRange,
    styleMemory,
    toggleStylePinned,
    toggleStyleSelect,
    toggleStyleSelectAll,
    transferExamples,
  } from '../../lib/styleMemory.svelte';
  import { selectAllState, siblingCount } from '../../lib/styleList';
  import type { StyleExample } from '../../lib/api';

  let {
    examples,
    allActive,
  }: {
    examples: StyleExample[];
    allActive: StyleExample[];
  } = $props();

  let rowMoveId = $state('');
  let rowTransferMode = $state<'move' | 'copy'>('move');
  let rowNewGroup = $state('');
  let rowCreating = $state(false);

  const profiles = $derived(styleMemory.profiles);
  const otherProfiles = $derived(profiles.filter((row) => row.id !== styleMemory.active));
  const selectState = $derived(
    selectAllState(
      examples.map((row) => row.id),
      styleMemory.selectedIds,
    ),
  );
  const transferOptions = [
    { value: 'move', label: '移动（原组移除）' },
    { value: 'copy', label: '复制（原组保留）' },
  ];

  function pinLabel(row: StyleExample): string {
    return row.pinned ? '取消黄金置顶' : '设为黄金示范';
  }

  function onRowClick(e: MouseEvent, id: string): void {
    const target = e.target as HTMLElement | null;
    if (
      target?.closest(
        'button, input, textarea, select, a, label, [role="checkbox"], .acts',
      )
    ) {
      return;
    }
    if (window.getSelection()?.toString().trim()) return;
    if (e.shiftKey) selectStyleRange(id);
    else toggleStyleSelect(id);
  }

  async function submitRowNewGroup(rowId: string, close: () => void): Promise<void> {
    const name = rowNewGroup.trim();
    if (rowCreating || !name) return;
    rowCreating = true;
    try {
      const ok = await createProfileAndTransfer([rowId], name, rowTransferMode);
      if (ok) {
        rowNewGroup = '';
        close();
      }
    } finally {
      rowCreating = false;
    }
  }

  async function removeExample(row: StyleExample) {
    const ok = await confirmSheet({
      title: '删除这条对比样本？',
      message: `「${row.jp}」\n\n删除后不再参与动态召回。`,
      confirmLabel: '删除',
      destructive: true,
    });
    if (ok) await deleteStyleEntry(row.id);
  }
</script>

{#if !styleMemory.loaded}
  <EmptyState icon="sparkle" title="正在读取风格库…" size="page" />
{:else if !examples.length}
  <EmptyState
    icon="sparkle"
    title={styleMemory.query || styleMemory.filter !== 'all' ? '没有匹配的样本' : '还没有对比样本'}
    text={styleMemory.query || styleMemory.filter !== 'all'
      ? '换个关键词，或把筛选切回「全部」。'
      : '最省力的入口是「从本片收割」：先应用一版 AI 译文，在核对台把不满意的句子改到满意，再来这里一键收下。'}
    size="page"
  />
{:else}
  <div class="rows" role="list">
    <div class="row-head">
      <label class="row-check" title="全选当前列表">
        <CheckBox
          size="sm"
          checked={selectState === 'all'}
          indeterminate={selectState === 'some'}
          ariaLabel={selectState === 'all' ? '取消全选' : '全选当前列表'}
          data-sty-select-all
          onclick={() => toggleStyleSelectAll()}
        />
      </label>
      <span>日语原文</span>
      <span>✕ AI 不理想</span>
      <span>✓ 我的理想译文</span>
      <span></span>
    </div>
    <VirtualList
      items={examples}
      estimateSize={() => 64}
      getKey={(row) => row.id}
      resetKey={`${styleMemory.filter}:${styleMemory.query}:${activeProfileName()}`}
    >
      {#snippet children(row)}
        {@const siblings = siblingCount(allActive, row)}
        <div
          class="row"
          class:pinned={row.pinned}
          class:selected={styleMemory.selectedIds.includes(row.id)}
          data-sty-row={row.id}
          role="listitem"
          onclick={(e) => onRowClick(e, row.id)}
        >
        <label class="row-check" title="勾选批量操作（⇧ 点击连选）">
          <CheckBox
            checked={styleMemory.selectedIds.includes(row.id)}
            ariaLabel={`勾选「${row.jp}」`}
            onclick={(e) => (e.shiftKey ? selectStyleRange(row.id) : toggleStyleSelect(row.id))}
          />
        </label>
        <div class="cell jp">
          <span class="jp-text">{row.jp}</span>
          {#if row.terms?.length}
            <span class="terms">{row.terms.join(' · ')}</span>
          {/if}
        </div>
        <div class="cell bad">{row.bad_zh || '—'}</div>
        <div class="cell good">
          {row.good_zh}
          {#if row.reason}<span class="reason">{row.reason}</span>{/if}
        </div>
        <div class="acts">
          <button
            type="button"
            class="mini"
            class:on={row.pinned}
            title={pinLabel(row)}
            aria-label={pinLabel(row)}
            onclick={() => void toggleStylePinned(row)}
          >
            <Icon name={row.pinned ? 'star-fill' : 'star'} size={13} />
          </button>
          <button
            type="button"
            class="mini"
            data-sty-edit={row.id}
            title="编辑这条样本"
            aria-label="编辑这条样本"
            onclick={() => openStyleEdit(row)}
          >
            <Icon name="pencil" size={13} />
          </button>
          <PopoverControl
            bind:open={
              () => rowMoveId === row.id,
              (v) => {
                if (v) rowMoveId = row.id;
                else if (rowMoveId === row.id) rowMoveId = '';
              }
            }
            align="right"
            width={252}
            ariaLabel="移动或复制到其他分组"
            panelClass="sty-move-pop"
            onclose={() => {
              if (rowMoveId === row.id) rowMoveId = '';
            }}
          >
            {#snippet trigger()}
              <button
                type="button"
                class="mini"
                data-sty-row-move={row.id}
                title="移动或复制到其他分组"
                aria-label="移动或复制到其他分组"
                onclick={() => {
                  rowTransferMode = 'move';
                  rowNewGroup = '';
                  rowMoveId = rowMoveId === row.id ? '' : row.id;
                }}
              >
                <Icon name="folder" size={13} />
              </button>
            {/snippet}
            {#snippet children({ close })}
              <div class="move-panel">
                <SegmentedControl
                  size="sm"
                  value={rowTransferMode}
                  options={transferOptions}
                  ariaLabel="转移方式"
                  onchange={(v) => (rowTransferMode = v as 'move' | 'copy')}
                />
                <div class="move-list">
                  {#each otherProfiles as profile (profile.id)}
                    <button
                      type="button"
                      class="move-opt"
                      data-sty-row-move-option={profile.id}
                      onclick={() => {
                        void transferExamples([row.id], profile.id, rowTransferMode);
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
                    data-sty-row-move-new
                    bind:value={rowNewGroup}
                    placeholder="新分组名（回车即执行）"
                    onkeydown={(e) => {
                      if (e.key === 'Enter' && !e.isComposing) {
                        e.preventDefault();
                        e.stopPropagation();
                        void submitRowNewGroup(row.id, close);
                      }
                    }}
                  />
                  <MacButton
                    size="sm"
                    variant="secondary"
                    disabled={rowCreating || !rowNewGroup.trim()}
                    onclick={() => void submitRowNewGroup(row.id, close)}
                  >
                    创建
                  </MacButton>
                </div>
              </div>
            {/snippet}
          </PopoverControl>
          <button
            type="button"
            class="mini"
            data-sty-copy={row.id}
            title="复制三列"
            aria-label="复制三列"
            onclick={() => void copyStyleEntry(row)}
          >
            <Icon name="copy" size={13} />
          </button>
          <button
            type="button"
            class="mini danger"
            data-sty-del={row.id}
            title="删除这条样本"
            aria-label="删除这条样本"
            onclick={() => void removeExample(row)}
          >
            <Icon name="trash" size={13} />
          </button>
        </div>
        <div class="meta">
          {#if row.pinned}<span class="meta-pill pin">黄金</span>{/if}
          {#if row.source}<span class="meta-pill" title={row.source}>{row.source}</span>{/if}
          {#if siblings}<span class="meta-pill">另有 {siblings} 种译法</span>{/if}
          {#if row.used_count}<span class="meta-pill">命中 {row.used_count}</span>{/if}
        </div>
      </div>
      {/snippet}
    </VirtualList>
  </div>
{/if}

<style>
  .rows {
    flex: 1;
    min-height: 0;
    display: flex;
    flex-direction: column;
    background: var(--surface);
    border-radius: var(--rad-card);
    box-shadow: var(--shadow-card);
    overflow: hidden;
  }
  .row-head,
  .row {
    display: grid;
    grid-template-columns: 22px minmax(180px, 1.1fr) minmax(160px, 1fr) minmax(200px, 1.3fr) 116px;
    gap: var(--sp-3);
    align-items: start;
    padding: var(--sp-2) var(--sp-3);
  }
  .row-head {
    flex-shrink: 0;
    font-size: var(--fs-label);
    letter-spacing: 0.02em;
    color: var(--ink-3);
    border-bottom: 0.5px solid var(--line-2);
    padding-bottom: 6px;
  }
  .row {
    position: relative;
    cursor: default;
    border-bottom: 0.5px solid var(--line-2);
    transition: background var(--dur-fast) var(--ease);
  }
  .row:last-child {
    border-bottom: 0;
  }
  .row:hover {
    background: var(--row-hover);
  }
  .row.selected {
    background: var(--accent-soft);
  }
  .row.pinned::before {
    content: '';
    position: absolute;
    left: 0;
    top: 8px;
    bottom: 8px;
    width: 2px;
    border-radius: 1px;
    background: color-mix(in srgb, var(--warn) 62%, transparent);
  }
  .cell {
    font-size: 12px;
    line-height: 1.55;
    word-break: break-word;
    min-width: 0;
  }
  .jp-text {
    display: block;
    font-family: var(--font-cue);
    font-size: 13.5px;
    color: var(--ink);
  }
  .terms {
    display: block;
    margin-top: 2px;
    font-family: var(--font-mono);
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .cell.bad {
    color: color-mix(in srgb, var(--danger) 62%, var(--ink-2));
  }
  .cell.good {
    color: var(--ink-2);
  }
  .reason {
    display: block;
    margin-top: 2px;
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .acts {
    display: inline-flex;
    align-items: center;
    justify-content: flex-end;
    gap: 1px;
    opacity: 0;
    transition: opacity var(--dur) var(--ease);
  }
  .row:hover .acts,
  .row:focus-within .acts,
  .row.pinned .acts {
    opacity: 1;
  }
  .meta {
    grid-column: 1 / -1;
    display: flex;
    align-items: center;
    gap: 5px;
    flex-wrap: wrap;
    margin-top: 2px;
  }
  .meta-pill {
    display: inline-flex;
    align-items: center;
    max-width: 240px;
    padding: 0 6px;
    border-radius: var(--rad-pill);
    background: var(--fill);
    color: var(--ink-3);
    font-size: var(--fs-label);
    line-height: 16px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .meta-pill.pin {
    background: var(--warn-soft);
    color: var(--warn);
  }
  .mini {
    appearance: none;
    border: 0;
    background: transparent;
    width: 24px;
    height: 24px;
    border-radius: 5px;
    display: grid;
    place-items: center;
    color: var(--ink-3);
    cursor: default;
  }
  .mini:hover {
    background: var(--fill);
    color: var(--ink);
  }
  .mini.on {
    color: var(--warn);
    opacity: 1;
  }
  .mini.danger:hover {
    color: var(--danger);
    background: var(--danger-soft);
  }
  .row-check {
    flex: 0 0 auto;
    display: inline-flex;
    align-items: center;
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
