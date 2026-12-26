<script lang="ts">
  /**
   * 外部 Agent 结构建议弹窗（`StructureOpsSheet`）。
   * 救活 CLI `kikusub propose structure`：平时零占位，有 `.ai-structure.json` 时
   * 在重排页 `StatusStrip` 一键展开，复用既有 `lib/structure.svelte.ts` 原子应用。
   */
  import { Badge, CheckBox, EmptyState, MacButton, ModalSheet } from '../ui';
  import {
    applyStructureOps,
    discardStructure,
    selectedStructureCount,
    setAllStructureOps,
    structure,
    toggleStructureOp,
  } from '../../lib/structure.svelte';
  import type { StructureOpView } from '../../lib/api';

  let {
    open = $bindable(false),
  }: {
    open?: boolean;
  } = $props();

  const selectedCount = $derived(selectedStructureCount());
  const validOps = $derived(structure.ops.filter((op) => op.conflict.length === 0));
  const allSelected = $derived(
    validOps.length > 0 && validOps.every((op) => structure.selected[op.id] !== false),
  );
  const someSelected = $derived(validOps.some((op) => structure.selected[op.id] !== false));

  function opLabel(op: StructureOpView['op']): string {
    if (op === 'merge') return '合并';
    if (op === 'retime') return '调轴';
    if (op === 'replace_text') return '改字';
    if (op === 'insert') return '插入';
    return '删除';
  }

  function opTone(op: StructureOpView['op']): 'ok' | 'warn' | 'bad' | 'info' | 'neutral' {
    if (op === 'delete') return 'bad';
    if (op === 'insert') return 'ok';
    if (op === 'merge') return 'info';
    if (op === 'retime') return 'warn';
    return 'neutral';
  }

  async function onApply() {
    if (await applyStructureOps()) open = false;
  }

  async function onDiscard() {
    await discardStructure();
    open = false;
  }
</script>

<ModalSheet
  bind:open
  title="外部 Agent 结构建议"
  subtitle={structure.ops.length
    ? `共 ${structure.ops.length} 项操作（合并 / 调轴 / 改字 / 插入 / 删除），应用压 1 步历史，⌘Z 可撤回。`
    : '当前没有待应用的结构建议。'}
  width={680}
>
  <div class="sos-body">
    {#if structure.errors.length}
      <div class="sos-err">{structure.errors[0]}</div>
    {/if}

    {#if !structure.ops.length}
      <EmptyState
        size="panel"
        icon="split"
        title="没有待应用的结构建议"
        text="外部 Agent 通过 kikusub propose structure 提交建议后会在此显示。"
      />
    {:else}
      <div class="sos-bar">
        <label class="sos-all">
          <CheckBox
            size="sm"
            checked={allSelected}
            indeterminate={someSelected && !allSelected}
            ariaLabel="全选无冲突操作"
            onclick={() => setAllStructureOps(!allSelected)}
          />
          <span>全选无冲突项（{selectedCount}/{validOps.length}）</span>
        </label>
        {#if structure.summary?.conflicts}
          <Badge tone="bad">冲突 {structure.summary.conflicts}</Badge>
        {/if}
      </div>

      <div class="sos-list">
        {#each structure.ops as op (op.id)}
          {@const blocked = op.conflict.length > 0}
          <div class="sos-row" class:blocked>
            <CheckBox
              size="sm"
              checked={!blocked && structure.selected[op.id] !== false}
              disabled={blocked}
              ariaLabel={`选择操作 ${op.id}`}
              onclick={() => toggleStructureOp(op.id)}
            />
            <Badge tone={opTone(op.op)}>{opLabel(op.op)}</Badge>
            <div class="sos-detail">
              <div class="sos-title">
                {op.index_label || `#${op.id}`}{#if op.reason} · {op.reason}{/if}
              </div>
              {#if op.before || op.after || op.text}
                <div class="sos-diff">
                  {#if op.before}
                    <span class="sos-before">{op.before}</span>
                  {/if}
                  {#if op.after || op.text}
                    <span class="sos-after">{op.after || op.text}</span>
                  {/if}
                </div>
              {/if}
              {#if blocked}
                <div class="sos-conflict">{op.conflict.join('；')}</div>
              {/if}
            </div>
          </div>
        {/each}
      </div>
    {/if}
  </div>

  {#snippet footer()}
    <div class="sos-foot">
      <MacButton
        variant="ghost"
        size="md"
        disabled={!structure.exists || structure.applying}
        onclick={() => void onDiscard()}
      >
        丢弃建议
      </MacButton>
      <div class="sos-spacer"></div>
      <MacButton variant="secondary" size="md" onclick={() => (open = false)}>关闭</MacButton>
      <MacButton
        variant="primary"
        size="md"
        disabled={!selectedCount || structure.applying}
        onclick={() => void onApply()}
      >
        {structure.applying ? '应用中…' : `应用选中（${selectedCount}）`}
      </MacButton>
    </div>
  {/snippet}
</ModalSheet>

<style>
  .sos-body {
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
    padding: 0;
  }
  .sos-err {
    font-size: 12px;
    color: var(--danger);
    padding: var(--sp-2) var(--sp-3);
    border-radius: var(--rad-control);
    background: var(--danger-soft);
  }
  .sos-bar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding-bottom: var(--sp-2);
    border-bottom: 0.5px solid var(--line-2);
  }
  .sos-all {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-2);
    font-size: 12.5px;
    color: var(--ink-2);
  }
  .sos-list {
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
    max-height: 420px;
    overflow: auto;
  }
  .sos-row {
    display: grid;
    grid-template-columns: auto auto minmax(0, 1fr);
    align-items: start;
    gap: var(--sp-2);
    padding: var(--sp-2) var(--sp-3);
    border-radius: var(--rad-control);
    background: var(--surface);
  }
  .sos-row.blocked {
    opacity: 0.65;
  }
  .sos-detail {
    display: flex;
    flex-direction: column;
    gap: 2px;
    min-width: 0;
  }
  .sos-title {
    font-size: 12.5px;
    font-weight: 550;
    color: var(--ink);
  }
  .sos-diff {
    display: flex;
    flex-direction: column;
    gap: 2px;
    font-size: 12px;
    font-family: var(--font-cue);
  }
  .sos-before {
    color: var(--ink-3);
    text-decoration: line-through;
  }
  .sos-after {
    color: var(--ink);
  }
  .sos-conflict {
    font-size: 11px;
    color: var(--danger);
  }
  .sos-foot {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    width: 100%;
  }
  .sos-spacer {
    flex: 1;
  }
</style>
