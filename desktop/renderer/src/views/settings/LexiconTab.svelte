<script lang="ts">
  /**
   * 设置页第 5 页签：「个人词库」（2026-12-09）。
   *
   * 三块内容，从上到下：
   *
   * 1. **注入开关**（`InsetRow` + `SegmentedControl` 两档）：这一块必须放在设置里，
   *    不能只藏在速查浮层底部——用户在这里能一眼看到「这东西会不会被发给模型」。
   *    两处改的是同一个 `settings.lexicon_inject`，任一处改完另一处跟着刷新
   *    （同一个 `$state`，各自不缓存）。
   * 2. **导入**：粘贴 JSON 或 `原文<TAB>错写<TAB>释义`，走服务端 `parse_bulk_text`
   *    （解析规则只有一份）。
   * 3. **列表与导出**：词条铺在 `--well` 凹槽里，行尾一枚删除；导出走原生保存
   *    对话框 + `GET /api/lexicon/export`，**响应里没有正文**——所以这里只 toast
   *    报路径，从不把词条渲染回来。
   *
   * 为什么没有「清空全部」：那是一次不可撤销的跨片删除，误点代价太大；
   * 真要清空用 `kikusub lexicon add --file` 导入空表，或在文件系统里删 `lexicon.json`
   * （0600、位置在设置页可查）。少一颗按钮，少一次灾难。
   */
  import { onMount } from 'svelte';
  import Icon from '../../components/Icon.svelte';
  import SettingsSection from '../../components/settings/SettingsSection.svelte';
  import { InsetGroup, InsetRow, MacButton, SegmentedControl } from '../../components/ui';
  import {
    deleteLexiconCard,
    exportLexicon,
    importLexicon,
    lexicon,
    loadLexicon,
  } from '../../lib/lexicon.svelte';
  import { settings, updateSettings } from '../../lib/store.svelte';

  const injectChoices = [
    { value: 'off', label: '关', title: '个人词库不进任何提示词（默认）' },
    { value: 'polish', label: '仅润色', title: '只在锁轴润色时注入本批次命中的错写对照' },
  ];

  const injectMode = $derived(settings.data?.settings?.lexicon_inject ?? 'off');
  const count = $derived(lexicon.cards.length);

  let importText = $state('');
  let importing = $state(false);
  let filter = $state('');

  /** 过滤只是**本地收窄已加载的全量**：真正的搜索（折叠 / 排序）走服务端。 */
  const rows = $derived.by(() => {
    const needle = filter.trim().toLowerCase();
    if (!needle) return lexicon.cards;
    return lexicon.cards.filter((card) =>
      [card.term, card.reading, card.romaji, card.meaning, card.preferred_zh, ...card.wrong_forms]
        .join(' ')
        .toLowerCase()
        .includes(needle),
    );
  });

  onMount(() => {
    if (!lexicon.loaded) void loadLexicon();
  });

  async function setInject(value: string) {
    const next = value === 'polish' ? 'polish' : 'off';
    if (next === injectMode) return;
    await updateSettings({ lexicon_inject: next });
  }

  async function doImport() {
    if (importing) return;
    importing = true;
    try {
      const result = await importLexicon(importText);
      if (result) importText = '';
    } finally {
      importing = false;
    }
  }
