<script lang="ts">
  /**
   * 风格校准库（一级独立页，2026-12-11）。
   *
   * 它解决的是「让 AI 越翻越像我要的味道」：把核对台里「AI 初译 vs 我的终稿」的
   * 对比沉淀成可检索的样本，再按当前批次动态注入翻译提示词。页面结构：
   *
   * 1. 页头：风格分组胶囊 + 复利指标（样本 / 黄金置顶 / 近 5 片平均初译通过率）；
   * 2. 顶部三列快速录入：日语原文 ｜ AI 不理想示范（选填）｜ 我的理想译文 + 置顶；
   * 3. 三列对比清单：左原文、中「✕ 避免」、右「✓ 理想」（带一句纠偏备注与词锚）；
   * 4. 「高频词译法偏好」折叠卡片：`我慢汁 → 前列腺液（不用：先走汁）`。
   *
   * 状态与所有动作在 `lib/styleMemory.svelte.ts`（红线 11：不给 store 加行数）。
   */
  import { onMount } from 'svelte';
  import Icon from '../components/Icon.svelte';
  import { MacButton, ModalSheet, SegmentedControl } from '../components/ui';
  import { confirmSheet } from '../lib/confirmSheet.svelte';
  import {
    activeExamples,
    activeTermPrefs,
    closeStyleImport,
    createStyleProfile,
    deleteStyleEntry,
    exportStyleMemory,
    importStyleTriplets,
    loadStyleMemory,
    openStyleDistill,
    openStyleHarvest,
    openStyleImport,
    removeStyleProfile,
    removeStyleTermPref,
    saveStyleTermPref,
    setActiveStyleProfile,
    styleMemory,
    submitStyleQuick,
    toggleStylePinned,
  } from '../lib/styleMemory.svelte';
  import { app } from '../lib/store.svelte';
  import type { StyleExample } from '../lib/api';

  let exportMenu = $state(false);
  let newProfileOpen = $state(false);
  let newProfileName = $state('');
  let newProfileEl = $state<HTMLInputElement | null>(null);
  let termsOpen = $state(false);
  let termJp = $state('');
  let termPrefer = $state('');
  let termAvoid = $state('');

  const examples = $derived(activeExamples());
  const prefs = $derived(activeTermPrefs());
  const profiles = $derived(styleMemory.profiles);
  const stats = $derived(styleMemory.stats);
  const passPercent = $derived(Math.round(stats.avg_pass_rate * 100));
  const profileOptions = $derived(
    profiles.map((row) => ({ value: row.id, label: row.name, title: row.description || row.name })),
  );

  onMount(() => {
    void loadStyleMemory(true);
  });

  function pinLabel(row: StyleExample): string {
    return row.pinned ? '取消黄金置顶' : '置顶为黄金示范（每批固定带入）';
  }

  async function toggleProfileMenu() {
    newProfileOpen = true;
    newProfileName = '';
    await Promise.resolve();
    newProfileEl?.focus();
  }

  async function commitProfile() {
    const ok = await createStyleProfile(newProfileName);
    if (ok) newProfileOpen = false;
  }

  async function confirmDeleteProfile() {
    if (styleMemory.active === 'default') return;
    const ok = await confirmSheet({
      title: '删除这个风格分组？',
      message: '分组里的样本不会删除，会归到「通用默认」。',
      confirmLabel: '删除分组',
      destructive: true,
    });
    if (ok) await removeStyleProfile(styleMemory.active);
  }

  async function removeExample(row: StyleExample) {
    const ok = await confirmSheet({
      title: '删除这条对比样本？',
      message: `「${row.jp}」\n\n删除后不再参与动态召回。`,
      confirmLabel: '删除',
      destructive: true,
    });
    if (ok) await deleteStyleEntry(row.id);
  }

  async function submitTermPref() {
    const ok = await saveStyleTermPref({ jp: termJp, prefer: termPrefer, avoid: termAvoid });
    if (ok) {
      termJp = '';
      termPrefer = '';
      termAvoid = '';
    }
  }
</script>

<svelte:window onclick={() => (exportMenu = false)} />

