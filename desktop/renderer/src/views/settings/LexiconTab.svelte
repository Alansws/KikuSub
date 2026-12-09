<script lang="ts">
  /**
   * 设置页第 5 页签：「个人词库」（2026-12-09 交互升级）。
   *
   * 这一版针对用户在新版 .app 里实际用出来的四条报障重写，结构从上到下：
   *
   * 1. **页头主操作栏**：`+ 新建词条`（Primary）/ `批量导入` / `导出`。
   *    原来那个四行高的 JSON/Tab 粘贴框已经搬进 `LexiconImportSheet`（在
   *    `App.svelte` 根部挂载，契约 §3.4.31），页面只留两颗按钮。
   * 2. **注入开关**：仍在最上面。这是「这东西会不会被发给模型」的唯一可见答案，
   *    不该藏到速查浮层里（两处共用同一个 `settings.lexicon_inject`）。
   * 3. **搜索 + 筛选分段**：搜索框直接调 `POST /api/lexicon/search`（假名折叠 /
   *    罗马音 / 错写 / 释义全都认），下面一排 `全部 | 错听 | 语块 | 待补全`。
   *    原来那行「不折叠假名，精确搜索走 ⌘⇧Y」的免责声明删掉了——把用户赶去另
   *    一个界面不是解决办法。
   * 4. **词条卡片**：折叠态一行说清「词条 · 假名/罗马音 · 分类 · ← 错写 · 释义」；
   *    单击原地展开详情（完整例句 / 出处 / 备注 + 编辑 / 删除）；Hover 行尾浮现
   *    快捷按钮；右键弹 `编辑词条 / 复制词条 / 删除词条`（不带尾部省略号，
   *    `tests/test_ui_label_hygiene.py`）。
   *
   * 为什么没有「清空全部」：那是一次不可撤销的跨片删除，误点代价太大。
   * 少一颗按钮，少一次灾难。
   */
  import { onMount } from 'svelte';
  import Icon from '../../components/Icon.svelte';
  import SettingsSection from '../../components/settings/SettingsSection.svelte';
  import { InsetGroup, InsetRow, MacButton, SegmentedControl } from '../../components/ui';
  import { portal } from '../../lib/portal';
  import {
    copyLexiconTerm,
    deleteLexiconCard,
    exportLexicon,
    isIncomplete,
    lexicon,
    loadLexicon,
    openLexiconEdit,
    openLexiconImport,
    openLexiconNew,
    readingLabel,
    searchLexiconCards,
    setLexiconFilter,
    toggleLexiconExpanded,
    visibleLexiconCards,
  } from '../../lib/lexicon.svelte';
  import { clampMenuPoint } from '../../lib/reviewCues';
  import { settings, updateSettings } from '../../lib/store.svelte';
  import type { LexiconCard } from '../../lib/api';

  const injectChoices = [
    { value: 'off', label: '关', title: '个人词库不进任何提示词（默认）' },
    { value: 'polish', label: '仅润色', title: '只在锁轴润色时注入本批次命中的错写对照' },
  ];

  const filterChoices = [
    { value: 'all', label: '全部', title: '不筛选' },
    { value: 'mishearing', label: '错听', title: '模型听错音、靠错写对照纠正的词条' },
    { value: 'chunk', label: '语块', title: '固定的句式或惯用说法' },
    { value: 'incomplete', label: '待补全', title: '释义或读音还空着，等着事后补齐' },
  ];

  const injectMode = $derived(settings.data?.settings?.lexicon_inject ?? 'off');
  const count = $derived(lexicon.cards.length);
  const rows = $derived(visibleLexiconCards());
  const incompleteCount = $derived(lexicon.cards.filter(isIncomplete).length);

  /** 右键菜单（挂 body，与核对台的菜单同一套夹取逻辑）。 */
  let menu = $state<{ x: number; y: number; card: LexiconCard } | null>(null);
  /** 删除确认（不可撤销，所以不进 ⌘Z 也不弹原生 confirm）。 */
  let confirming = $state('');
  /**
   * 导出菜单（JSON / CSV）。
   *
   * 为什么不是两颗并排按钮：顶栏按 `DESIGN.md` §3.4 的预算是 3~4 组控件，而
   * 「导出成什么格式」是同一个动作的一个参数。第一版把 `导出 CSV` 放在筛选分段
   * 右边，截图审阅时它被读成了第四个分段（长得太像）——那是真实的误读，不是吹毛求疵。
   */
  let exportMenu = $state<{ x: number; y: number } | null>(null);

  let searchTimer: ReturnType<typeof setTimeout> | null = null;

  onMount(() => {
    if (!lexicon.loaded) void loadLexicon();
    return () => {
      if (searchTimer) clearTimeout(searchTimer);
    };
  });

  async function setInject(value: string) {
    const next = value === 'polish' ? 'polish' : 'off';
    if (next === injectMode) return;
    await updateSettings({ lexicon_inject: next });
  }

  function onSearch(value: string) {
    if (searchTimer) clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      searchTimer = null;
      void searchLexiconCards(value);
    }, 140);
  }

  function openMenu(event: MouseEvent, card: LexiconCard) {
    event.preventDefault();
    const point = clampMenuPoint(event.clientX, event.clientY, {
      width: window.innerWidth,
      height: window.innerHeight,
    });
    menu = { x: point.x, y: point.y, card };
  }

  function editCard(card: LexiconCard) {
    menu = null;
    openLexiconEdit(card);
  }

  async function copyCard(card: LexiconCard) {
    menu = null;
    await copyLexiconTerm(card);
  }

  async function removeCard(card: LexiconCard) {
    menu = null;
    if (confirming !== card.id) {
      confirming = card.id;
      return;
    }
    confirming = '';
    await deleteLexiconCard(card.id);
  }

  const kindLabel = (kind: string) => (kind === 'chunk' ? '语块' : kind === 'term' ? '专名' : '错听');
