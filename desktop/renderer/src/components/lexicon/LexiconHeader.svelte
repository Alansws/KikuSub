<script lang="ts">
  /**
   * 个人词库顶栏（P1-1，2026-12-15 收敛为 2 层顶栏中的页头层）：
   * 左侧标题 + 统计；右侧仅保留「词库 | 词族 | 复习」分段 + 开始复习 + 新建 +
   * 一个「⋯」PopoverControl（收拢 体检 / 补齐罗马音 / 导入 / 导出 / 管理标签）。
   * 撤销 / 重做由全局顶栏在 `app.view === 'lexicon'` 时直连词库撤销栈，不重复渲染。
   */
  import Icon from '../Icon.svelte';
  import { MacButton, PopoverControl, SegmentedControl, type SegmentOption } from '../ui';
  import {
    backfillRomaji,
    dueCardCount,
    lexicon,
    lexiconStats,
    setLexiconFilter,
  } from '../../lib/lexicon.svelte';
  import { openReviewStage } from '../../lib/lexiconReviewStore.svelte';

  let {
    view = $bindable('library'),
    onNew = undefined,
    onHealth = undefined,
    onImport = undefined,
    onExport = undefined,
    onManageTags = undefined,
  }: {
    view?: 'library' | 'family' | 'review';
    onNew?: () => void;
    onHealth?: () => void;
    onImport?: () => void;
    onExport?: () => void;
    onManageTags?: () => void;
  } = $props();

  let moreOpen = $state(false);

  const stats = $derived(lexiconStats());
  const due = $derived(dueCardCount());
  const missingRomaji = $derived(
    lexicon.cards.filter((card) => !String(card.romaji ?? '').trim()).length,
  );
  const tagCount = $derived(
    new Set(lexicon.cards.flatMap((card) => (card.tags ?? []).map((tag) => String(tag).trim()).filter(Boolean))).size,
  );

  const viewOptions = $derived<SegmentOption[]>([
    { value: 'library', label: '词库', title: '词库卡片与列表' },
    { value: 'family', label: '词族', title: '按母词 / 子卡整理词族' },
    {
      value: 'review',
      label: '复习',
      title: '沉浸式 SRS 复习',
      badge: due > 0 ? String(due) : undefined,
      badgeTone: 'accent',
    },
  ]);

  function changeView(next: string) {
    view = next as 'library' | 'family' | 'review';
    if (next === 'review') void openReviewStage('due');
  }

  function run(action: (() => void) | undefined) {
    moreOpen = false;
    action?.();
  }
</script>

