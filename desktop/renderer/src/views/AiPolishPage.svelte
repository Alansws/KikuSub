<script lang="ts">
  /**
   * AI 润色页外壳：顶层使用 44px 下划线 TabBar（锁轴润色 ｜ 重排润色），
   * 与译制规范（RulesHubView）一致，彻底消灭工具栏左端两道横向凹槽并排。
   */
  import { TabBar, type SegmentOption } from '../components/ui';
  import { setView } from '../lib/store.svelte';
  import { rememberAiTab } from '../lib/aiTab.svelte';
  import PolishView from './PolishView.svelte';
  import ReshapeView from './ReshapeView.svelte';

  let { view }: { view: 'polish' | 'reshape' } = $props();

  const options: SegmentOption[] = [
    { value: 'polish', label: '锁轴润色', icon: 'pencil', title: '时间轴与条数 1:1 锁定不动，只修错别字与听写（⌘5）' },
    { value: 'reshape', label: '重排润色', icon: 'split', title: '可合并、拆分并重写时间码，整批替换前先做体检（⌘6）' },
  ];

  function choose(value: string) {
    const next = value === 'reshape' ? 'reshape' : 'polish';
    rememberAiTab(next);
    setView(next);
  }
</script>

<div class="ai-polish-page">
  <header class="ap-head">
    <TabBar {options} value={view} ariaLabel="AI 润色模式" onchange={choose} />
  </header>
  <div class="mode-body" class:mode-hidden={view !== 'polish'}>
    <PolishView />
  </div>
  <div class="mode-body" class:mode-hidden={view !== 'reshape'}>
    <ReshapeView />
  </div>
</div>

<style>
  .ai-polish-page {
    display: flex;
    flex: 1;
    min-height: 0;
    flex-direction: column;
    background: var(--canvas);
  }
  .ap-head {
    flex: 0 0 44px;
    height: 44px;
    display: flex;
    align-items: center;
    padding: 0 var(--sp-4);
    background: var(--canvas);
    border-bottom: 0.5px solid var(--line-2);
  }
  .mode-body {
    display: flex;
    flex: 1;
    min-height: 0;
  }
  .mode-hidden {
    display: none;
  }
</style>
