<script lang="ts">
  /**
   * 个人词库速查浮层（`⌘⇧Y`）。
   *
   * 用户的原话是「下次听到类似的声音，我确实能回去找」——所以它必须**随时可弹、
   * 不切页、不动当前句**。这就是它与收录面板的分工：收录是「我正在听这一句」，
   * 速查是「我隐约记得那个音」。
   *
   * 形态：`PopoverControl` 挂 `body`（`portal`），而不是 `ModalSheet`——浮层不该
   * 有遮罩、不该抢占焦点，用户要能一边听一边翻。触发器在 `App.svelte` 根部
   * （那里没有 `backdrop-filter`，`position: fixed` 才有正确的包含块）。
   *
   * 搜索口径只有后端一份（`POST /api/lexicon/search`）：前端不重算「哪条更相关」，
   * 也不重算假名折叠。浮层里的列表铺在 `--well` 凹槽上，保证 Light / Dark 下
   * `well < surface` 的景深方向一致。
   */
  import { tick } from 'svelte';
  import Icon from '../Icon.svelte';
  import { MacButton, PopoverControl, SegmentedControl } from '../ui';
  import {
    captureFromLookup,
    cardAliases,
    cardSummary,
    closeLexiconLookup,
    lexicon,
    searchLexicon,
  } from '../../lib/lexicon.svelte';
  import { app, play, settings, updateSettings } from '../../lib/store.svelte';

  /** 注入开关（与本页设置页里那一份是同一个 `settings` 字段，两处同步刷新）。 */
  const injectChoices = [
    { value: 'off', label: '关', title: '个人词库不进任何提示词（默认）' },
    { value: 'polish', label: '仅润色', title: '只在锁轴润色时注入本批次命中的错写对照' },
  ];

  const injectMode = $derived(settings.data?.settings?.lexicon_inject ?? 'off');

  let queryEl = $state<HTMLInputElement | null>(null);
  let debounce: ReturnType<typeof setTimeout> | null = null;

  function onInput(value: string) {
    if (debounce) clearTimeout(debounce);
    // 120ms 合流：连续敲字只发最后一次查询
    debounce = setTimeout(() => {
      debounce = null;
      void searchLexicon(value);
    }, 120);
  }

  async function focusSearch() {
    await tick();
    queryEl?.focus();
    queryEl?.select();
  }

  async function setInject(value: string) {
    const next = value === 'polish' ? 'polish' : 'off';
    if (next === injectMode) return;
    await updateSettings({ lexicon_inject: next });
  }

  /** 当前句摘要：浮层底部「+ 收录当前句」按钮的提示里用得到。 */
  const cueLabel = $derived.by(() => {
    const cue = app.cues[play.selected];
    if (!cue) return '当前没有选中句';
    const text = cue.text.length > 18 ? `${cue.text.slice(0, 18)}…` : cue.text;
    return `第 ${play.selected + 1} 句「${text}」`;
  });
</script>

<PopoverControl
  bind:open={lexicon.lookupOpen}
  align="center"
  width={460}
  ariaLabel="个人词库速查"
  onclose={closeLexiconLookup}
