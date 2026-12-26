<script lang="ts">
  import Icon from './Icon.svelte';
  import { IconButton, MacButton, PopoverControl, SegmentedControl } from './ui';
  import {
    createManualMilestone,
    cueHistory,
    deleteMilestoneById,
    jumpCueHistory,
    loadCueHistory,
    loadMilestones,
    restoreMilestoneById,
    toggleCueHistory,
  } from '../lib/historyStore.svelte';
  import { loadChapters } from '../lib/chapters.svelte';
  import { focusTimelineEntry } from '../lib/workspaceSync.svelte';

  let showCreateInput = $state(false);
  let milestoneTitle = $state('');

  function clock(seconds: number): string {
    return new Date(seconds * 1000).toLocaleTimeString('zh-CN', {
      hour12: false,
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
    });
  }

  const cueSteps = $derived(Math.max(0, cueHistory.items.length - 1));
  const hasUndoneBranch = $derived(cueHistory.items.some((it) => it.state === 'undone'));

  const filteredHistoryRows = $derived.by(() => {
    const rows = cueHistory.items
      .map((item, index) => ({ item, index }))
      .reverse();
    if (cueHistory.filter === 'agent') {
      return rows.filter((r) => r.item.actor === 'agent');
    }
    if (cueHistory.filter === 'milestone') {
      return rows.filter((r) => Boolean(r.item.is_milestone));
    }
    return rows;
  });

  const tabOptions = $derived([
    { value: 'timeline', label: `时间线 (${cueSteps}/${cueHistory.limit})` },
    { value: 'milestones', label: `里程碑 (${cueHistory.milestones.length})` },
  ]);

  async function submitCreate(): Promise<void> {
    const title = milestoneTitle.trim() || '精校前备份';
    const ok = await createManualMilestone(title);
    if (ok) {
      milestoneTitle = '';
      showCreateInput = false;
      cueHistory.activeTab = 'milestones';
    }
  }
</script>

<PopoverControl
  bind:open={cueHistory.open}
  align="right"
  width={348}
  variant="menu"
  panelClass="hist-panel"
  ariaLabel="历史与存档"
  onclose={() => {
    showCreateInput = false;
    void toggleCueHistory(false);
  }}