<header class="lex-head">
  <div class="titles">
    <h1>个人词库</h1>
    <p class="lead">看片时随手记下的词与语块 · 纯本地，只留在这台机器上</p>
  </div>

  <div class="stats" aria-label="词库统计">
    <span class="stat"><b>{stats.total}</b> 条</span>
    <span class="dot" aria-hidden="true"></span>
    <span class="stat" class:tone-accent={stats.added_7d > 0}>本周 +{stats.added_7d}</span>
    <span class="dot" aria-hidden="true"></span>
    <button
      type="button"
      class="stat stat-btn"
      class:tone-warn={stats.missing_meaning > 0}
      title="只看还没写中文释义的词条"
      onclick={() => setLexiconFilter(stats.missing_meaning ? 'incomplete' : 'all')}
    >
      待补释义 <b>{stats.missing_meaning}</b>
    </button>
    <span class="dot" aria-hidden="true"></span>
    <span class="stat">来源 <b>{stats.sources_count}</b> 部片</span>
  </div>

  <div class="head-actions">
    <SegmentedControl
      options={viewOptions}
      value={view}
      size="sm"
      ariaLabel="词库视角"
      onchange={changeView}
    />
    {#if view !== 'review'}
      <MacButton
        size="sm"
        variant="secondary"
        title="沉浸式 SRS 复习：Space 翻面、1-4 评分"
        data-lex-review-open
        onclick={() => void openReviewStage('due')}
      >
        <Icon name="book" size={11} />
        开始复习
      </MacButton>
    {/if}
    <MacButton variant="primary" size="sm" title="新建一条词条" data-lex-new onclick={() => onNew?.()}>
      <Icon name="plus" size={11} />
      新建
    </MacButton>

    <PopoverControl
      bind:open={moreOpen}
      align="right"
      width={224}
      variant="menu"
      panelClass="lex-more-menu"
      ariaLabel="更多词库操作"
      onclose={() => (moreOpen = false)}
    >
      {#snippet trigger({ open, toggle })}
        <MacButton
          size="sm"
          variant="ghost"
          icon
          active={open}
          ariaLabel="更多词库操作"
          ariaExpanded={open}
          title="更多：体检 · 补齐罗马音 · 导入 · 导出 · 管理标签"
          data-lex-more
          onclick={toggle}
        >
          ⋯
        </MacButton>
      {/snippet}
      {#snippet children()}
        <div class="lex-menu" role="menu" aria-label="更多词库操作">
          <button
            type="button"
            class="lm-item"
            role="menuitem"
            data-lex-health-open
            onclick={() => run(onHealth)}
          >
            <Icon name="sparkle" size={11} />
            <span class="lm-label">体检</span>
            <span class="lm-sub">近形重复与缺释义</span>
          </button>
          <button
            type="button"
            class="lm-item"
            role="menuitem"
            disabled={!missingRomaji}
            title={missingRomaji ? `${missingRomaji} 条还没有罗马音（带汉字的用系统分词器补齐）` : '所有词条都已有罗马音'}
            onclick={() => run(() => void backfillRomaji())}
          >
            <Icon name="sparkle" size={11} />
            <span class="lm-label">补齐罗马音</span>
            <span class="lm-sub">{missingRomaji ? `${missingRomaji} 条` : '已齐全'}</span>
          </button>
          <button
            type="button"
            class="lm-item"
            role="menuitem"
            data-lex-import-open
            onclick={() => run(onImport)}
          >
            <Icon name="tray" size={11} />
            <span class="lm-label">导入</span>
            <span class="lm-sub">批量粘贴与同步进度</span>
          </button>
          <button
            type="button"
            class="lm-item"
            role="menuitem"
            data-lex-export
            onclick={() => run(onExport)}
          >
            <Icon name="export" size={11} />
            <span class="lm-label">导出</span>
            <span class="lm-sub">HTML · Anki · JSON</span>
          </button>
          <button
            type="button"
            class="lm-item"
            role="menuitem"
            data-lex-manage-tags
            onclick={() => run(onManageTags)}
          >
            <Icon name="listcheck" size={11} />
            <span class="lm-label">管理标签</span>
            <span class="lm-sub">{tagCount} 个标签</span>
          </button>
        </div>
      {/snippet}
    </PopoverControl>
  </div>
</header>

<style>
  .lex-head {
    display: flex;
    align-items: center;
    gap: var(--sp-3);
    flex-wrap: wrap;
  }
  .titles {
    flex: 1 1 200px;
    min-width: 180px;
  }
  .titles h1 {
    margin: 0;
    font-size: var(--fs-display);
    font-weight: 650;
    letter-spacing: -0.01em;
    color: var(--ink);
  }
  .lead {
    margin: var(--sp-1) 0 0;
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .stats {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-2);
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .stat b {
    color: var(--ink);
    font-weight: 600;
  }
  .stat-btn {
    appearance: none;
    border: 0;
    padding: 0;
    background: none;
    font: inherit;
    color: inherit;
    cursor: default;
  }
  .tone-accent b {
    color: var(--accent-text);
  }
  .tone-warn b {
    color: var(--danger);
  }
  .dot {
    width: 3px;
    height: 3px;
    border-radius: var(--rad-pill);
    background: var(--line);
  }
  .head-actions {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-2);
    flex: 0 0 auto;
  }
  .head-actions :global(.ui-btn) {
    flex: 0 0 auto;
    white-space: nowrap;
  }
  .lex-menu {
    display: flex;
    flex-direction: column;
    gap: 2px;
    padding: var(--sp-1);
  }
  .lm-item {
    appearance: none;
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    min-height: 30px;
    padding: 0 var(--sp-2);
    border: 0;
    border-radius: var(--rad-control);
    background: transparent;
    color: var(--ink);
    font: inherit;
    font-size: var(--fs-sm);
    text-align: left;
    cursor: default;
  }
  .lm-item:hover:not(:disabled) {
    background: var(--hover);
  }
  .lm-item:disabled {
    color: var(--ink-3);
    opacity: 0.6;
  }
  .lm-label {
    flex: none;
  }
  .lm-sub {
    margin-left: auto;
    font-size: var(--fs-label);
    color: var(--ink-3);
    white-space: nowrap;
  }
</style>