>
  <!--
    触发器是一枚**纯定位锚点**（1×1、透明、不进 Tab 序、不进读屏树）：
    浮层的唯一入口是 ⌘⇧Y（以及核对台 ⋯ 菜单里的同名项），顶栏不放常驻按钮
    （`DESIGN.md` §3.4 的首屏控件预算是 3~4 组，这里不占）。
    为什么还要留一个非零尺寸的元素：`PopoverControl` 用它的
    `getBoundingClientRect()` 算位置，0×0 会被当成「触发器已卸载」直接关掉面板。
  -->
  {#snippet trigger({ toggle })}
    <button
      type="button"
      class="lx-anchor"
      tabindex="-1"
      aria-hidden="true"
      onclick={toggle}
      data-lx-anchor
    ></button>
  {/snippet}

  {#snippet children({ close })}
    <div class="lx-pop" onanimationstart={focusSearch}>
      <header class="lx-pop-head">
        <span class="lx-pop-title"><Icon name="book" size={12} />个人词库</span>
        <span class="lx-pop-count">
          {lexicon.lookupBusy ? '搜索中…' : `${lexicon.lookupTotal} 张`}
        </span>
      </header>

      <div class="lx-search">
        <Icon name="search" size={12} />
        <input
          bind:this={queryEl}
          bind:value={lexicon.lookupQuery}
          placeholder="假名 / 罗马音 / 错写 / 释义都能搜"
          aria-label="搜索个人词库"
          data-lx-query
          spellcheck="false"
          oninput={(e) => onInput((e.currentTarget as HTMLInputElement).value)}
          onkeydown={(e) => {
            if (e.key === 'Enter') {
              e.preventDefault();
              void searchLexicon(lexicon.lookupQuery);
            }
          }}
        />
        {#if lexicon.lookupQuery}
          <button
            type="button"
            class="lx-clear"
            aria-label="清空搜索"
            onclick={() => {
              lexicon.lookupQuery = '';
              void searchLexicon('');
              void focusSearch();
            }}
          >
            <Icon name="close" size={10} />
          </button>
        {/if}
      </div>

      <div class="lx-hits" role="list">
        {#if !lexicon.lookupItems.length}
          <div class="lx-empty">
            {lexicon.lookupQuery
              ? '没有匹配的词条——换个假名或罗马音试试，也可以直接收录。'
              : '还没有收录任何词条。听到想记的词，点下面「收录当前句」。'}
          </div>
        {:else}
          {#each lexicon.lookupItems as card (card.id)}
            <div class="lx-hit" role="listitem">
              <div class="lx-hit-main">
                <span class="lx-hit-term">{card.term}</span>
                {#if card.reading && card.reading !== card.term}
                  <span class="lx-hit-reading">{card.reading}</span>
                {/if}
                {#if card.kind !== 'mishearing'}
                  <span class="lx-hit-kind">{card.kind === 'chunk' ? '语块' : '专名'}</span>
                {/if}
              </div>
              {#if cardSummary(card) !== card.term}
                <div class="lx-hit-sum">{cardSummary(card)}</div>
              {/if}
              {#if cardAliases(card).length}
                <div class="lx-hit-alias">{cardAliases(card).join(' · ')}</div>
              {/if}
              {#if card.preferred_zh || card.meaning}
                <div class="lx-hit-mean">{card.preferred_zh || card.meaning}</div>
              {/if}
            </div>
          {/each}
        {/if}
      </div>

      <div class="lx-pop-foot">
        <MacButton
          variant="ghost"
          size="sm"
          title={`把${cueLabel}收进词库（例句会一起带上）`}
          onclick={() => {
            close();
            captureFromLookup();
          }}
          data-lx-capture-current
        >
          + 收录当前句
        </MacButton>
        <div class="lx-inject">
          <span class="lx-inject-label">注入</span>
          <SegmentedControl
            options={injectChoices}
            value={injectMode}
            size="sm"
            ariaLabel="个人信息词库注入档位"
            onchange={(value) => void setInject(value)}
          />
        </div>
      </div>
    </div>
  {/snippet}
</PopoverControl>

<style>
  /* 纯定位锚点：贴在顶栏下方居中，浮层从它下面展开。
     `opacity: 0` 而不是 `display: none`——后者会让 rect 变成 0×0，
     `PopoverControl` 会判定「触发器已卸载」并关掉面板。 */
  .lx-anchor {
    position: fixed;
    top: calc(var(--topbar-h) + var(--sp-2));
    left: 50%;
    width: 1px;
    height: 1px;
    padding: 0;
    border: 0;
    background: transparent;
    opacity: 0;
    pointer-events: none;
    -webkit-app-region: no-drag;
  }

  .lx-pop {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    min-width: 0;
  }
  .lx-pop-head {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    font-size: 12px;
  }
  .lx-pop-title {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    font-weight: 600;
    color: var(--ink);
  }
  .lx-pop-count {
    margin-left: auto;
    font-size: 11px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }

  .lx-search {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    height: var(--ctl-h);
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

  /* 列表铺在 `--well` 凹槽上，每行 `--surface` 浮起：
     Light 与 Dark 下 `well < surface` 都成立，景深方向一致。 */
  .lx-hits {
    display: flex;
    flex-direction: column;
    gap: 2px;
    max-height: min(52vh, 420px);
    overflow-y: auto;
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
  .lx-hit {
    display: flex;
    flex-direction: column;
    gap: 1px;
    padding: var(--sp-1) var(--sp-2);
    border-radius: var(--rad-control);
    background: var(--surface);
    box-shadow: var(--shadow-card);
    min-width: 0;
  }
  .lx-hit-main {
    display: flex;
    align-items: baseline;
    gap: var(--sp-2);
    min-width: 0;
  }
  /* 词条按字幕字体排：它是日语，和核对台正文同一族，认读更快 */
  .lx-hit-term {
    font-family: var(--font-cue);
    font-size: 13.5px;
    font-weight: 550;
    color: var(--ink);
  }
  .lx-hit-reading {
    font-size: 11.5px;
    color: var(--ink-2);
  }
  .lx-hit-kind {
    margin-left: auto;
    font-size: 10.5px;
    color: var(--ink-3);
  }
  .lx-hit-sum,
  .lx-hit-alias {
    font-size: 11px;
    color: var(--ink-3);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .lx-hit-mean {
    font-size: 12px;
    color: var(--ink-2);
  }

  .lx-pop-foot {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding-top: var(--sp-1);
    border-top: 0.5px solid var(--line-2);
  }
  .lx-inject {
    margin-left: auto;
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
  }
  .lx-inject-label {
    font-size: 11px;
    color: var(--ink-3);
    white-space: nowrap;
  }
</style>