</script>

<svelte:window onclick={() => (menu = null)} />

<div class="sections">
  <SettingsSection
    title="提示词注入"
    caption="只注入本批次命中的那几条（最多 30 条），不是整表。敏感片源下只发「错写 → 正确写法」，不发释义与例句——那些等于台词内容。翻译不注入（最怕串题材）。"
    meta={injectMode === 'polish' ? '仅锁轴润色' : '关闭'}
  >
    <InsetGroup>
      <InsetRow
        label="注入个人词库"
        sublabel="只在锁轴润色 / 重排润色时生效；默认关"
        info="个人词库是「提示」不是「法条」：模型可以参考，但没有强制约束力。本片专名统一仍走「本片词表」。"
      >
        <SegmentedControl
          options={injectChoices}
          value={injectMode}
          size="sm"
          ariaLabel="个人词库注入档位"
          onchange={(value) => void setInject(value)}
        />
      </InsetRow>
    </InsetGroup>
  </SettingsSection>

  <SettingsSection
    title="我的词条"
    caption="速度查浮层（⌘⇧Y）用的是同一份数据；这里删掉就是真删，不进 ⌘Z 历史。"
    meta={lexicon.hits ? `${rows.length} / ${count} 张` : `${count} 张 · 上限 ${lexicon.maxCards}`}
  >
    <div class="lx-toolbar">
      <div class="lx-search">
        <Icon name="search" size={11} />
        <input
          value={lexicon.query}
          placeholder="假名、罗马音、错写、释义都能搜"
          aria-label="搜索词条"
          data-lx-filter
          spellcheck="false"
          oninput={(e) => onSearch((e.currentTarget as HTMLInputElement).value)}
        />
        {#if lexicon.searching}
          <span class="lx-searching">搜索中…</span>
        {:else if lexicon.query}
          <button
            type="button"
            class="lx-clear"
            aria-label="清空搜索"
            onclick={() => {
              void searchLexiconCards('');
              onSearch('');
            }}
          >
            <Icon name="close" size={10} />
          </button>
        {/if}
      </div>
      <MacButton
        variant="primary"
        size="sm"
        title="空白新建一条词条，不必先打开一部片子"
        onclick={() => openLexiconNew()}
        data-lx-new
      >
        + 新建词条
      </MacButton>
      <MacButton
        variant="secondary"
        size="sm"
        title="粘贴纯文本或整份 JSON 批量导入"
        onclick={() => openLexiconImport()}
        data-lx-import-open
      >
        批量导入
      </MacButton>
      <MacButton
        variant="secondary"
        size="sm"
        disabled={lexicon.exporting || !count}
        title="导出整份词库到本地文件（响应里不回正文，只有路径与条数）"
        onclick={(e) => {
          const rect = (e?.currentTarget as HTMLElement | null)?.getBoundingClientRect();
          exportMenu = {
            x: Math.min(rect ? rect.right - 168 : 0, window.innerWidth - 176),
            y: (rect?.bottom ?? 0) + 4,
          };
        }}
        data-lx-export
      >
        {lexicon.exporting ? '导出中…' : '导出'}
      </MacButton>
    </div>

    <div class="lx-filters">
      <SegmentedControl
        options={filterChoices}
        value={lexicon.filter}
        size="sm"
        ariaLabel="筛选词条"
        onchange={(value) => setLexiconFilter(value as typeof lexicon.filter)}
      />
      {#if lexicon.filter === 'incomplete'}
        <span class="lx-filter-note">释义或读音还空着 · 共 {incompleteCount} 条</span>
      {:else if lexicon.searching}
        <span class="lx-filter-note">搜索中…</span>
      {/if}
    </div>

    <div class="lx-list" role="list">
      {#if lexicon.loading && !count}
        <div class="lx-empty">正在读取词库…</div>
      {:else if !rows.length}
        <div class="lx-empty">
          {#if lexicon.query}
            没有匹配「{lexicon.query}」的词条——换个假名或罗马音试试，也可以直接新建。
          {:else if lexicon.filter === 'incomplete'}
            没有待补全的词条，释义与读音都齐了。
          {:else if count}
            这个筛选下没有词条。
          {:else}
            还没有收录任何词条。点上面「+ 新建词条」，或在核对台右键「收入个人词库」。
          {/if}
        </div>
      {:else}
        {#each rows as card (card.id)}
          {@const open = lexicon.expandedId === card.id}
          <div
            class="lx-row"
            class:lx-open={open}
            role="listitem"
            data-lx-card={card.id}
            onclick={() => toggleLexiconExpanded(card.id)}
            oncontextmenu={(e) => openMenu(e, card)}
            onkeydown={(e) => {
              if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                toggleLexiconExpanded(card.id);
              }
            }}
            tabindex="0"
          >
            <div class="lx-row-head">
              <span class="lx-row-term">{card.term}</span>
              {#if readingLabel(card)}
                <span class="lx-row-reading" data-lx-reading-label>{readingLabel(card)}</span>
              {/if}
              <span class="lx-kind lx-kind-{card.kind}">{kindLabel(card.kind)}</span>
              {#if card.wrong_forms.length}
                <span class="lx-row-wrong" title={card.wrong_forms.join(' / ')}>
                  ← {card.wrong_forms[0]}
                  {#if card.wrong_forms.length > 1}<span class="lx-wrong-more">+{card.wrong_forms.length - 1}</span>{/if}
                </span>
              {/if}
              {#if isIncomplete(card)}
                <span class="lx-need" title="释义或读音还空着">待补全</span>
              {/if}
              <span class="lx-row-hits" title="速查 / 匹配命中次数">{card.hits || ''}</span>
              <span class="lx-row-actions">
                <button
                  type="button"
                  class="lx-act"
                  aria-label={`编辑「${card.term}」`}
                  title="编辑这条词条"
                  data-lx-edit={card.id}
                  onclick={(e) => {
                    e.stopPropagation();
                    openLexiconEdit(card);
                  }}
                >
                  <Icon name="pencil" size={11} />
                </button>
                <button
                  type="button"
                  class="lx-act lx-act-danger"
                  aria-label={`删除「${card.term}」`}
                  title="从词库删除（不进 ⌘Z 历史）"
                  data-lx-delete={card.id}
                  onclick={(e) => {
                    e.stopPropagation();
                    void removeCard(card);
                  }}
                >
                  <Icon name="trash" size={11} />
                </button>
              </span>
            </div>

            {#if card.meaning || card.preferred_zh}
              <div class="lx-row-sub">{card.preferred_zh || card.meaning}</div>
            {/if}

            {#if open}
              <div class="lx-detail" data-lx-detail={card.id}>
                <dl class="lx-dl">
                  <dt>假名</dt>
                  <dd>{card.reading || '—'}</dd>
                  <dt>罗马音</dt>
                  <dd class="lx-mono">{card.romaji || '—'}</dd>
                  {#if card.wrong_forms.length}
                    <dt>错写</dt>
                    <dd>{card.wrong_forms.join(' / ')}</dd>
                  {:else}
                    <dt>错写</dt>
                    <dd class="lx-dim">还没记</dd>
                  {/if}
                  <dt>释义</dt>
                  <dd class:lx-dim={!card.meaning}>{card.meaning || '还没补'}</dd>
                  {#if card.note}
                    <dt>备注</dt>
                    <dd>{card.note}</dd>
                  {/if}
                </dl>

                {#if card.examples.length}
                  <div class="lx-examples">
                    {#each card.examples as example, i (i)}
                      <div class="lx-example">
                        <p class="lx-example-jp">{example.jp}</p>
                        {#if example.zh}<p class="lx-example-zh">{example.zh}</p>{/if}
                        {#if example.source}
                          <p class="lx-example-src"><Icon name="film" size={9} />{example.source}</p>
                        {/if}
                      </div>
                    {/each}
                  </div>
                {:else}
                  <p class="lx-example-empty">还没有例句 · 可以在编辑里补一句</p>
                {/if}

                <div class="lx-detail-foot">
                  {#if confirming === card.id}
                    <span class="lx-confirm">再点一次确认删除</span>
                  {/if}
                  <MacButton
                    variant="secondary"
                    size="sm"
                    onclick={(e) => {
                      e?.stopPropagation();
                      openLexiconEdit(card);
                    }}
                    data-lx-detail-edit
                  >
                    编辑
                  </MacButton>
                  <MacButton
                    variant={confirming === card.id ? 'primary' : 'secondary'}
                    size="sm"
                    onclick={(e) => {
                      e?.stopPropagation();
                      void removeCard(card);
                    }}
                    data-lx-detail-delete
                  >
                    {confirming === card.id ? '确认删除' : '删除'}
                  </MacButton>
                </div>
              </div>
            {/if}
          </div>
        {/each}
      {/if}
    </div>
  </SettingsSection>
</div>

{#if exportMenu}
  <button
    class="lx-menu-backdrop"
    use:portal
    aria-label="关闭导出菜单"
    onclick={() => (exportMenu = null)}
  ></button>
  <div
    class="lx-menu"
    use:portal
    style="left:{exportMenu.x}px;top:{exportMenu.y}px"
    role="menu"
    aria-label="导出格式"
    data-lx-export-menu
  >
    <button
      class="lx-menu-item"
      role="menuitem"
      onclick={() => {
        exportMenu = null;
        void exportLexicon('json');
      }}
      data-lx-export-json
    >
      <Icon name="export" size={11} /><span class="lx-menu-label">导出为 JSON</span>
    </button>
    <button
      class="lx-menu-item"
      role="menuitem"
      onclick={() => {
        exportMenu = null;
        void exportLexicon('csv');
      }}
      data-lx-export-csv
    >
      <Icon name="grid" size={11} /><span class="lx-menu-label">导出为 CSV</span>
    </button>
  </div>
{/if}

{#if menu}
  <button class="lx-menu-backdrop" use:portal aria-label="关闭菜单" onclick={() => (menu = null)}
  ></button>
  <div
    class="lx-menu"
    use:portal
    style="left:{menu.x}px;top:{menu.y}px"
    role="menu"
    aria-label="词条菜单"
    data-lx-menu
  >
    <div class="lx-menu-head">{menu.card.term}</div>
    <button class="lx-menu-item" role="menuitem" onclick={() => editCard(menu!.card)} data-lx-menu-edit>
      <Icon name="pencil" size={11} /><span class="lx-menu-label">编辑词条</span>
    </button>
    <button class="lx-menu-item" role="menuitem" onclick={() => void copyCard(menu!.card)} data-lx-menu-copy>
      <Icon name="copy" size={11} /><span class="lx-menu-label">复制词条</span>
    </button>
    <div class="lx-menu-sep"></div>
    <button
      class="lx-menu-item lx-menu-danger"
      role="menuitem"
      onclick={() => void removeCard(menu!.card)}
      data-lx-menu-delete
    >
      <Icon name="trash" size={11} /><span class="lx-menu-label">删除词条</span>
    </button>
  </div>
{/if}

<style>
  .sections {
    display: flex;
    flex-direction: column;
    gap: var(--sp-5);
    min-width: 0;
  }

  .lx-toolbar {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding: 0 var(--sp-4) var(--sp-2);
    flex-wrap: wrap;
  }
  .lx-search {
    flex: 1 1 200px;
    min-width: 0;
    height: var(--ctl-h);
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    padding: 0 var(--sp-2);
    border-radius: var(--rad-control);
    border: 1px solid var(--well-line);
    background: var(--input-bg);
    color: var(--ink-3);
  }
  .lx-search:focus-within {
    border-color: var(--accent-ui);
    box-shadow: 0 0 0 3px var(--accent-soft);
    color: var(--ink-2);
  }
  .lx-search input {
    flex: 1;
    min-width: 0;
    border: 0;
    outline: 0;
    background: transparent;
    font: inherit;
    font-size: var(--fs-control);
    color: var(--ink);
    user-select: text;
  }
  .lx-searching {
    font-size: 10.5px;
    color: var(--ink-3);
    white-space: nowrap;
  }
  .lx-clear {
    appearance: none;
    border: 0;
    padding: 0;
    width: 16px;
    height: 16px;
    display: grid;
    place-items: center;
    border-radius: var(--rad-pill);
    background: transparent;
    color: var(--ink-3);
    cursor: default;
  }
  .lx-clear:hover {
    background: var(--fill);
    color: var(--ink-2);
  }

  .lx-filters {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding: 0 var(--sp-4) var(--sp-2);
    min-width: 0;
  }
  .lx-filter-note {
    font-size: 11px;
    color: var(--ink-3);
  }
  /* 词条列表：`--well` 凹槽托起每一行 `--surface`，两套主题景深方向一致。 */
  .lx-list {
    display: flex;
    flex-direction: column;
    gap: 2px;
    max-height: min(48vh, 460px);
    overflow-y: auto;
    margin: 0 var(--sp-4);
    padding: var(--sp-1);
    border-radius: var(--rad-card);
    background: var(--well);
  }
  .lx-empty {
    padding: var(--sp-6) var(--sp-3);
    text-align: center;
    font-size: 12px;
    line-height: 18px;
    color: var(--ink-3);
  }
  .lx-row {
    position: relative;
    display: flex;
    flex-direction: column;
    gap: 2px;
    padding: var(--sp-1) var(--sp-2);
    border-radius: var(--rad-control);
    background: var(--surface);
    box-shadow: var(--shadow-card);
    min-width: 0;
    cursor: default;
    outline: 0;
  }
  .lx-row:hover {
    background: var(--surface-hover, var(--well-hover));
  }
  .lx-row:focus-visible {
    box-shadow: 0 0 0 3px var(--accent-soft);
  }
  .lx-row.lx-open {
    background: var(--surface);
    box-shadow: var(--shadow-pop, var(--shadow-card));
  }
  .lx-row-head {
    display: flex;
    align-items: baseline;
    gap: var(--sp-2);
    min-width: 0;
    /* 行尾要给两枚快捷按钮留位置（Hover 才浮现，但位置一直占着，否则文字会跳） */
    padding-right: 46px;
  }
  .lx-row-term {
    font-family: var(--font-cue);
    font-size: 13px;
    font-weight: 550;
    color: var(--ink);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    max-width: 46%;
  }
  .lx-row-reading {
    font-size: 11px;
    color: var(--ink-2);
    white-space: nowrap;
  }
  .lx-kind {
    flex: 0 0 auto;
    padding: 0 5px;
    border-radius: var(--rad-pill);
    background: var(--fill);
    font-size: 10px;
    line-height: 15px;
    color: var(--ink-2);
  }
  .lx-kind-chunk {
    background: var(--accent-soft);
    color: var(--ink-2);
  }
  .lx-row-wrong {
    flex: 0 1 auto;
    min-width: 0;
    font-family: var(--font-mono);
    font-size: 10.5px;
    color: var(--ink-3);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .lx-wrong-more {
    margin-left: 3px;
    opacity: 0.7;
  }
  .lx-need {
    flex: 0 0 auto;
    padding: 0 5px;
    border-radius: var(--rad-pill);
    border: 0.5px dashed var(--well-line);
    font-size: 10px;
    line-height: 14px;
    color: var(--ink-3);
  }
  .lx-row-hits {
    margin-left: auto;
    font-family: var(--font-mono);
    font-size: 10.5px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }
  .lx-row-sub {
    font-size: 11px;
    color: var(--ink-3);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  /* 行内动作平时极弱化，Hover / 焦点才浮现（`DESIGN.md` §3.4 第 4 条）。 */
  .lx-row-actions {
    position: absolute;
    right: var(--sp-1);
    top: var(--sp-1);
    display: flex;
    gap: 2px;
    opacity: 0;
    transition: opacity var(--dur-fast) var(--ease);
  }
  .lx-row:hover .lx-row-actions,
  .lx-row:focus-within .lx-row-actions,
  .lx-row.lx-open .lx-row-actions {
    opacity: 1;
  }
  .lx-act {
    appearance: none;
    border: 0;
    width: 20px;
    height: 20px;
    display: grid;
    place-items: center;
    padding: 0;
    border-radius: var(--rad-control);
    background: transparent;
    color: var(--ink-3);
    cursor: default;
  }
  .lx-act:hover {
    background: var(--fill);
    color: var(--ink);
  }
  .lx-act-danger:hover {
    background: var(--diff-del-bg);
    color: var(--danger);
  }

  /* ---- 展开详情 ---- */
  .lx-detail {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    margin-top: var(--sp-1);
    padding-top: var(--sp-2);
    border-top: 0.5px solid var(--line-2);
    min-width: 0;
  }
  .lx-dl {
    display: grid;
    grid-template-columns: 48px minmax(0, 1fr);
    gap: 2px var(--sp-2);
    margin: 0;
    font-size: 11.5px;
    line-height: 17px;
  }
  .lx-dl dt {
    color: var(--ink-3);
  }
  .lx-dl dd {
    margin: 0;
    min-width: 0;
    color: var(--ink-2);
    word-break: break-word;
  }
  .lx-mono {
    font-family: var(--font-mono);
    font-size: 11px;
  }
  .lx-dim {
    color: var(--ink-3);
  }
  .lx-examples {
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
  }
  .lx-example {
    padding: var(--sp-1) var(--sp-2);
    border-radius: var(--rad-control);
    background: var(--well);
  }
  .lx-example-jp {
    margin: 0;
    font-family: var(--font-cue);
    font-size: 12.5px;
    line-height: 19px;
    color: var(--ink);
  }
  .lx-example-zh {
    margin: 0;
    font-size: 11.5px;
    line-height: 17px;
    color: var(--ink-2);
  }
  .lx-example-src {
    display: inline-flex;
    align-items: center;
    gap: 3px;
    margin: 2px 0 0;
    font-family: var(--font-mono);
    font-size: 10px;
    color: var(--ink-3);
  }
  .lx-example-empty {
    margin: 0;
    font-size: 11px;
    color: var(--ink-3);
  }
  .lx-detail-foot {
    display: flex;
    align-items: center;
    justify-content: flex-end;
    gap: var(--sp-2);
  }
  .lx-confirm {
    margin-right: auto;
    font-size: 11px;
    color: var(--danger);
  }

  /* ---- 右键菜单 ---- */
  .lx-menu-backdrop {
    position: fixed;
    inset: 0;
    z-index: 400;
    border: 0;
    padding: 0;
    background: transparent;
    cursor: default;
  }
  .lx-menu {
    position: fixed;
    z-index: 401;
    min-width: 168px;
    padding: var(--sp-1);
    border-radius: var(--rad-card);
    background: var(--raise);
    box-shadow: var(--shadow-pop, var(--shadow-card));
    border: 0.5px solid var(--line-2);
  }
  .lx-menu-head {
    padding: 3px var(--sp-2) 4px;
    font-size: 10.5px;
    color: var(--ink-3);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    max-width: 220px;
  }
  .lx-menu-item {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    width: 100%;
    padding: var(--sp-1) var(--sp-2);
    border: 0;
    border-radius: var(--rad-control);
    background: transparent;
    color: var(--ink);
    font-size: 12px;
    text-align: left;
    cursor: default;
  }
  .lx-menu-item:hover {
    background: var(--fill);
  }
  .lx-menu-danger:hover {
    background: var(--diff-del-bg);
    color: var(--danger);
  }
  .lx-menu-label {
    flex: 1;
    min-width: 0;
  }
  .lx-menu-sep {
    height: 0.5px;
    margin: 3px var(--sp-1);
    background: var(--line-2);
  }
</style>
