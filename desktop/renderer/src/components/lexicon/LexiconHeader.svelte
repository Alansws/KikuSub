<script lang="ts">
  /**
   * 个人词库极简顶栏（2026-12-18 轻量化重构）：
   * 左侧标题 + 极简计数（仅待补释义 > 0 时给轻提示）；
   * 右侧仅留「复习 / 返回词库」+「+ 新建」+「⋯」菜单（含背诵遮罩切换、体检、补齐罗马音、导入、导出、管理标签）。
   */
  import Icon from '../Icon.svelte';
  import { MacButton, PopoverControl } from '../ui';
  import {
    backfillRomaji,
    lexicon,
    lexiconStats,
    setLexiconFilter,
    type LexiconMask,
  } from '../../lib/lexicon.svelte';
  import { closeReviewStage, openReviewStage } from '../../lib/lexiconReviewStore.svelte';

  let {
    view = $bindable('library'),
    mask = $bindable<LexiconMask>('off'),
    onNew = undefined,
    onHealth = undefined,
    onImport = undefined,
    onExport = undefined,
    onManageTags = undefined,
  }: {
    view?: 'library' | 'review';
    mask?: LexiconMask;
    onNew?: () => void;
    onHealth?: () => void;
    onImport?: () => void;
    onExport?: () => void;
    onManageTags?: () => void;
  } = $props();

  let moreOpen = $state(false);

  const stats = $derived(lexiconStats());
  const missingRomaji = $derived(
    lexicon.cards.filter((card) => !String(card.romaji ?? '').trim()).length,
  );
  const tagCount = $derived(
    new Set(lexicon.cards.flatMap((card) => (card.tags ?? []).map((tag) => String(tag).trim()).filter(Boolean))).size,
  );

  const maskOptions: { value: LexiconMask; label: string; title: string }[] = [
    { value: 'off', label: '正常', title: '不遮挡' },
    { value: 'meaning', label: '遮释义', title: '遮住释义，悬停或点击单卡揭晓' },
    { value: 'term', label: '遮日语', title: '遮住日语，练「看到中文想日语」' },
  ];

  function toggleReviewView() {
    if (view === 'review') {
      closeReviewStage();
      view = 'library';
    } else {
      view = 'review';
      void openReviewStage('due');
    }
  }

  function setMask(next: LexiconMask) {
    mask = next;
    moreOpen = false;
  }

  function run(action: (() => void) | undefined) {
    moreOpen = false;
    action?.();
  }
</script>

<header class="lex-head">
  <div class="titles">
    <div class="title-row">
      <h1>个人词库</h1>
      <span class="sub-meta">{stats.total} 条</span>
      {#if stats.missing_meaning > 0}
        <MacButton
          size="sm"
          variant="ghost"
          active={lexicon.filter === 'incomplete'}
          class="missing-tip"
          title="只看还没写中文释义的词条"
          onclick={() => setLexiconFilter(lexicon.filter === 'incomplete' ? 'all' : 'incomplete')}
        >
          待补释义 {stats.missing_meaning}
        </MacButton>
      {/if}
    </div>
  </div>

  <div class="head-actions">
    <MacButton
      size="sm"
      variant="secondary"
      title={view === 'review' ? '返回个人词库' : '沉浸式 SRS 复习'}
      data-lex-review-open
      onclick={toggleReviewView}
    >
      <Icon name={view === 'review' ? 'arrow-left' : 'book'} size={11} />
      {view === 'review' ? '返回词库' : '复习'}
    </MacButton>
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
          active={open || mask !== 'off'}
          ariaLabel="更多词库操作"
          ariaExpanded={open}
          title={mask !== 'off' ? `更多（当前遮罩：${mask === 'meaning' ? '遮释义' : '遮日语'}）` : '更多操作'}
          data-lex-more
          onclick={toggle}
        >
          <Icon name="more" size={14} />
        </MacButton>
      {/snippet}
      {#snippet children()}
        <div class="lex-menu" role="menu" aria-label="更多词库操作">
          <div class="lm-section-title">背诵遮罩</div>
          {#each maskOptions as option (option.value)}
            <button
              type="button"
              class="lm-item"
              class:on={mask === option.value}
              role="menuitemradio"
              aria-checked={mask === option.value}
              data-lex-mask-option={option.value}
              title={option.title}
              onclick={() => setMask(option.value)}
            >
              <Icon name={option.value === 'off' ? 'eye' : 'eye-off'} size={11} />
              <span class="lm-label">{option.label}</span>
              {#if mask === option.value}
                <span class="lm-check"><Icon name="check" size={11} /></span>
              {/if}
            </button>
          {/each}
          <div class="lm-sep" role="separator"></div>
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
            title={missingRomaji ? `${missingRomaji} 条还没有罗马音` : '所有词条都已有罗马音'}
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
  .title-row {
    display: flex;
    align-items: baseline;
    gap: var(--sp-2);
    flex-wrap: wrap;
  }
  .titles h1 {
    margin: 0;
    font-size: var(--fs-display);
    font-weight: 650;
    letter-spacing: -0.01em;
    color: var(--ink);
  }
  .sub-meta {
    font-size: var(--fs-label);
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
  .missing-tip {
    appearance: none;
    border: 0;
    padding: 1px var(--sp-2);
    border-radius: var(--rad-pill);
    background: var(--fill);
    color: var(--danger);
    font: inherit;
    font-size: var(--fs-label);
    font-weight: 500;
    cursor: default;
  }
  .missing-tip:hover {
    background: var(--hover);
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
  .lm-section-title {
    padding: 2px var(--sp-2);
    font-size: var(--fs-label);
    color: var(--ink-3);
    font-weight: 500;
  }
  .lm-sep {
    height: 1px;
    margin: var(--sp-1) var(--sp-1);
    background: var(--line-2);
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
  .lm-item.on {
    background: var(--accent-soft);
    color: var(--accent-text);
  }
  .lm-item:disabled {
    color: var(--ink-3);
    opacity: 0.6;
  }
  .lm-label {
    flex: none;
  }
  .lm-check {
    margin-left: auto;
    display: inline-flex;
    align-items: center;
    color: var(--accent-text);
  }
  .lm-sub {
    margin-left: auto;
    font-size: var(--fs-label);
    color: var(--ink-3);
    white-space: nowrap;
  }
</style>