</script>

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
    title="收录与导入"
    caption="每行「原文 错写 释义」用 Tab 分隔；也可以直接粘贴整份 JSON。同一张卡重复导入不会变成两条。"
    meta={`${count} 张 · 上限 ${lexicon.maxCards}`}
  >
    <InsetGroup>
      <div class="lx-import">
        <textarea
          bind:value={importText}
          class="lx-import-box"
          rows="4"
          placeholder={'ギンギン\tkingking\t硬邦邦的\n或者粘贴 [{"term": "ギンギン", "wrong_forms": ["kingking"]}]'}
          aria-label="粘贴要导入的词库内容"
          data-lx-import
          spellcheck="false"
        ></textarea>
        <div class="lx-import-foot">
          <span class="lx-import-hint">Tab 分隔，注释行以 # 开头</span>
          <MacButton
            variant="primary"
            size="sm"
            disabled={importing || !importText.trim()}
            onclick={() => void doImport()}
            data-lx-import-run
          >
            {importing ? '导入中…' : '导入'}
          </MacButton>
        </div>
      </div>
    </InsetGroup>
  </SettingsSection>

  <SettingsSection
    title="词条"
    caption="速度查浮层（⌘⇧Y）用的是同一份数据；这里删掉就是真删，不进 ⌘Z 历史。"
    meta={rows.length === count ? `${count} 张` : `${rows.length} / ${count} 张`}
  >
    <div class="lx-toolbar">
      <div class="lx-search">
        <Icon name="search" size={11} />
        <input
          bind:value={filter}
          placeholder="在本页里过滤（不折叠假名，精确搜索走 ⌘⇧Y）"
          aria-label="过滤词条"
          data-lx-filter
          spellcheck="false"
        />
      </div>
      <MacButton
        variant="secondary"
        size="sm"
        disabled={lexicon.exporting || !count}
        title="导出整份词库到本地文件（响应里不回正文，只有路径与条数）"
        onclick={() => void exportLexicon('json')}
        data-lx-export
      >
        {lexicon.exporting ? '导出中…' : '导出 JSON'}
      </MacButton>
      <MacButton
        variant="secondary"
        size="sm"
        disabled={lexicon.exporting || !count}
        title="导出成 CSV，方便在表格里批量编辑后导回来"
        onclick={() => void exportLexicon('csv')}
        data-lx-export-csv
      >
        导出 CSV
      </MacButton>
    </div>

    <div class="lx-list" role="list">
      {#if lexicon.loading && !count}
        <div class="lx-empty">正在读取词库…</div>
      {:else if !rows.length}
        <div class="lx-empty">
          {count
            ? '没有匹配这个过滤条件的词条。'
            : '还没有收录任何词条。核对台右键「收入个人词库」，或按 ⌘⇧Y 速查后收录当前句。'}
        </div>
      {:else}
        {#each rows as card (card.id)}
          <div class="lx-row" role="listitem" data-lx-card={card.id}>
            <div class="lx-row-main">
              <span class="lx-row-term">{card.term}</span>
              {#if card.reading && card.reading !== card.term}
                <span class="lx-row-reading">{card.reading}</span>
              {/if}
              {#if card.kind !== 'mishearing'}
                <span class="lx-row-kind">{card.kind === 'chunk' ? '语块' : '专名'}</span>
              {/if}
              {#if card.hits}
                <span class="lx-row-hits" title="速查 / 匹配命中次数">{card.hits}</span>
              {/if}
            </div>
            {#if card.wrong_forms.length}
              <div class="lx-row-sub">错写　{card.wrong_forms.join(' / ')}</div>
            {/if}
            {#if card.meaning || card.preferred_zh}
              <div class="lx-row-sub">{card.preferred_zh || card.meaning}</div>
            {/if}
            <button
              type="button"
              class="lx-del"
              aria-label={`删除「${card.term}」`}
              title="从词库删除（不进 ⌘Z 历史）"
              onclick={() => void deleteLexiconCard(card.id)}
            >
              <Icon name="trash" size={11} />
            </button>
          </div>
        {/each}
      {/if}
    </div>
  </SettingsSection>
</div>

<style>
  .sections {
    display: flex;
    flex-direction: column;
    gap: var(--sp-5);
    min-width: 0;
  }

  .lx-import {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    padding: var(--sp-3) var(--sp-4);
  }
  /* 粘贴框：与检查器 / 提案粘贴同一套输入槽语义（`--input-bg` + `--well-line`），
     等宽字体让 Tab 分隔的列对得齐。 */
  .lx-import-box {
    width: 100%;
    min-width: 0;
    resize: vertical;
    padding: var(--sp-2);
    border-radius: var(--rad-control);
    border: 1px solid var(--well-line);
    background: var(--input-bg);
    color: var(--ink);
    font-family: var(--font-mono);
    font-size: 11.5px;
    line-height: 17px;
    outline: 0;
    user-select: text;
  }
  .lx-import-box:focus-visible {
    border-color: var(--accent-ui);
    box-shadow: 0 0 0 3px var(--accent-soft);
  }
  .lx-import-foot {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
  }
  .lx-import-hint {
    flex: 1;
    font-size: 11px;
    color: var(--ink-3);
  }

  .lx-toolbar {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding: 0 var(--sp-4) var(--sp-2);
  }
  .lx-search {
    flex: 1;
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

  /* 词条列表：`--well` 凹槽托起每一行 `--surface`，两套主题景深方向一致。 */
  .lx-list {
    display: flex;
    flex-direction: column;
    gap: 2px;
    max-height: min(42vh, 360px);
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
    gap: 1px;
    padding: var(--sp-1) var(--sp-2);
    padding-right: var(--sp-6);
    border-radius: var(--rad-control);
    background: var(--surface);
    box-shadow: var(--shadow-card);
    min-width: 0;
  }
  .lx-row-main {
    display: flex;
    align-items: baseline;
    gap: var(--sp-2);
    min-width: 0;
  }
  .lx-row-term {
    font-family: var(--font-cue);
    font-size: 13px;
    font-weight: 550;
    color: var(--ink);
  }
  .lx-row-reading {
    font-size: 11px;
    color: var(--ink-2);
  }
  .lx-row-kind {
    font-size: 10.5px;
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
  .lx-del {
    position: absolute;
    right: var(--sp-1);
    top: 50%;
    transform: translateY(-50%);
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
    opacity: 0;
    cursor: default;
    transition: opacity var(--dur-fast) var(--ease);
  }
  .lx-row:hover .lx-del,
  .lx-del:focus-visible {
    opacity: 1;
  }
  .lx-del:hover {
    background: var(--diff-del-bg);
    color: var(--danger);
  }
</style>
