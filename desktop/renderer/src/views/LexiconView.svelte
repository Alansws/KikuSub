<script lang="ts">
  /**
   * 个人词库（一级独立页，2026-12-11）。
   *
   * 从「设置 → 第 5 页签」搬出来，是因为它从「错写对照表」回归成了**跨片词汇本**：
   * 看片时随手记，平时翻、查、背诵、导出。页面结构只剩四段，零说明书：
   *
   * 1. 页头：标题 + 四个统计胶囊（总计 / 本周 / 待补释义 / 来源）+ 常驻操作；
   * 2. 顶部内联速记条：[词条] → [罗马音] → [释义] + 添加（回车即存，焦点回填）；
   * 3. 查找条：搜索框 + 三个筛选胶囊 + 排序下拉 + 展示模式 / 背诵遮罩；
   * 4. 卡片网格（默认）/ 紧凑列表。
   *
   * 卡片主视觉只有三行：大字日语 + 等宽罗马音 + 释义（单击原地改）。
   * 例句降权为底角折叠附注——没有例句的词条不留空行。
   *
   * 状态与所有动作都在 `lib/lexicon.svelte.ts`（红线 11：不给 store / ReviewView
   * 加行数）；这里只负责渲染与焦点。
   */
  import { onMount, tick } from 'svelte';
  import Icon from '../components/Icon.svelte';
  import { MacButton, SegmentedControl, SelectControl, type SegmentOption } from '../components/ui';
  import { confirmSheet } from '../lib/confirmSheet.svelte';
  import {
    addQuickEntry,
    backfillRomaji,
    copyLexiconTerm,
    deleteLexiconCard,
    exportLexicon,
    fetchRomaji,
    isIncomplete,
    lexicon,
    lexiconStats,
    loadLexicon,
    localRomaji,
    lexiconSourceOptions,
    markRomajiTouched,
    nextIncompleteCard,
    openLexiconEdit,
    openLexiconImport,
    openLexiconNew,
    saveInlineMeaning,
    searchLexiconCards,
    setLexiconFilter,
    setLexiconSort,
    setLexiconSource,
    visibleLexiconCards,
    type LexiconMask,
    type LexiconSort,
    type LexiconViewMode,
  } from '../lib/lexicon.svelte';
  import type { LexiconCard } from '../lib/api';

  const filterOptions: SegmentOption[] = [
    { value: 'all', label: '全部', title: '不筛选' },
    { value: 'incomplete', label: '待补释义', title: '还没写中文释义的词条' },
    { value: 'recent', label: '最近 7 天', title: '这周新收录的' },
  ];
  const viewOptions: SegmentOption[] = [
    { value: 'grid', label: '卡片', title: '卡片网格：大字日语 + 罗马音 + 释义' },
    { value: 'list', label: '列表', title: '紧凑列表：高密度翻查' },
  ];
  const maskOptions: SegmentOption[] = [
    { value: 'off', label: '正常', title: '不遮挡' },
    { value: 'meaning', label: '遮中文', title: '遮住释义，悬停或点击单卡揭晓' },
    { value: 'term', label: '遮日语', title: '遮住日语，练「看到中文想日语」' },
  ];
  const sortOptions: { value: LexiconSort; label: string }[] = [
    { value: 'updated_desc', label: '最近更新' },
    { value: 'created_desc', label: '最近添加' },
    { value: 'romaji_asc', label: '罗马音 A–Z' },
    { value: 'missing_meaning_first', label: '待补释义优先' },
  ];

  let viewMode = $state<LexiconViewMode>('grid');
  let mask = $state<LexiconMask>('off');
  let exportMenu = $state(false);
  let searchTimer: ReturnType<typeof setTimeout> | null = null;

  let quickTerm = $state('');
  let quickRomaji = $state('');
  let quickMeaning = $state('');
  let quickRomajiTouched = $state(false);
  let quickBusy = $state(false);
  let quickTimer: ReturnType<typeof setTimeout> | null = null;
  let quickTermEl = $state<HTMLInputElement | null>(null);

  /** 背诵遮罩：当前临时揭晓的卡 / 展开例句的卡 / 原地编辑中的卡。 */
  let revealed = $state<Record<string, boolean>>({});
  let openExamples = $state<Record<string, boolean>>({});
  let inlineId = $state('');
  let inlineValue = $state('');
  let inlineEl = $state<HTMLInputElement | null>(null);

  const stats = $derived(lexiconStats());
  const rows = $derived(visibleLexiconCards());
  const sourceOptions = $derived(lexiconSourceOptions());
  const missingRomaji = $derived(
    lexicon.cards.filter((card) => !String(card.romaji ?? '').trim()).length,
  );

  onMount(() => {
    // 进页面永远静默刷新一次全量（`ready` 之前不渲染空态，避免闪一下）。
    void loadLexicon(true);
    return () => {
      if (searchTimer) clearTimeout(searchTimer);
      if (quickTimer) clearTimeout(quickTimer);
    };
  });

  function onSearch(value: string) {
    if (searchTimer) clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      searchTimer = null;
      void searchLexiconCards(value);
    }, 140);
  }

  /* ------------------------------------------------------------ 内联速记 */

  function onQuickTerm(value: string) {
    quickTerm = value;
    if (quickRomajiTouched) return;
    const local = localRomaji(value);
    if (local) {
      quickRomaji = local;
      return;
    }
    if (quickTimer) clearTimeout(quickTimer);
    const snapshot = value;
    quickTimer = setTimeout(async () => {
      quickTimer = null;
      if (quickRomajiTouched || quickTerm !== snapshot) return;
      const romaji = await fetchRomaji(snapshot);
      if (!quickRomajiTouched && quickTerm === snapshot) quickRomaji = romaji;
    }, 150);
  }

  function onQuickRomaji(value: string) {
    quickRomaji = value;
    quickRomajiTouched = true;
  }

  async function submitQuick() {
    if (!quickTerm.trim() || quickBusy) return;
    quickBusy = true;
    const ok = await addQuickEntry({
      term: quickTerm,
      romaji: quickRomaji,
      meaning: quickMeaning,
    });
    quickBusy = false;
    if (!ok) return;
    quickTerm = '';
    quickRomaji = '';
    quickMeaning = '';
    quickRomajiTouched = false;
    await tick();
    quickTermEl?.focus();
  }

  /* ------------------------------------------------------------ 卡片动作 */

  function reveal(card: LexiconCard) {
    revealed = { ...revealed, [card.id]: !revealed[card.id] };
  }

  function toggleExamples(card: LexiconCard) {
    openExamples = { ...openExamples, [card.id]: !openExamples[card.id] };
  }

  function exampleLine(card: LexiconCard): string {
    const first = card.examples?.[0];
    if (!first) return '';
    const source = String(first.source || '').trim();
    return source ? `例句 · ${source}` : '例句';
  }

  async function startInline(card: LexiconCard) {
    if (inlineId === card.id) return;
    inlineId = card.id;
    inlineValue = card.meaning ?? '';
    await tick();
    inlineEl?.focus();
    inlineEl?.select();
  }

  async function commitInline(card: LexiconCard, opts: { jump?: boolean } = {}) {
    if (inlineId !== card.id) return;
    const next = inlineValue.trim();
    const wasIncomplete = isIncomplete(card);
    inlineId = '';
    if (next !== String(card.meaning ?? '').trim()) await saveInlineMeaning(card, next);
    // 「待补释义」连打（W2-7）：刚补完一张，`Tab` / `↵` 直接跳到下一张还空着的卡。
    if (!opts.jump || !wasIncomplete || !next) return;
    const following = nextIncompleteCard(rows, card.id);
    if (following) await startInline(following);
  }

  function cancelInline() {
    inlineId = '';
  }

  async function removeCard(card: LexiconCard) {
    const ok = await confirmSheet({
      title: '删除词条？',
      message: `删除「${card.term}」？\n\n词库不属于任何一部片子的历史，删掉不能用 ⌘Z 找回。`,
      confirmLabel: '删除',
      destructive: true,
    });
    if (ok) await deleteLexiconCard(card.id);
  }

  async function runExport(format: 'json' | 'csv' | 'md') {
    exportMenu = false;
    await exportLexicon(format);
  }

  function maskClass(card: LexiconCard, field: 'term' | 'meaning'): boolean {
    if (mask === 'off') return false;
    if (revealed[card.id]) return false;
    return mask === field;
  }