>
  {#snippet trigger({ open: isHistOpen })}
    <MacButton
      variant="ghost"
      size="sm"
      icon
      active={isHistOpen}
      ariaPressed={isHistOpen}
      onclick={() => toggleCueHistory()}
      title="历史与里程碑存档（可按步跳转或恢复命名存档）"
      ariaLabel="历史与存档"
    >
      <Icon name="history" size={14} />
    </MacButton>
  {/snippet}

  {#snippet children()}
    <div class="hist-panel-inner" role="dialog" aria-label="历史与存档">
      <div class="hist-head">
        <span class="hist-title">历史与存档</span>
        <MacButton
          variant="secondary"
          size="sm"
          onclick={() => {
            showCreateInput = !showCreateInput;
          }}
          title="保存当前工作区为命名里程碑"
        >
          <Icon name="plus" size={11} />
          <span>存档</span>
        </MacButton>
      </div>

      {#if showCreateInput}
        <form
          class="hist-create-row"
          onsubmit={(e) => {
            e.preventDefault();
            void submitCreate();
          }}
        >
          <input
            class="hist-create-input"
            type="text"
            bind:value={milestoneTitle}
            placeholder="精校前备份"
            maxlength={80}
            autofocus
          />
          <MacButton
            variant="primary"
            size="sm"
            type="submit"
            disabled={cueHistory.creatingMilestone}
          >
            {cueHistory.creatingMilestone ? '保存中' : '保存'}
          </MacButton>
        </form>
      {/if}

      <div class="hist-seg-wrap">
        <SegmentedControl
          value={cueHistory.activeTab}
          options={tabOptions}
          onchange={(v) => {
            cueHistory.activeTab = v as 'timeline' | 'milestones';
          }}
          size="sm"
          ariaLabel="切换时间线或里程碑"
        />
      </div>

      {#if cueHistory.activeTab === 'timeline'}
        <div class="hist-chips" role="group" aria-label="筛选历史步骤">
          <button
            class="hist-chip"
            class:active={cueHistory.filter === 'all'}
            onclick={() => (cueHistory.filter = 'all')}
          >
            全部
          </button>
          <button
            class="hist-chip"
            class:active={cueHistory.filter === 'agent'}
            onclick={() => (cueHistory.filter = 'agent')}
          >
            仅 Agent
          </button>
          <button
            class="hist-chip"
            class:active={cueHistory.filter === 'milestone'}
            onclick={() => (cueHistory.filter = 'milestone')}
          >
            仅存档
          </button>
        </div>

        <div class="hist-list">
          {#if cueHistory.error}
            <div class="hist-empty hist-error">
              <span>读取历史失败：{cueHistory.error}</span>
              <button class="hist-retry" onclick={() => void loadCueHistory()}>重试</button>
            </div>
          {:else if !filteredHistoryRows.length}
            <div class="hist-empty">
              {cueHistory.loading ? '正在读取历史…' : '还没有可回溯的操作'}
            </div>
          {/if}
          {#each filteredHistoryRows as row (row.item.seq || row.index)}
            <div
              class="hist-item-row"
              class:current={row.item.state === 'current'}
              class:undone={row.item.state === 'undone'}
            >
              <button
                class="hist-item"
                onclick={() => {
                  void jumpCueHistory(row.item.id).then(() => loadChapters(true));
                }}
                title={row.item.state === 'current'
                  ? '当前状态'
                  : row.item.state === 'undone'
                    ? '点击重做到这一步'
                    : '点击回到这一步'}
              >
                <span class="hist-icon">
                  {#if row.item.state === 'current'}
                    <Icon name="check" size={11} />
                  {:else if row.item.state === 'undone'}
                    <Icon name="redo" size={11} />
                  {:else}
                    <Icon name="undo" size={11} />
                  {/if}
                </span>
                {#if row.item.actor === 'agent'}
                  <span class="hist-actor-badge">Agent</span>
                {/if}
                <span class="hist-label">{row.item.label}</span>
                <span class="hist-time">{clock(row.item.at)}</span>
              </button>
              {#if (row.item.focus_index != null || row.item.focus_time != null) && row.item.state !== 'undone'}
                <IconButton
                  label="定位到修改位置"
                  size="sm"
                  onclick={() =>
                    focusTimelineEntry({
                      focus_index: row.item.focus_index ?? null,
                      focus_time: row.item.focus_time ?? null,
                    })}
                >
                  <Icon name="target" size={11} />
                </IconButton>
              {/if}
            </div>
          {/each}
        </div>
      {:else}
        <div class="hist-list">
          {#if cueHistory.milestonesError}
            <div class="hist-empty hist-error">
              <span>读取存档失败：{cueHistory.milestonesError}</span>
              <button class="hist-retry" onclick={() => void loadMilestones()}>重试</button>
            </div>
          {:else if !cueHistory.milestones.length}
            <div class="hist-empty">
              {cueHistory.milestonesLoading ? '正在读取存档…' : '还没有里程碑存档，可点右上角「+ 存档」'}
            </div>
          {/if}
          {#each cueHistory.milestones as ms (ms.id)}
            <div class="ms-row">
              <span class="ms-kind-ic" title={ms.kind === 'manual' ? '手动存档' : '自动存档'}>
                <Icon name={ms.kind === 'manual' ? 'star' : 'flag'} size={12} />
              </span>
              <div class="ms-main">
                <div class="ms-title-line">
                  <span class="ms-title">{ms.title}</span>
                  {#if ms.kind === 'auto'}
                    <span class="ms-auto-badge">自动</span>
                  {/if}
                </div>
                <div class="ms-meta">
                  <span>{ms.summary || `${ms.cue_count} 条`}</span>
                  <span>·</span>
                  <span>{clock(ms.at)}</span>
                </div>
              </div>
              <div class="ms-actions">
                {#if ms.kind === 'manual'}
                  <IconButton
                    label="删除存档"
                    size="sm"
                    onclick={() => void deleteMilestoneById(ms.id)}
                  >
                    <Icon name="trash" size={11} />
                  </IconButton>
                {/if}
                <MacButton
                  variant="secondary"
                  size="sm"
                  onclick={() => void restoreMilestoneById(ms.id)}
                  title="恢复到此存档（可按 ⌘Z 撤回）"
                >
                  恢复
                </MacButton>
              </div>
            </div>
          {/each}
        </div>
      {/if}

      <div class="hist-foot">
        {#if hasUndoneBranch}
          当前处于历史回退态：此时继续编辑会自动将后续步骤备份到『里程碑』中
        {:else}
          已自动保存 · 跳回并新编辑会自动留存原分支
        {/if}
      </div>
    </div>
  {/snippet}
</PopoverControl>

<style>
  .hist-panel-inner {
    width: 348px;
    max-width: 100%;
    max-height: min(460px, 68vh);
    display: flex;
    flex-direction: column;
    overflow: hidden;
    -webkit-app-region: no-drag;
  }
  .hist-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
    padding: 10px var(--sp-3) var(--sp-2);
  }
  .hist-title {
    font-size: 12.5px;
    font-weight: 600;
    color: var(--ink);
  }
  .hist-create-row {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    padding: 0 var(--sp-3) var(--sp-2);
  }
  .hist-create-input {
    flex: 1;
    min-width: 0;
    height: 24px;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-control);
    border: 1px solid var(--well-line);
    background: var(--input-bg);
    color: var(--ink);
    font: inherit;
    font-size: 12px;
  }
  .hist-seg-wrap {
    padding: 0 var(--sp-3) var(--sp-2);
    border-bottom: 1px solid var(--line-2);
  }
  .hist-chips {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    padding: var(--sp-2) var(--sp-3) var(--sp-1);
  }
  .hist-chip {
    appearance: none;
    border: 1px solid var(--line);
    background: transparent;
    color: var(--ink-2);
    height: 22px;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-pill);
    font: inherit;
    font-size: var(--fs-label);
    cursor: pointer;
  }
  .hist-chip:hover {
    background: var(--row-hover);
  }
  .hist-chip.active {
    background: var(--accent-soft);
    border-color: color-mix(in srgb, var(--accent) 40%, transparent);
    color: var(--accent-text);
    font-weight: 500;
  }
  .hist-list {
    overflow-y: auto;
    padding: var(--sp-1);
    display: flex;
    flex-direction: column;
    gap: 2px;
    min-height: 80px;
  }
  .hist-item-row {
    display: flex;
    align-items: center;
    gap: 2px;
    border-radius: var(--rad-xs);
    padding-right: 3px;
  }
  .hist-item-row:hover {
    background: var(--row-hover);
  }
  .hist-item-row.current {
    background: var(--accent-soft);
  }
  .hist-item-row.current .hist-label {
    color: var(--accent-text);
    font-weight: 600;
  }
  .hist-item-row.undone {
    opacity: 0.55;
  }
  .hist-item {
    appearance: none;
    border: 0;
    background: transparent;
    color: var(--ink);
    font: inherit;
    flex: 1;
    min-width: 0;
    display: flex;
    align-items: center;
    gap: 6px;
    padding: 5px 7px;
    border-radius: var(--rad-xs);
    text-align: left;
    cursor: pointer;
  }
  .hist-item-row.current .hist-item {
    cursor: default;
  }
  .hist-icon {
    width: 16px;
    flex: 0 0 16px;
    display: grid;
    place-items: center;
    color: var(--ink-3);
  }
  .hist-item-row.current .hist-icon {
    color: var(--accent);
  }
  .hist-actor-badge {
    flex: 0 0 auto;
    font-size: var(--fs-label);
    font-weight: 500;
    padding: 0 5px;
    height: 16px;
    line-height: 16px;
    border-radius: var(--rad-pill);
    background: var(--accent-soft);
    color: var(--accent-text);
  }
  .hist-label {
    flex: 1;
    min-width: 0;
    font-size: 12px;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .hist-time {
    flex: 0 0 auto;
    font-size: var(--fs-label);
    color: var(--ink-3);
    font-family: var(--font-mono);
    font-variant-numeric: tabular-nums;
  }
  .ms-row {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding: 6px var(--sp-2);
    border-radius: var(--rad-xs);
  }
  .ms-row:hover {
    background: var(--row-hover);
  }
  .ms-kind-ic {
    width: 18px;
    flex: 0 0 18px;
    display: grid;
    place-items: center;
    color: var(--accent-text);
  }
  .ms-main {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: 2px;
  }
  .ms-title-line {
    display: flex;
    align-items: center;
    gap: 5px;
    min-width: 0;
  }
  .ms-title {
    font-size: 12px;
    font-weight: 500;
    color: var(--ink);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .ms-auto-badge {
    flex: 0 0 auto;
    font-size: var(--fs-label);
    padding: 0 var(--sp-1);
    height: 15px;
    line-height: 15px;
    border-radius: var(--rad-xs);
    background: var(--fill);
    color: var(--ink-3);
  }
  .ms-meta {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    font-size: var(--fs-label);
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
  .ms-actions {
    flex: 0 0 auto;
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
  }
  .hist-empty {
    padding: 18px var(--sp-3);
    text-align: center;
    font-size: 12px;
    color: var(--ink-3);
  }
  .hist-error {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: var(--sp-2);
    color: var(--danger);
    overflow-wrap: anywhere;
  }
  .hist-retry {
    appearance: none;
    border: 1px solid var(--line);
    background: transparent;
    color: var(--ink);
    font: inherit;
    font-size: var(--fs-label);
    padding: 3px 10px;
    border-radius: var(--rad-control);
    cursor: pointer;
  }
  .hist-retry:hover {
    background: var(--row-hover);
  }
  .hist-foot {
    padding: var(--sp-2) var(--sp-3) 9px;
    border-top: 1px solid var(--line-2);
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
</style>
