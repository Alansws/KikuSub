<script lang="ts">
  /**
   * 个人词库顶栏（P1-1）：三视角分段（词库 / 词族 / 复习）、统计胶囊、
   * 撤回重做、体检、导入导出与新建。只做视图接线，状态在 lib/lexicon.svelte.ts。
   */
  import Icon from '../Icon.svelte';
  import { IconButton, MacButton, SegmentedControl, type SegmentOption } from '../ui';
  import {
    backfillRomaji,
    dueCardCount,
    lexicon,
    lexiconStats,
    redoLexicon,
    setLexiconFilter,
    undoLexicon,
  } from '../../lib/lexicon.svelte';
  import { openReviewStage } from '../../lib/lexiconReviewStore.svelte';

  let {
    view = $bindable('library'),
    onNew = undefined,
    onHealth = undefined,
    onImport = undefined,
    onExport = undefined,
    exportOpen = $bindable(false),
  }: {
    view?: 'library' | 'family' | 'review';
    onNew?: () => void;
    onHealth?: () => void;
    onImport?: () => void;
    onExport?: () => void;
    exportOpen?: boolean;
  } = $props();

  const stats = $derived(lexiconStats());
  const due = $derived(dueCardCount());
  const missingRomaji = $derived(
    lexicon.cards.filter((card) => !String(card.romaji ?? '').trim()).length,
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
    {#if missingRomaji}
      <MacButton
        size="sm"
        title={`${missingRomaji} 条还没有罗马音（带汉字的用系统分词器补齐）`}
        onclick={() => void backfillRomaji()}
      >
        <Icon name="sparkle" size={11} />
        补齐罗马音（{missingRomaji}）
      </MacButton>
    {/if}
    <IconButton
      label="撤回词库操作"
      hint={lexicon.undoLabel || '⌘Z'}
      disabled={!lexicon.canUndo}
      onclick={() => void undoLexicon()}
    >
      <Icon name="undo" size={11} />
    </IconButton>
    <IconButton
      label="重做词库操作"
      hint={lexicon.redoLabel || '⇧⌘Z'}
      disabled={!lexicon.canRedo}
      onclick={() => void redoLexicon()}
    >
      <Icon name="redo" size={11} />
    </IconButton>
    <MacButton
      size="sm"
      title="体检：找近形重复、缺释义、括号标签转正"
      data-lex-health-open
      onclick={() => onHealth?.()}
    >
      <Icon name="sparkle" size={11} />
      体检
    </MacButton>
    {#if view !== 'review'}
      <MacButton
        size="sm"
        title="沉浸式 SRS 复习：Space 翻面、1-4 评分"
        data-lex-review-open
        onclick={() => void openReviewStage('due')}
      >
        <Icon name="book" size={11} />
        开始复习
      </MacButton>
    {/if}
    <MacButton size="sm" title="批量粘贴导入" data-lex-import-open onclick={() => onImport?.()}>
      <Icon name="tray" size={11} />
      导入
    </MacButton>
    <div class="menu-anchor" onclick={(e) => e.stopPropagation()}>
      <MacButton
        size="sm"
        ariaHaspopup="menu"
        ariaExpanded={exportOpen}
        data-lex-export
        title="导出 JSON / CSV / Markdown（可仅导出已选）"
        onclick={() => {
          exportOpen = !exportOpen;
          if (exportOpen) onExport?.();
        }}
      >
        <Icon name="export" size={11} />
        导出
      </MacButton>
      {#if exportOpen}
        <div class="menu" role="menu">
          <button type="button" role="menuitem" onclick={() => onExport?.()}>
            打开导出面板
          </button>
        </div>
      {/if}
    </div>
    <MacButton variant="primary" size="sm" title="新建一条词条" data-lex-new onclick={() => onNew?.()}>
      <Icon name="plus" size={11} />
      新建
    </MacButton>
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
  .menu-anchor {
    position: relative;
  }
  .menu {
    position: absolute;
    top: calc(100% + var(--sp-1));
    right: 0;
    z-index: 10;
    min-width: 200px;
    display: flex;
    flex-direction: column;
    padding: var(--sp-1);
    border-radius: var(--rad-card);
    border: 0.5px solid var(--line);
    background: var(--raise);
    box-shadow: var(--shadow-card);
  }
  .menu button {
    appearance: none;
    border: 0;
    background: none;
    padding: var(--sp-2) var(--sp-3);
    border-radius: var(--rad-control);
    text-align: left;
    font: inherit;
    font-size: var(--fs-sm);
    color: var(--ink-2);
  }
  .menu button:hover {
    background: var(--accent-soft);
    color: var(--accent-text);
  }
</style>