<main class="sty-page" data-sty-page>
  <header class="sty-head">
    <div class="titles">
      <h1>风格校准库</h1>
      <p class="lead">把你精修过的译文变成对比范本 · 翻译时会按「✓ 理想」对齐</p>
    </div>
    <div class="head-actions">
      {#if app.cues.length}
        <MacButton size="sm" data-sty-harvest title="从当前影片收割 AI 初译与终稿的差异句" onclick={() => void openStyleHarvest()}>
          <Icon name="sparkle" size={11} />
          从本片收割
        </MacButton>
      {/if}
      <MacButton size="sm" data-sty-import title="批量粘贴三列文本" onclick={openStyleImport}>
        <Icon name="tray" size={11} />
        粘贴导入
      </MacButton>
      <MacButton
        size="sm"
        data-sty-distill
        title="把样本打包成蒸馏提示词，交给更强的模型升级翻译 V2"
        onclick={() => void openStyleDistill()}
      >
        <Icon name="sparkle" size={11} />
        提炼风格规则
      </MacButton>
      <div class="menu-anchor" onclick={(e) => e.stopPropagation()}>
        <MacButton
          size="sm"
          data-sty-export
          ariaHaspopup="menu"
          ariaExpanded={exportMenu}
          title="导出为 JSON / TSV / Markdown"
          onclick={() => (exportMenu = !exportMenu)}
        >
          <Icon name="export" size={11} />
          导出
        </MacButton>
        {#if exportMenu}
          <div class="menu" role="menu">
            <button type="button" role="menuitem" onclick={() => void exportStyleMemory('json')}>JSON 备份</button>
            <button type="button" role="menuitem" onclick={() => void exportStyleMemory('tsv')}>TSV 表格</button>
            <button type="button" role="menuitem" onclick={() => void exportStyleMemory('md')}>Markdown 表格</button>
          </div>
        {/if}
      </div>
    </div>
  </header>

  <div class="profile-bar">
    <SegmentedControl
      options={profileOptions}
      value={styleMemory.active}
      size="sm"
      ariaLabel="风格分组"
      onchange={(value) => setActiveStyleProfile(value)}
    />
    {#if newProfileOpen}
      <input
        bind:this={newProfileEl}
        class="profile-new"
        bind:value={newProfileName}
        placeholder="新分组名（如：成人互动）"
        onkeydown={(e) => {
          if (e.key === 'Enter' && !e.isComposing) void commitProfile();
          if (e.key === 'Escape') newProfileOpen = false;
        }}
        onblur={() => void commitProfile()}
      />
    {:else}
      <button type="button" class="profile-add" title="新建风格分组（防成人 / 动漫 / 纪录片串味）" onclick={() => void toggleProfileMenu()}>
        + 新建分组
      </button>
    {/if}
    {#if styleMemory.active !== 'default'}
      <button type="button" class="profile-del" title="删除当前分组（样本归到通用默认）" onclick={() => void confirmDeleteProfile()}>
        删除分组
      </button>
    {/if}

    <div class="stats">
      <span class="stat"><b>{stats.examples}</b> 条对比样本</span>
      <span class="dot"></span>
      <span class="stat"><b>{stats.pinned}</b> 黄金置顶</span>
      <span class="dot"></span>
      <span class="stat" class:tone-accent={stats.films > 0}>
        近 5 片平均初译通过率 <b>{passPercent}%</b>
      </span>
      {#if stats.term_prefs}
        <span class="dot"></span>
        <span class="stat"><b>{stats.term_prefs}</b> 条词偏好</span>
      {/if}
    </div>
  </div>

  <section class="quick" aria-label="快速录入">
    <div class="quick-fields">
      <label class="qf">
        <span class="qf-label">日语原文</span>
        <input bind:value={styleMemory.quick.jp} data-sty-quick-jp placeholder="焦らされて怒ってるでしょ" autocomplete="off" spellcheck="false" />
      </label>
      <label class="qf">
        <span class="qf-label">AI 不理想示范（选填）</span>
        <input bind:value={styleMemory.quick.bad_zh} class="bad" placeholder="被吊着胃口不爽了吧" autocomplete="off" />
      </label>
      <label class="qf">
        <span class="qf-label">我的理想译文</span>
        <input bind:value={styleMemory.quick.good_zh} placeholder="被我们这样挑逗，受不了吧" autocomplete="off" />
      </label>
    </div>
    <button
      type="button"
      class="pin-toggle"
      class:on={styleMemory.quick.pinned}
      title={styleMemory.quick.pinned ? '已置顶为黄金示范' : '置顶为黄金示范'}
      aria-pressed={styleMemory.quick.pinned}
      onclick={() => (styleMemory.quick.pinned = !styleMemory.quick.pinned)}
    >
      <Icon name="star" size={12} />
    </button>
    <MacButton
      variant="primary"
      size="md"
      data-sty-quick-add
      disabled={!styleMemory.quick.jp.trim() || !styleMemory.quick.good_zh.trim() || styleMemory.saving}
      title="加入库（同内容不会重复）"
      onclick={() => void submitStyleQuick()}
    >
      加入库
    </MacButton>
  </section>

  <div class="list-scroll">
    {#if !styleMemory.loaded}
      <div class="lex-empty">正在读取风格库…</div>
    {:else if !examples.length}
      <div class="lex-empty">
        还没有对比样本。最省力的入口是「从本片收割」：先应用一版 AI 译文，在核对台把不满意的句子改到满意，
        再来这里一键收下。
      </div>
    {:else}
      <div class="rows">
        <div class="row-head">
          <span>日语原文</span>
          <span>✕ AI 不理想示范</span>
          <span>✓ 我的理想译文</span>
          <span></span>
        </div>
        {#each examples as row (row.id)}
          <div class="row" class:pinned={row.pinned} data-sty-row={row.id}>
            <div class="cell jp">
              {row.jp}
              {#if row.terms?.length}
                <span class="terms">{row.terms.join(' · ')}</span>
              {/if}
            </div>
            <div class="cell bad">{row.bad_zh || '—'}</div>
            <div class="cell good">
              {row.good_zh}
              {#if row.reason}<span class="reason">{row.reason}</span>{/if}
            </div>
            <div class="acts">
              <button
                type="button"
                class="mini"
                class:on={row.pinned}
                title={pinLabel(row)}
                aria-label={pinLabel(row)}
                onclick={() => void toggleStylePinned(row)}
              >
                <Icon name="star" size={11} />
              </button>
              <button
                type="button"
                class="mini danger"
                title="删除这条样本"
                aria-label="删除这条样本"
                onclick={() => void removeExample(row)}
              >
                <Icon name="trash" size={11} />
              </button>
            </div>
          </div>
        {/each}
      </div>
    {/if}

    <section class="prefs">
      <button
        type="button"
        class="prefs-toggle"
        aria-expanded={termsOpen}
        data-sty-prefs-toggle
        onclick={() => (termsOpen = !termsOpen)}
      >
        <Icon name={termsOpen ? 'chevron-down' : 'chevron-right'} size={10} />
        高频词译法偏好
        <span class="prefs-count">{prefs.length}</span>
      </button>
      {#if termsOpen}
        <div class="prefs-body">
          {#each prefs as row (row.id)}
            <div class="pref-row">
              <span class="pref-jp">{row.jp}</span>
              <span class="pref-arrow">→</span>
              <span class="pref-prefer">{row.prefer}</span>
              {#if row.avoid?.length}
                <span class="pref-avoid">不用：{row.avoid.join(' / ')}</span>
              {/if}
              <button type="button" class="mini danger" title="删除这条词偏好" onclick={() => void removeStyleTermPref(row.id)}>
                <Icon name="close" size={10} />
              </button>
            </div>
          {/each}
          <div class="pref-add">
            <input bind:value={termJp} placeholder="日语词（我慢汁）" onkeydown={(e) => e.key === 'Enter' && !e.isComposing && void submitTermPref()} />
            <span class="pref-arrow">→</span>
            <input bind:value={termPrefer} placeholder="我要的译法（前列腺液）" onkeydown={(e) => e.key === 'Enter' && !e.isComposing && void submitTermPref()} />
            <input bind:value={termAvoid} placeholder="不要的译法（先走汁，逗号分隔）" onkeydown={(e) => e.key === 'Enter' && !e.isComposing && void submitTermPref()} />
            <MacButton size="sm" disabled={!termJp.trim() || !termPrefer.trim()} onclick={() => void submitTermPref()}>
              添加
            </MacButton>
          </div>
        </div>
      {/if}
    </section>
  </div>
</main>

<ModalSheet
  bind:open={styleMemory.importOpen}
  title="批量导入风格样本"
  subtitle="每行一条：原文；AI 初译；我的理想译文（分号 / Tab / 竖线都认，两列表示没有 AI 初译）"
  width={760}
  onclose={closeStyleImport}
>
  <div class="import">
    <textarea
      class="import-box mono"
      rows="9"
      bind:value={styleMemory.importText}
      data-sty-import-box
      placeholder={'我慢汁出ちゃってるなの？；先走汁都流出来啦？；前列腺液都流出来了？\n焦らされて怒ってるでしょ；被吊着胃口不爽了吧；被我们这样挑逗，受不了吧'}
    ></textarea>
    <div class="import-foot">
      <span class="import-hint">导入到当前分组「{profiles.find((row) => row.id === styleMemory.active)?.name ?? ''}」· 重复内容会自动跳过</span>
      <MacButton size="sm" variant="ghost" onclick={closeStyleImport}>取消</MacButton>
      <MacButton
        size="sm"
        variant="primary"
        disabled={!styleMemory.importText.trim() || styleMemory.importing}
        onclick={() => void importStyleTriplets()}
      >
        {styleMemory.importing ? '导入中…' : '导入'}
      </MacButton>
    </div>
  </div>
</ModalSheet>

<style>
  .sty-page {
    flex: 1;
    min-height: 0;
    height: 100%;
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    padding: var(--sp-4) var(--sp-5) var(--sp-3);
    background: var(--canvas);
    overflow: hidden;
  }
  .sty-head {
    display: flex;
    align-items: flex-end;
    justify-content: space-between;
    gap: var(--sp-4);
    flex-wrap: wrap;
  }
  .titles {
    flex: 1 1 auto;
    min-width: 240px;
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
  .head-actions :global(.ui-btn) {
    flex: 0 0 auto;
    white-space: nowrap;
  }
  .menu-anchor {
    position: relative;
  }
  .menu {
    position: absolute;
    top: calc(100% + 4px);
    right: 0;
    z-index: 10;
    min-width: 170px;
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
    font-size: 12px;
    text-align: left;
    padding: 6px 9px;
    border-radius: 6px;
    color: var(--ink-2);
    cursor: default;
  }
  .menu button:hover {
    background: var(--fill);
    color: var(--ink);
  }

  .profile-bar {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    flex-wrap: wrap;
  }
  .profile-add,
  .profile-del {
    appearance: none;
    border: 0;
    background: transparent;
    font: inherit;
    font-size: 11px;
    color: var(--ink-3);
    padding: 2px var(--sp-1);
    cursor: default;
  }
  .profile-add:hover,
  .profile-del:hover {
    color: var(--ink);
  }
  .profile-del {
    color: var(--danger);
    opacity: 0.8;
  }
  .profile-new {
    width: 170px;
    height: 24px;
    padding: 0 var(--sp-2);
    border-radius: 6px;
    border: 0.5px solid var(--accent-ring);
    background: var(--well);
    font: inherit;
    font-size: 11.5px;
    color: var(--ink);
    outline: none;
  }
  .stats {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-2);
    margin-left: auto;
    font-size: 11px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
  .stat b {
    font-family: var(--font-mono);
    font-weight: 600;
    color: var(--ink-2);
  }
  .stat.tone-accent b {
    color: var(--accent-text);
  }
  .dot {
    width: 3px;
    height: 3px;
    border-radius: 50%;
    background: var(--line-2);
  }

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
    grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) minmax(0, 1fr);
    gap: var(--sp-2);
  }
  .qf {
    display: flex;
    flex-direction: column;
    gap: 2px;
    min-width: 0;
    padding: 5px 9px;
    border-radius: 8px;
    background: var(--well);
    border: 0.5px solid transparent;
  }
  .qf:focus-within {
    border-color: var(--accent-ring);
  }
  .qf-label {
    font-size: 10px;
    color: var(--ink-3);
  }
  .qf input {
    appearance: none;
    border: 0;
    background: transparent;
    outline: none;
    font: inherit;
    font-size: 12.5px;
    color: var(--ink);
    padding: 1px 0;
    min-width: 0;
  }
  .qf input.bad {
    color: var(--ink-2);
  }
  .pin-toggle {
    appearance: none;
    align-self: center;
    width: 30px;
    height: 30px;
    border-radius: 7px;
    border: 0.5px solid var(--line);
    background: var(--raise);
    color: var(--ink-3);
    display: grid;
    place-items: center;
    cursor: default;
  }
  .pin-toggle.on {
    color: var(--warn);
    border-color: color-mix(in srgb, var(--warn) 34%, transparent);
    background: var(--warn-soft);
  }

  .list-scroll {
    flex: 1;
    min-height: 0;
    overflow-y: auto;
    padding-right: 2px;
    padding-bottom: var(--sp-3);
  }
  .rows {
    display: flex;
    flex-direction: column;
  }
  .row-head,
  .row {
    display: grid;
    grid-template-columns: minmax(180px, 1.1fr) minmax(160px, 1fr) minmax(200px, 1.3fr) 56px;
    gap: var(--sp-3);
    align-items: start;
    padding: 6px 10px;
  }
  .row-head {
    font-size: 10.5px;
    letter-spacing: 0.02em;
    color: var(--ink-3);
    border-bottom: 0.5px solid var(--line-2);
    padding-bottom: 5px;
  }
  .row {
    border-bottom: 0.5px solid var(--line-2);
    border-radius: 6px;
  }
  .row:hover {
    background: var(--fill);
  }
  .cell {
    font-size: 12px;
    line-height: 1.55;
    word-break: break-word;
    min-width: 0;
  }
  .cell.jp {
    font-family: var(--font-cue);
    font-size: 13.5px;
    color: var(--ink);
  }
  .terms {
    display: block;
    margin-top: 2px;
    font-family: var(--font-mono);
    font-size: 9.5px;
    color: var(--ink-3);
  }
  .cell.bad {
    color: var(--danger);
    text-decoration: line-through;
    text-decoration-thickness: 1px;
    opacity: 0.84;
  }
  .cell.good {
    color: var(--ink-2);
  }
  .reason {
    display: block;
    margin-top: 2px;
    font-size: 10.5px;
    color: var(--ink-3);
  }
  .acts {
    display: inline-flex;
    align-items: center;
    justify-content: flex-end;
    gap: 1px;
    opacity: 0;
  }
  .row:hover .acts,
  .row:focus-within .acts,
  .row.pinned .acts {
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
  .mini.on {
    color: var(--warn);
    opacity: 1;
  }
  .row .mini.on {
    opacity: 1;
  }
  .mini.danger:hover {
    color: var(--danger);
    background: var(--danger-soft);
  }

  .prefs {
    margin-top: var(--sp-3);
    border-top: 0.5px solid var(--line-2);
    padding-top: var(--sp-2);
  }
  .prefs-toggle {
    appearance: none;
    border: 0;
    background: transparent;
    font: inherit;
    font-size: 11.5px;
    color: var(--ink-3);
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    padding: 0;
    cursor: default;
  }
  .prefs-toggle:hover {
    color: var(--ink-2);
  }
  .prefs-count {
    margin-left: 2px;
    padding: 0 5px;
    border-radius: var(--rad-pill);
    background: var(--fill);
    font-family: var(--font-mono);
    font-size: 10px;
    line-height: 15px;
  }
  .prefs-body {
    margin-top: var(--sp-2);
    display: flex;
    flex-direction: column;
    gap: 2px;
  }
  .pref-row {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    font-size: 12px;
    padding: var(--sp-1) var(--sp-2);
    border-radius: 6px;
  }
  .pref-row:hover {
    background: var(--fill);
  }
  .pref-jp {
    font-family: var(--font-cue);
    color: var(--ink);
    min-width: 80px;
  }
  .pref-arrow {
    color: var(--ink-3);
  }
  .pref-prefer {
    color: var(--ink-2);
  }
  .pref-avoid {
    font-size: 10.5px;
    color: var(--ink-3);
    margin-left: auto;
  }
  .pref-add {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding: var(--sp-1) var(--sp-2);
  }
  .pref-add input {
    flex: 1;
    min-width: 0;
    height: 26px;
    padding: 0 var(--sp-2);
    border-radius: 6px;
    border: 0.5px solid var(--line);
    background: var(--well);
    font: inherit;
    font-size: 11.5px;
    color: var(--ink);
    outline: none;
  }
  .pref-add input:focus {
    border-color: var(--accent-ring);
  }

  .lex-empty {
    margin-top: var(--sp-12);
    text-align: center;
    font-size: 12.5px;
    line-height: 1.8;
    color: var(--ink-3);
  }

  .import {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    padding: var(--sp-2) var(--sp-4) var(--sp-3);
  }
  .import-box {
    width: 100%;
    resize: vertical;
    padding: 9px;
    border-radius: var(--rad-control);
    border: 0.5px solid var(--line);
    background: var(--well);
    font-size: 11.5px;
    line-height: 1.6;
    color: var(--ink-2);
    outline: none;
  }
  .mono {
    font-family: var(--font-mono);
  }
  .import-foot {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
  }
  .import-hint {
    flex: 1;
    min-width: 0;
    font-size: 10.5px;
    color: var(--ink-3);
  }
</style>
