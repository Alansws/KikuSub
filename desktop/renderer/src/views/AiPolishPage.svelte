<script lang="ts">
  /**
   * AI 润色页外壳：两个 Tab（锁轴润色 / 重排润色）共用同一套 44px 主工作条。
   *
   * 2026-12-11 起**不再有独立的 `.mode-row`**：Tab 通过 snippet 传进两个子视图，
   * 直接渲染在主工作条最左。以前这一行单独占 44px，右边还常驻一句灰字说明书
   * `先改文字；断句不对时，再切到重排。`（违反 DESIGN.md §1.2 #4）——
   * 现在那句话收进 Tab 右侧的 ⓘ 气泡里。
   *
   * 2026-12-14 T5：Tab 从「只改文字 / 重排断句」改名为「锁轴润色 / 重排润色」。
   * 旧名描述的是**动作**（改字 / 断句），新名描述的是**结果**（轴不动 / 轴重排），
   * 与用户实际决策的顺序一致：先看「这句要不要动时间轴」。
   */
  import type { Snippet } from 'svelte';
  import { SegmentedControl, type SegmentOption } from '../components/ui';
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
    // 先记再切：侧栏与 ⌘5 都靠这条记忆落回用户停的那一页。
    rememberAiTab(next);
    setView(next);
  }
</script>

{#snippet modeTabs()}
  <SegmentedControl
    {options}
    value={view}
    size="sm"
    ariaLabel="AI 润色模式"
    onchange={choose}
  />
{/snippet}

<div class="ai-polish-page">
  <div class="mode-body" class:mode-hidden={view !== 'polish'}>
    <PolishView {modeTabs} />
  </div>
  <div class="mode-body" class:mode-hidden={view !== 'reshape'}>
    <ReshapeView {modeTabs} />
  </div>
</div>

<style>
  .ai-polish-page { display: flex; flex: 1; min-height: 0; flex-direction: column; }
  .mode-body { display: flex; flex: 1; min-height: 0; }
  .mode-hidden { display: none; }
</style>
