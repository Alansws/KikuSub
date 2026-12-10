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
    closeLexiconLookup,
    lexicon,
    openLexiconEdit,
    readingLabel,
    searchLexicon,
    wrongFormsLabel,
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
    浮层的唯一入口是 ⌘⇧Y，顶栏不放常驻按钮
    （`DESIGN.md` §3.4 的首屏控件预算是 3~4 组，这里不占）。

    两条都必须守住：
    1. 它要**非零尺寸**——`PopoverControl` 用 `wrapEl.getBoundingClientRect()` 定位，
       rect 是 0×0 时会被判定成「触发器已卸载」并立刻关掉面板（实测踩过）；
    2. 它**不能自己 `position: fixed`**——那样 `.ui-pop-wrap` 仍是 0×0，
       同样会被当成已卸载。真正的定位由 `App.svelte` 根上一个 fixed 的包裹层负责。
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
            <div class="lx-hit" role="listitem" data-lx-hit={card.id}>
              <div class="lx-hit-main">
                <span class="lx-hit-term">{card.term}</span>
                {#if readingLabel(card)}
                  <span class="lx-hit-reading">{readingLabel(card)}</span>
                {/if}
                {#if card.kind !== 'mishearing'}
                  <span class="lx-hit-kind">{card.kind === 'chunk' ? '语块' : '专名'}</span>
                {/if}
                <!--
                  行尾「编辑」：查到一张已有的卡，最常想做的事是**补错写或补释义**
                  （用户原话：「查到它了，但我当初忘了记它错在哪」）。所以这一枚
                  直接打开同一个通用弹窗，不必先收起浮层再跑一趟设置页。
                  浮层不关：编辑完用户可以接着查下一条。
                -->
                <button
                  type="button"
                  class="lx-hit-edit"
                  title="编辑这条词条（补错写或释义）"
                  aria-label={`编辑「${card.term}」`}
                  data-lx-hit-edit={card.id}
                  onclick={() => openLexiconEdit(card)}
                >
                  <Icon name="pencil" size={10} />编辑
                </button>
              </div>
              {#if wrongFormsLabel(card)}
                <div class="lx-hit-wrong">
                  <span class="lx-hit-wrong-tag">错写</span>{wrongFormsLabel(card)}
                </div>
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
  /* 纯定位锚点：位置来自 App 根上那个 fixed 包裹层，这里只占 1×1 的实心盒子。
     `opacity: 0` + `pointer-events: none`（而不是 `display: none` / 0 尺寸）——
     后两者都会让 rect 归零，`PopoverControl` 会判定「触发器已卸载」并关掉面板。 */
  .lx-anchor {
    width: 1px;
    height: 1px;
    margin: 0;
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
    position: relative;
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
    /* 行尾要放「编辑」：不预留位置的话它会把 `キンキン` 挤得跟假名粘在一起
       （第一版截图里显示成「キンキンぎんぎん」）。 */
    padding-right: 42px;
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
    font-size: 10.5px;
    color: var(--ink-3);
  }
  /* 行尾「编辑」：**常驻**但压到最弱的墨色，Hover / 焦点才提亮。
     这里与设置页列表（Hover 才浮现）刻意不同：浮层是「顺手改一句」的场景，
     Hover 才出现的按钮在小浮层里基本等于没有（用户不会去悬停找它）。 */
  .lx-hit-edit {
    position: absolute;
    right: 2px;
    top: 2px;
    flex: 0 0 auto;
    display: inline-flex;
    align-items: center;
    gap: 3px;
    padding: 1px 5px;
    border: 0;
    border-radius: var(--rad-control);
    background: transparent;
    color: var(--ink-3);
    font-size: 10.5px;
    cursor: default;
    opacity: 0.5;
    transition: opacity var(--dur-fast) var(--ease);
  }
  .lx-hit:hover .lx-hit-edit,
  .lx-hit-edit:focus-visible {
    opacity: 1;
  }
  .lx-hit-edit:hover {
    background: var(--fill);
    color: var(--ink);
  }
  .lx-hit-wrong {
    font-size: 11px;
    color: var(--ink-3);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  /* 「错写」两字是标签，退到最弱的墨色；具体形态用次文字色，便于扫读 */
  .lx-hit-wrong-tag {
    margin-right: var(--sp-1);
    color: var(--ink-3);
    opacity: 0.72;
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
