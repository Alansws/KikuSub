<script lang="ts">
  /** 高级导出弹窗（P1）：范围（全部 / 已勾选 / 当前筛选）与格式（JSON/CSV/MD；HTML/Anki 待 P5）。 */
  import { MacButton, ModalSheet, SegmentedControl, type SegmentOption } from '../ui';
  import { lexicon, exportLexiconSubset, visibleLexiconCards } from '../../lib/lexicon.svelte';

  let {
    open = $bindable(false),
  }: { open?: boolean } = $props();

  let scope = $state<'all' | 'selected' | 'filtered'>('all');
  let format = $state<'json' | 'csv' | 'md'>('json');

  const scopeOptions = $derived<SegmentOption[]>([
    { value: 'all', label: '全部' },
    ...(lexicon.selectedIds.length
      ? [{ value: 'selected', label: `已选 ${lexicon.selectedIds.length} 张` }]
      : []),
    { value: 'filtered', label: `当前筛选 ${visibleLexiconCards().length} 张` },
  ]);
  const formatOptions: SegmentOption[] = [
    { value: 'json', label: 'JSON', title: '完整字段备份' },
    { value: 'csv', label: 'CSV', title: '表格软件' },
    { value: 'md', label: 'Markdown', title: 'Obsidian / Notion' },
  ];

  const targetCount = $derived(
    scope === 'all'
      ? lexicon.cards.length
      : scope === 'selected'
        ? lexicon.selectedIds.length
        : visibleLexiconCards().length,
  );

  async function run() {
    const ids =
      scope === 'all'
        ? null
        : scope === 'selected'
          ? lexicon.selectedIds.slice()
          : visibleLexiconCards().map((card) => card.id);
    const path = await exportLexiconSubset(ids, format);
    if (path) open = false;
  }
</script>

<ModalSheet bind:open title="导出词库" subtitle="正文只落磁盘（0600），不经 HTTP 返回" width={520}>
  <div class="export-sheet" data-lex-export-sheet>
    <div class="export-block">
      <span class="export-label">导出范围</span>
      <SegmentedControl options={scopeOptions} value={scope} size="sm" ariaLabel="导出范围" onchange={(value) => (scope = value as typeof scope)} />
    </div>
    <div class="export-block">
      <span class="export-label">格式</span>
      <SegmentedControl options={formatOptions} value={format} size="sm" ariaLabel="导出格式" onchange={(value) => (format = value as typeof format)} />
    </div>
    <p class="export-hint">将导出 {targetCount} 条词卡为 {format.toUpperCase()}。</p>
    <p class="export-hint muted">独立交互式 HTML 复习包与 Anki TSV 将在 Phase 5 接入。</p>
  </div>
  {#snippet footer()}
    <div class="export-foot">
      <MacButton size="sm" variant="ghost" onclick={() => (open = false)}>取消</MacButton>
      <MacButton size="sm" variant="primary" disabled={!targetCount || lexicon.exporting} onclick={() => void run()}>
        选择保存位置并导出
      </MacButton>
    </div>
  {/snippet}
</ModalSheet>

<style>
  .export-sheet {
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
    padding: var(--sp-3) var(--sp-4);
  }
  .export-block {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
  .export-label {
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .export-hint {
    margin: 0;
    font-size: var(--fs-sm);
    color: var(--ink-2);
  }
  .muted {
    color: var(--ink-3);
    font-size: var(--fs-label);
  }
  .export-foot {
    display: flex;
    justify-content: flex-end;
    gap: var(--sp-2);
    width: 100%;
  }
</style>
