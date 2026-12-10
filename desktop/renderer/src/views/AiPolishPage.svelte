<script lang="ts">
  import { SegmentedControl, type SegmentOption } from '../components/ui';
  import { setView } from '../lib/store.svelte';
  import PolishView from './PolishView.svelte';
  import ReshapeView from './ReshapeView.svelte';

  let { view }: { view: 'polish' | 'reshape' } = $props();

  const options: SegmentOption[] = [
    { value: 'polish', label: '仅改文字（锁轴）', icon: 'pencil', title: '保持条数与时间轴不变，只改文字（⌘5）' },
    { value: 'reshape', label: '重排断句', icon: 'split', title: '可以合并、拆分与重排时间轴（⌘6）' },
  ];

  function choose(value: string) {
    setView(value === 'reshape' ? 'reshape' : 'polish');
  }
</script>

<div class="ai-polish-page">
  <div class="mode-row">
    <SegmentedControl
      {options}
      value={view}
      size="sm"
      ariaLabel="AI 润色模式"
      onchange={choose}
    />
    <span class="mode-hint">先改文字；断句不对时，再切到重排。</span>
  </div>
  <div class="mode-body" class:mode-hidden={view !== 'polish'}>
    <PolishView />
  </div>
  <div class="mode-body" class:mode-hidden={view !== 'reshape'}>
    <ReshapeView />
  </div>
</div>

<style>
  .ai-polish-page { display: flex; flex: 1; min-height: 0; flex-direction: column; }
  .mode-row {
    display: flex;
    align-items: center;
    gap: var(--sp-3);
    min-height: 44px;
    padding: 0 var(--sp-4);
    border-bottom: 1px solid var(--separator);
    background: var(--paper);
  }
  .mode-hint { color: var(--ink-3); font-size: 11.5px; }
  .mode-body { display: flex; flex: 1; min-height: 0; }
  .mode-hidden { display: none; }
</style>