</script>

<svelte:window onclick={() => (exportMenu = false)} />

<main class="lex-page" data-lex-page>
  <header class="lex-head">
    <div class="titles">
      <h1>个人词库</h1>
      <p class="lead">
        看片时随手记下的词与语块 · 纯本地，只留在这台机器上
      </p>
    </div>
    <div class="head-actions">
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
      <MacButton size="sm" title="批量粘贴导入" data-lex-import-open onclick={openLexiconImport}>
        <Icon name="tray" size={11} />
        导入
      </MacButton>
      <div class="menu-anchor" onclick={(e) => e.stopPropagation()}>
        <MacButton
          size="sm"
          ariaHaspopup="menu"
          ariaExpanded={exportMenu}
          data-lex-export
          title="导出为 JSON / CSV / Markdown"
          onclick={() => (exportMenu = !exportMenu)}
        >
          <Icon name="export" size={11} />
          导出
        </MacButton>
        {#if exportMenu}
          <div class="menu" role="menu">
            <button type="button" role="menuitem" onclick={() => void runExport('json')}>
              导出 JSON 词库
            </button>
            <button type="button" role="menuitem" onclick={() => void runExport('csv')}>
              CSV 表格（Excel / Numbers）
            </button>
            <button type="button" role="menuitem" onclick={() => void runExport('md')}>
              Markdown 表格（丢进 Obsidian）
            </button>
          </div>
        {/if}
      </div>
      <MacButton variant="primary" size="sm" title="新建一条词条" data-lex-new onclick={openLexiconNew}>
        <Icon name="plus" size={11} />
        新建
      </MacButton>
    </div>
  </header>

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

  <!-- 内联速记：回车即存，焦点回填，支持连续记 -->
  <section class="quick" aria-label="快速收录">
    <div class="quick-fields">
      <label class="qf qf-term">
        <span class="qf-label">日语词汇 / 语块</span>
        <input
          bind:this={quickTermEl}
          value={quickTerm}
          data-lex-quick-term
          placeholder="気持ちよくしてあげる"
          autocomplete="off"
          spellcheck="false"
          oninput={(e) => onQuickTerm(e.currentTarget.value)}
          onkeydown={(e) => {
            if (e.key === 'Enter' && !e.isComposing) void submitQuick();
          }}
        />
      </label>
      <label class="qf qf-romaji">
        <span class="qf-label">罗马音</span>
        <input
          value={quickRomaji}
          data-lex-quick-romaji
          placeholder="自动生成，可改"
          autocomplete="off"
          spellcheck="false"
          class="mono"
          oninput={(e) => onQuickRomaji(e.currentTarget.value)}
          onkeydown={(e) => {
            if (e.key === 'Enter' && !e.isComposing) void submitQuick();
          }}
        />
      </label>
      <label class="qf qf-meaning">
        <span class="qf-label">我的中文释义（选填）</span>
        <input
          value={quickMeaning}
          data-lex-quick-meaning
          placeholder="以后补也可以"
          autocomplete="off"
          oninput={(e) => (quickMeaning = e.currentTarget.value)}
          onkeydown={(e) => {
            if (e.key === 'Enter' && !e.isComposing) void submitQuick();
          }}
        />
      </label>
    </div>
    <MacButton
      variant="primary"
      size="md"
      title="添加（Enter）"
      data-lex-quick-add
      disabled={!quickTerm.trim() || quickBusy}
      onclick={() => void submitQuick()}
    >
      添加 ↵
    </MacButton>
  </section>

  <section class="controls" aria-label="查找与展示">
    <div class="search">
      <Icon name="search" size={12} />
      <input
        value={lexicon.query}
        placeholder="搜日语、罗马音、释义、备注、出处（空格与连字符不敏感）"
        autocomplete="off"
        spellcheck="false"
        oninput={(e) => onSearch(e.currentTarget.value)}
      />
      {#if lexicon.query}
        <button
          type="button"
          class="clear"
          title="清空搜索"
          aria-label="清空搜索"
          onclick={() => {
            void searchLexiconCards('');
          }}
        >
          <Icon name="close" size={10} />
        </button>
      {/if}
    </div>

    <SegmentedControl
      options={filterOptions}
      value={lexicon.filter}
      size="sm"
      ariaLabel="筛选"
      onchange={(value) => setLexiconFilter(value as never)}
    />

    <label class="sort">
      <span>排序</span>
      <!-- 2026-12：裸 `<select>` → `SelectControl`。 -->
      <SelectControl
        class="sort-select"
        selectClass="lex-sort"
        value={lexicon.sort}
        ariaLabel="排序方式"
        onchange={(e) => setLexiconSort(e.currentTarget.value as LexiconSort)}
      >
        {#each sortOptions as option (option.value)}
          <option value={option.value}>{option.label}</option>
        {/each}
      </SelectControl>
    </label>

    {#if sourceOptions.length > 1 || lexicon.source}
      <label class="sort">
        <span>来源</span>
        <!-- `data-lex-source` 由 SelectControl 透传到 `<select>`（脚本按它取值）。 -->
        <SelectControl
          class="sort-select"
          selectClass="lex-source"
          value={lexicon.source}
          ariaLabel="按来源影片筛选"
          data-lex-source
          onchange={(e) => setLexiconSource(e.currentTarget.value)}
        >
          <option value="">全部影片</option>
          {#each sourceOptions as option (option.source)}
            <option value={option.source}>{option.source}（{option.count}）</option>
          {/each}
        </SelectControl>
      </label>
    {/if}

    <div class="right-controls">
      <SegmentedControl
        options={viewOptions}
        value={viewMode}
        size="sm"
        ariaLabel="展示模式"
        onchange={(value) => (viewMode = value as LexiconViewMode)}
      />
      <SegmentedControl
        options={maskOptions}
        value={mask}
        size="sm"
        ariaLabel="背诵遮罩"
        onchange={(value) => (mask = value as LexiconMask)}
      />
    </div>
  </section>

  <div class="list-scroll">
    {#if !lexicon.ready}
      <div class="lex-empty">正在读取词库…</div>
    {:else if !rows.length}
      <div class="lex-empty">
        {#if lexicon.query}
          没有匹配「{lexicon.query}」的词条。
        {:else if lexicon.filter === 'incomplete'}
          所有词条都写好释义了。
        {:else if lexicon.filter === 'recent'}
          这周还没收录新词。回到核对台听到不认识的词，右键就能收进来。
        {:else}
          词库还是空的。上面填一个词按 Enter 就能记下来；在核对台里也可以右键「收入个人词库」。
        {/if}
      </div>
    {:else if viewMode === 'grid'}
      <div class="grid">
        {#each rows as card (card.id)}
          <article class="card" class:is-masked={mask !== 'off'} data-lex-card={card.id}>
            <div class="card-head">
              <h2
                class="term"
                class:masked={maskClass(card, 'term')}
                title={maskClass(card, 'term') ? '点击揭晓' : card.term}
                onclick={() => maskClass(card, 'term') && reveal(card)}
              >
                {maskClass(card, 'term') ? '•••••' : card.term}
              </h2>
              <div class="card-acts">
                <button
                  type="button"
                  class="mini"
                  title="编辑词条"
                  aria-label="编辑词条"
                  onclick={() => openLexiconEdit(card)}
                >
                  <Icon name="pencil" size={11} />
                </button>
                <button
                  type="button"
                  class="mini"
                  title="复制词条"
                  aria-label="复制词条"
                  onclick={() => void copyLexiconTerm(card)}
                >
                  <Icon name="copy" size={11} />
                </button>
                <button
                  type="button"
                  class="mini danger"
                  title="删除词条"
                  aria-label="删除词条"
                  onclick={() => void removeCard(card)}
                >
                  <Icon name="trash" size={11} />
                </button>
              </div>
            </div>

            <span class="romaji mono" class:is-empty={!card.romaji?.trim()}>
              {card.romaji?.trim() || '—'}
            </span>

            {#if inlineId === card.id}
              <input
                bind:this={inlineEl}
                class="inline-edit"
                data-lex-inline
                bind:value={inlineValue}
                placeholder="写一句自己的中文释义"
                onkeydown={(e) => {
                  if (e.key === 'Enter' && !e.isComposing) void commitInline(card, { jump: true });
                  if (e.key === 'Tab') {
                    e.preventDefault();
                    void commitInline(card, { jump: true });
                  }
                  if (e.key === 'Escape') cancelInline();
                }}
                onblur={() => void commitInline(card)}
              />
            {:else if maskClass(card, 'meaning')}
              <button type="button" class="meaning masked" onclick={() => reveal(card)}>
                遮罩中 · 点击揭晓
              </button>
            {:else}
              <button
                type="button"
                class="meaning"
                class:is-empty={!card.meaning?.trim()}
                title="单击原地修改释义"
                onclick={() => void startInline(card)}
              >
                {card.meaning?.trim() || '点击补充释义…'}
              </button>
            {/if}

            <div class="card-foot">
              {#if card.examples?.[0]?.source?.trim()}
                <span class="source-cap" title={card.examples[0].source}>
                  {card.examples[0].source}
                </span>
              {/if}
              {#if exampleLine(card) || card.note}
                <button
                  type="button"
                  class="fold"
                  aria-expanded={!!openExamples[card.id]}
                  onclick={() => toggleExamples(card)}
                >
                  <Icon name={openExamples[card.id] ? 'chevron-down' : 'chevron-right'} size={9} />
                  {openExamples[card.id]
                    ? '收起'
                    : exampleLine(card)
                      ? '例句'
                      : '备注'}
                </button>
              {/if}
            </div>
            {#if openExamples[card.id] && (exampleLine(card) || card.note)}
              <div class="example">
                {#if card.examples?.[0]?.jp}
                  <p class="ex-jp">{card.examples[0].jp}</p>
                {/if}
                {#if card.examples?.[0]?.zh}
                  <p class="ex-zh">{card.examples[0].zh}</p>
                {/if}
                {#if card.note}
                  <p class="ex-note">{card.note}</p>
                {/if}
              </div>
            {/if}
          </article>
        {/each}
      </div>
    {:else}
      <div class="rows">
        {#each rows as card (card.id)}
          <div class="row" data-lex-row={card.id}>
            <div class="r-term" class:masked={maskClass(card, 'term')}>
              {maskClass(card, 'term') ? '•••••' : card.term}
            </div>
            <div class="r-romaji mono">{card.romaji?.trim() || '—'}</div>
            {#if inlineId === card.id}
              <input
                bind:this={inlineEl}
                class="inline-edit row-inline"
                data-lex-inline
                bind:value={inlineValue}
                onkeydown={(e) => {
                  if (e.key === 'Enter' && !e.isComposing) void commitInline(card, { jump: true });
                  if (e.key === 'Tab') {
                    e.preventDefault();
                    void commitInline(card, { jump: true });
                  }
                  if (e.key === 'Escape') cancelInline();
                }}
                onblur={() => void commitInline(card)}
              />
            {:else}
              <button
                type="button"
                class="r-meaning"
                class:is-empty={!card.meaning?.trim()}
                onclick={() => void startInline(card)}
              >
                {maskClass(card, 'meaning')
                  ? '遮罩中'
                  : card.meaning?.trim() || '点击补充释义…'}
              </button>
            {/if}
            <span class="r-source">{card.examples?.[0]?.source || ''}</span>
            <div class="card-acts">
              <button
                type="button"
                class="mini"
                title="编辑词条"
                aria-label="编辑词条"
                onclick={() => openLexiconEdit(card)}
              >
                <Icon name="pencil" size={11} />
              </button>
              <button
                type="button"
                class="mini danger"
                title="删除词条"
                aria-label="删除词条"
                onclick={() => void removeCard(card)}
              >
                <Icon name="trash" size={11} />
              </button>
            </div>
          </div>
        {/each}
      </div>
    {/if}
  </div>
</main>

<style>
  .lex-page {
    flex: 1;
    min-height: 0;
    height: 100%;
    display: flex;
    flex-direction: column;
    gap: var(--sp-3);
    padding: var(--sp-4) var(--sp-5) var(--sp-3);
    background: var(--canvas);
    overflow: hidden;
  }

  /* ---------------- 页头 ---------------- */
  .lex-head {
    display: flex;
    align-items: flex-end;
    justify-content: space-between;
    gap: var(--sp-4);
    flex-wrap: wrap;
  }
  .titles h1 {
    margin: 0;
    font-size: 20px;
    font-weight: 650;
    letter-spacing: -0.01em;
    color: var(--ink);
  }
  .lead {
    margin: 3px 0 0;
    font-size: 11.5px;
    color: var(--ink-3);
  }
  .head-actions {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-2);
    flex: 0 0 auto;
  }
  /* 按钮里的文字不许被 flex 压缩（否则「补齐罗马音（2）」会被挤成只剩图标） */
  .head-actions :global(.ui-btn) {
    flex: 0 0 auto;
    white-space: nowrap;
  }
  .titles {
    flex: 1 1 auto;
    min-width: 240px;
  }
  .menu-anchor {
    position: relative;
  }
  .menu {
    position: absolute;
    top: calc(100% + 4px);
    right: 0;
    z-index: 10;
    min-width: 220px;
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
    background: transparent;
    font: inherit;
    font-size: 12.5px;
    text-align: left;
    padding: 7px 10px;
    border-radius: 7px;
    color: var(--ink-2);
    cursor: default;
  }
  .menu button:hover {
    background: var(--fill);
    color: var(--ink);
  }

  /* ---------------- 统计条 ---------------- */
  .stats {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    font-size: 11.5px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
  .stat b {
    font-family: var(--font-mono);
    font-weight: 600;
    color: var(--ink-2);
  }
  .stat.tone-accent b,
  .stat.tone-accent {
    color: var(--accent-text);
  }
  .stat.tone-warn b {
    color: var(--warn);
  }
  .stat-btn {
    appearance: none;
    border: 0;
    background: transparent;
    font: inherit;
    padding: 0;
    cursor: default;
    color: inherit;
  }
  .stat-btn:hover {
    color: var(--ink);
  }
  .dot {
    width: 3px;
    height: 3px;
    border-radius: 50%;
    background: var(--line-2);
  }

  /* ---------------- 内联速记 ---------------- */
  .quick {
    display: flex;
    align-items: stretch;
    gap: var(--sp-2);
    padding: var(--sp-2);
    border: 0.5px solid var(--line);
    border-radius: var(--rad-card);
    background: var(--raise);
    box-shadow: var(--shadow-card);
  }
  .quick-fields {
    flex: 1;
    min-width: 0;
    display: grid;
    grid-template-columns: minmax(0, 1.2fr) minmax(0, 0.9fr) minmax(0, 1.4fr);
    gap: var(--sp-2);
  }
  .qf {
    display: flex;
    flex-direction: column;
    gap: 2px;
    min-width: 0;
    padding: 5px 9px;
    border-radius: var(--rad-control);
    background: var(--input-bg);
    border: 1px solid var(--well-line);
    box-shadow: var(--input-shadow);
    transition:
      background var(--dur) var(--ease),
      border-color var(--dur) var(--ease),
      box-shadow var(--dur) var(--ease);
  }
  .qf:hover {
    background: var(--input-bg-hover);
  }
  .qf:focus-within {
    background: var(--input-bg-focus);
    border-color: var(--accent-ui);
    box-shadow: 0 0 0 3px var(--accent-soft);
  }
  .qf-label {
    font-size: 10px;
    letter-spacing: 0.02em;
    color: var(--ink-3);
  }
  .qf input {
    appearance: none;
    border: 0;
    background: transparent;
    outline: none;
    font: inherit;
    font-size: 13px;
    color: var(--ink);
    padding: 1px 0;
    min-width: 0;
  }
  .qf-term input {
    font-family: var(--font-cue);
    font-size: 14.5px;
  }
  .mono {
    font-family: var(--font-mono);
  }

  /* ---------------- 查找条 ---------------- */
  .controls {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    flex-wrap: wrap;
  }
  .search {
    position: relative;
    flex: 1 1 260px;
    min-width: 220px;
    display: flex;
    align-items: center;
    gap: 6px;
    height: 28px;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-control);
    background: var(--input-bg);
    border: 1px solid var(--well-line);
    box-shadow: var(--input-shadow);
    color: var(--ink-3);
    transition:
      background var(--dur) var(--ease),
      border-color var(--dur) var(--ease),
      box-shadow var(--dur) var(--ease);
  }
  .search:hover {
    background: var(--input-bg-hover);
  }
  .search:focus-within {
    background: var(--input-bg-focus);
    border-color: var(--accent-ui);
    box-shadow: 0 0 0 3px var(--accent-soft);
  }
  .search input {
    flex: 1;
    min-width: 0;
    appearance: none;
    border: 0;
    background: transparent;
    outline: none;
    font: inherit;
    font-size: 12px;
    color: var(--ink);
  }
  .search .clear {
    appearance: none;
    border: 0;
    background: transparent;
    padding: 2px;
    display: grid;
    place-items: center;
    color: var(--ink-3);
    border-radius: 50%;
  }
  .search .clear:hover {
    color: var(--ink);
    background: var(--fill);
  }
  .sort {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    font-size: 11px;
    color: var(--ink-3);
  }
  /* 皮肤由 SelectControl 提供；只把字号收到 11.5px 跟列表头一致。 */
  .sort :global(.lex-sort),
  .sort :global(.lex-source) {
    height: 26px;
    font-size: 11.5px;
    color: var(--ink-2);
  }
  .right-controls {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-2);
    margin-left: auto;
  }

  /* ---------------- 列表 ---------------- */
  .list-scroll {
    flex: 1;
    min-height: 0;
    overflow-y: auto;
    padding-right: 2px;
  }
  .grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(300px, 1fr));
    gap: var(--sp-3);
    padding-bottom: var(--sp-4);
  }
  .card {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    padding: var(--sp-3) 14px var(--sp-3);
    border: 0.5px solid var(--line);
    border-radius: var(--rad-card);
    background: var(--surface);
    box-shadow: var(--shadow-card);
    transition:
      transform var(--dur) var(--ease),
      box-shadow var(--dur) var(--ease);
  }
  .card:hover {
    transform: translateY(-1px);
    box-shadow: var(--shadow-pop);
  }
  .card-head {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: var(--sp-2);
  }
  .term {
    margin: 0;
    font-family: var(--font-cue);
    font-size: 22px;
    font-weight: 600;
    line-height: 1.3;
    letter-spacing: 0.01em;
    color: var(--ink);
    word-break: break-word;
    min-width: 0;
  }
  .term.masked {
    letter-spacing: 0.12em;
    color: var(--ink-3);
    cursor: pointer;
  }
  .card-acts {
    display: inline-flex;
    align-items: center;
    gap: 1px;
    opacity: 0;
    transition: opacity var(--dur) var(--ease);
  }
  .card:hover .card-acts,
  .card:focus-within .card-acts,
  .row:hover .card-acts {
    opacity: 1;
  }
  .mini {
    appearance: none;
    border: 0;
    background: transparent;
    width: 22px;
    height: 22px;
    border-radius: 5px;
    display: grid;
    place-items: center;
    color: var(--ink-3);
    cursor: default;
  }
  .mini:hover {
    background: var(--fill);
    color: var(--ink);
  }
  .mini.danger:hover {
    color: var(--danger);
    background: var(--danger-soft);
  }
  .romaji {
    align-self: flex-start;
    display: inline-flex;
    align-items: center;
    max-width: 100%;
    padding: 1px var(--sp-2);
    border-radius: var(--rad-pill);
    background: color-mix(in srgb, var(--accent-soft) 60%, transparent);
    color: var(--accent-text);
    font-size: 11px;
    line-height: 18px;
    letter-spacing: 0.01em;
    word-break: break-word;
  }
  .romaji.is-empty {
    color: var(--ink-3);
    background: var(--fill);
  }
  .meaning,
  .r-meaning {
    appearance: none;
    border: 1px solid transparent;
    background: transparent;
    font: inherit;
    font-size: 13px;
    line-height: 1.5;
    text-align: left;
    color: var(--ink);
    padding: 6px 9px;
    border-radius: var(--rad-control);
    cursor: text;
    word-break: break-word;
    transition:
      background var(--dur) var(--ease),
      border-color var(--dur) var(--ease);
  }
  .meaning:hover,
  .r-meaning:hover {
    background: var(--input-bg);
    border-color: var(--well-line);
    box-shadow: var(--input-shadow);
  }
  .meaning.is-empty,
  .r-meaning.is-empty {
    color: var(--ink-3);
    font-style: normal;
  }
  .meaning.masked {
    cursor: pointer;
    letter-spacing: 0.04em;
  }
  .card-foot {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
    margin-top: auto;
    padding-top: var(--sp-1);
  }
  .source-cap {
    display: inline-flex;
    align-items: center;
    max-width: 70%;
    padding: 0 7px;
    border-radius: var(--rad-pill);
    background: var(--fill);
    color: var(--ink-3);
    font-size: 10px;
    line-height: 17px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .inline-edit {
    appearance: none;
    width: 100%;
    margin-top: var(--sp-1);
    padding: var(--sp-1) 7px;
    border-radius: var(--rad-control);
    border: 1px solid var(--well-line);
    background: var(--input-bg);
    box-shadow: var(--input-shadow);
    font: inherit;
    font-size: 12.5px;
    color: var(--ink);
    outline: none;
    transition:
      background var(--dur) var(--ease),
      border-color var(--dur) var(--ease),
      box-shadow var(--dur) var(--ease);
  }
  .inline-edit:hover {
    background: var(--input-bg-hover);
  }
  .inline-edit:focus {
    background: var(--input-bg-focus);
    border-color: var(--accent-ui);
    box-shadow: 0 0 0 3px var(--accent-soft);
  }
  .fold {
    appearance: none;
    flex: 0 0 auto;
    margin-left: auto;
    display: inline-flex;
    align-items: center;
    gap: 3px;
    border: 0;
    background: transparent;
    padding: 0;
    font: inherit;
    font-size: 10.5px;
    color: var(--ink-3);
    cursor: default;
  }
  .fold:hover {
    color: var(--ink-2);
  }
  .example {
    margin-top: var(--sp-1);
    padding: 7px 9px;
    border-radius: 7px;
    background: var(--well);
  }
  .example p {
    margin: 0;
    font-size: 11.5px;
    line-height: 1.55;
  }
  .ex-jp {
    color: var(--ink-2);
  }
  .ex-zh {
    color: var(--ink-3);
  }
  .ex-note {
    margin-top: 3px !important;
    color: var(--ink-3);
    font-size: 11px !important;
  }

  .rows {
    display: flex;
    flex-direction: column;
    gap: 1px;
    padding-bottom: var(--sp-4);
  }
  .row {
    display: grid;
    grid-template-columns: minmax(140px, 1.1fr) minmax(120px, 0.9fr) minmax(0, 2fr) 96px auto;
    align-items: center;
    gap: var(--sp-3);
    min-height: 34px;
    padding: 3px 10px;
    border-radius: 7px;
    border-bottom: 0.5px solid var(--line-2);
  }
  .row:hover {
    background: var(--fill);
  }
  .r-term {
    font-family: var(--font-cue);
    font-size: 14.5px;
    color: var(--ink);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .r-term.masked {
    letter-spacing: 0.12em;
    color: var(--ink-3);
  }
  .r-romaji {
    font-size: 11.5px;
    color: var(--ink-3);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .row .r-meaning {
    padding: 2px 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .r-source {
    font-size: 10.5px;
    color: var(--ink-3);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    text-align: right;
  }
  .row-inline {
    margin-top: 0;
  }

  .lex-empty {
    margin-top: var(--sp-12);
    text-align: center;
    font-size: 12.5px;
    line-height: 1.7;
    color: var(--ink-3);
  }

  /* 窄屏：速记条三列改两列、列表藏出处 */
  @media (max-width: 1180px) {
    .quick-fields {
      grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
    }
    .qf-meaning {
      grid-column: span 2;
    }
    .row {
      grid-template-columns: minmax(120px, 1fr) minmax(100px, 0.9fr) minmax(0, 1.6fr) auto;
    }
    .r-source {
      display: none;
    }
  }
</style>
