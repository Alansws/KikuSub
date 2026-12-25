<script lang="ts">
  /**
   * 「译制规范」统一工作区外壳（⌘0）。
   *
   * 合并原侧栏三个规则资产页：`本片专名`（glossary）/ `译文风格`（style）/ `提示词模板`（prompts）。
   * 顶部 44px 下划线 `TabBar` 与滚动内容物理分离，不与页内 `SegmentedControl` 叠成两道凹槽。
   * 三个子视图保持 Keep-Alive 挂载，切换无闪屏且各保留独立滚动与编辑草稿。
   */
  import { untrack } from 'svelte';
  import { TabBar, type SegmentOption } from '../components/ui';
  import { glossary } from '../lib/glossary.svelte';
  import { prompts } from '../lib/promptStore.svelte';
  import { isRulesView, type RulesTab } from '../lib/rulesTab';
  import { rememberRulesTab } from '../lib/rulesTab.svelte';
  import { app, setView } from '../lib/store.svelte';
  import { activeExamples } from '../lib/styleMemory.svelte';
  import GlossaryView from './GlossaryView.svelte';
  import PromptView from './PromptView.svelte';
  import StyleMemoryView from './StyleMemoryView.svelte';

  let { view }: { view: RulesTab } = $props();

  const tabOptions: SegmentOption[] = $derived([
    {
      value: 'glossary',
      label: '本片专名',
      badge: glossary.entries.length || '',
      title: '当前工程的人名、地名与作品设定（硬约束）',
    },
    {
      value: 'style',
      label: '译文风格',
      badge: activeExamples().length || '',
      title: '跨片通用的翻译样本、译法偏好与禁词（软偏好）',
    },
    {
      value: 'prompts',
      label: '提示词模板',
      badge: prompts.items.length || '',
      title: 'AI 润色、重排与翻译使用的指令骨架',
    },
  ]);

  const hintText = $derived(
    view === 'glossary'
      ? '优先级 1 · 硬约束，转写 / 润色 / 翻译照此执行'
      : view === 'style'
        ? '优先级 2 · 跨片软偏好，冲突时以本片专名为准'
        : '想调整 AI 工作方式，或把字幕复制给网页 AI 时用',
  );

  function choose(next: string) {
    if (!isRulesView(next)) return;
    rememberRulesTab(next);
    setView(next);
  }

  // CLI / 菜单 / 直达快捷键切入时自动同步记忆，只读 app.view，避免循环依赖。
  $effect(() => {
    const v = app.view;
    if (isRulesView(v)) {
      untrack(() => rememberRulesTab(v));
    }
  });
</script>

<div class="rh-shell">
  <header class="rh-head">
    <div class="rh-tabs">
      <TabBar
        options={tabOptions}
        value={view}
        ariaLabel="译制规范分类"
        itemClass="rh-tab"
        onchange={choose}
      />
    </div>
    <span class="rh-hint">{hintText}</span>
  </header>

  <div class="rh-body">
    <div class="rh-pane" class:tab-hidden={view !== 'glossary'}>
      <GlossaryView />
    </div>
    <div class="rh-pane" class:tab-hidden={view !== 'style'}>
      <StyleMemoryView inHub={true} />
    </div>
    <div class="rh-pane" class:tab-hidden={view !== 'prompts'}>
      <PromptView />
    </div>
  </div>
</div>

<style>
  .rh-shell {
    display: flex;
    flex-direction: column;
    flex: 1 1 auto;
    min-height: 0;
    height: 100%;
    background: var(--canvas);
  }
  .rh-head {
    flex: 0 0 44px;
    height: 44px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-3);
    padding: 0 var(--sp-4);
    background: var(--canvas);
    border-bottom: 0.5px solid var(--line-2);
  }
  .rh-tabs {
    height: 100%;
    display: flex;
    align-items: stretch;
    min-width: 0;
  }
  .rh-hint {
    font-size: var(--fs-label);
    color: var(--ink-3);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .rh-body {
    flex: 1 1 auto;
    min-height: 0;
    display: flex;
    flex-direction: column;
  }
  .rh-pane {
    flex: 1 1 auto;
    min-height: 0;
    display: flex;
    flex-direction: column;
  }
  .tab-hidden {
    display: none;
  }
</style>
