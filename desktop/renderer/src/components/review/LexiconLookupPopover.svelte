<script lang="ts">
  /**
   * 个人词库速查浮层（`⌘⇧Y`）。
   *
   * 它解决的是「我隐约记得那个音」：**随时可弹、不切页、不动当前句**——
   * 这才是它与收录面板的分工。2026-12-11 起它只展示三件事：词条 / 罗马音 /
   * 我的中文释义，外加「编辑」与「+ 收录当前句」。分类徽章、假名、错写、注入开关
   * 全部退出这个浮层（词库已回归「词汇本」）。
   *
   * 形态是 `PopoverControl`（`portal` 到 body）：没有遮罩、不抢焦点，可一边听一边翻。
   * 搜索口径只有后端一份（`POST /api/lexicon/search`）。
   */
  import { tick } from 'svelte';
  import Icon from '../Icon.svelte';
  import { MacButton, PopoverControl } from '../ui';
  import {
    captureFromLookup,
    closeLexiconLookup,
    lexicon,
    openLexiconEdit,
    readingLabel,
    searchLexicon,
  } from '../../lib/lexicon.svelte';
  import { app, play } from '../../lib/store.svelte';
  import { portal } from '../../lib/portal';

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

  // 打开即把光标落进输入框：portal 先把面板移入 body，tick + rAF 后再聚焦定位才稳。
  $effect(() => {
    if (!lexicon.lookupOpen) return;
    let cancelled = false;
    let raf = 0;
    void tick().then(() => {
      if (cancelled) return;
      raf = requestAnimationFrame(() => {
        if (cancelled || !queryEl) return;
        queryEl.focus({ preventScroll: true });
        if (queryEl.value) queryEl.select();
      });
    });
    return () => {
      cancelled = true;
      if (raf) cancelAnimationFrame(raf);
    };
  });

  /** 当前句摘要：底部「+ 收录当前句」按钮的提示。 */
  const cueLabel = $derived.by(() => {
    const cue = app.cues[play.selected];
    if (!cue) return '当前没有选中句';
    const text = cue.text.length > 18 ? `${cue.text.slice(0, 18)}…` : cue.text;
    return `第 ${play.selected + 1} 句「${text}」`;
  });
</script>

{#if lexicon.lookupOpen}
  <!-- 速查是「临时盖过当前页面」的搜索态：加一层轻遮罩聚焦浮层，点击遮罩即关闭。
       普通锚定菜单不加遮罩；这里 z-index 270 低于 PopoverControl 的 280。 -->
  <button
    type="button"
    class="lookup-scrim"
    use:portal
    tabindex="-1"
    aria-label="关闭词库速查"
    onclick={closeLexiconLookup}
  ></button>
{/if}

<PopoverControl
  bind:open={lexicon.lookupOpen}
  align="center"
  width={440}
  ariaLabel="个人词库速查"
  onclose={closeLexiconLookup}
>
  <!-- 触发器是一枚纯定位锚点（1×1、透明、不进 Tab 序、不进读屏树）。
       它必须非零尺寸：`PopoverControl` 用 `getBoundingClientRect()` 定位，
       0×0 会被判定成「触发器已卸载」并立刻关掉面板（实测踩过）。 -->
  {#snippet trigger({ toggle })}
    <button
      type="button"
      class="lex-anchor"
      tabindex="-1"
      aria-hidden="true"
      title=""
      onclick={toggle}
      data-lx-anchor
    ></button>
  {/snippet}

  {#snippet children({ close })}
    <div class="lookup" role="dialog" aria-label="个人词库速查">
      <header class="lookup-head">
        <div class="lookup-title">
          <Icon name="book" size={12} />
          <span>个人词库</span>
          <span class="lookup-count">{lexicon.lookupBusy ? '搜索中…' : `${lexicon.lookupTotal} 张`}</span>
        </div>
        <MacButton variant="ghost" size="sm" icon ariaLabel="关闭" title="关闭词库速查" onclick={close}>
          <Icon name="close" size={11} />
        </MacButton>
      </header>

      <div class="lookup-search">
        <Icon name="search" size={11} />
        <input
          bind:this={queryEl}
          value={lexicon.lookupQuery}
          placeholder="搜日语、罗马音、释义（例：te manko / 耳元）"
          aria-label="搜索个人词库"
          data-lx-query
          autocomplete="off"
          spellcheck="false"
          oninput={(e) => onInput(e.currentTarget.value)}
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
            class="clear"
            title="清空"
            aria-label="清空搜索"
            onclick={() => {
              void searchLexicon('');
            }}
          >
            <Icon name="close" size={10} />
          </button>
        {/if}
      </div>

      <div class="lookup-list">
        {#if !lexicon.lookupItems.length}
          <div class="lookup-empty">
            {lexicon.lookupQuery
              ? `没有匹配「${lexicon.lookupQuery}」的词条`
              : '词库还是空的：在核对台右键「收入个人词库」记第一条'}
          </div>
        {:else}
          {#each lexicon.lookupItems as card (card.id)}
            <button
              type="button"
              class="hit"
              title="点击编辑这条词条"
              onclick={() => openLexiconEdit(card)}
            >
              <span class="hit-main">
                <span class="hit-term">{card.term}</span>
                {#if readingLabel(card)}
                  <span class="hit-romaji mono">{readingLabel(card)}</span>
                {/if}
                {#if card.meaning?.trim()}
                  <span class="hit-meaning">{card.meaning}</span>
                {/if}
              </span>
              <Icon name="pencil" size={10} />
            </button>
          {/each}
        {/if}
      </div>

      <footer class="lookup-foot">
        <span class="foot-note">{cueLabel}</span>
        <MacButton size="sm" variant="primary" onclick={() => captureFromLookup()}>
          收录当前句
        </MacButton>
      </footer>
    </div>
  {/snippet}
</PopoverControl>

<style>
  .lookup-scrim {
    position: fixed;
    inset: 0;
    z-index: 270;
    border: 0;
    padding: 0;
    margin: 0;
    background: color-mix(in srgb, var(--scrim) 58%, transparent);
    backdrop-filter: blur(1.5px);
    -webkit-backdrop-filter: blur(1.5px);
    cursor: default;
    animation: lookupScrimIn 140ms var(--ease) both;
  }
  @keyframes lookupScrimIn {
    from {
      opacity: 0;
    }
  }
  .lex-anchor {
    display: block;
    width: 1px;
    height: 1px;
    padding: 0;
    border: 0;
    background: transparent;
    opacity: 0;
    pointer-events: none;
  }

  .lookup {
    width: 100%;
    display: flex;
    flex-direction: column;
    max-height: min(520px, 70vh);
  }
  .lookup-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
    padding: var(--sp-1) var(--sp-1) 6px 10px;
  }
  .lookup-title {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-size: 12px;
    font-weight: 600;
    color: var(--ink-2);
  }
  .lookup-count {
    font-family: var(--font-mono);
    font-size: var(--fs-label);
    font-weight: 400;
    color: var(--ink-3);
  }
  .lookup-search {
    display: flex;
    align-items: center;
    gap: 6px;
    margin: 0 var(--sp-2) 6px;
    padding: 0 var(--sp-2);
    height: var(--ctl-h);
    border-radius: var(--rad-control);
    border: 1px solid var(--well-line);
    background: var(--input-bg);
    box-shadow: var(--input-shadow);
    color: var(--ink-3);
    transition:
      background var(--dur-fast) var(--ease),
      border-color var(--dur-fast) var(--ease),
      box-shadow var(--dur-fast) var(--ease);
  }
  .lookup-search:hover {
    background: var(--input-bg-hover);
  }
  .lookup-search:focus-within {
    background: var(--input-bg-focus);
    border-color: var(--accent-ui);
    box-shadow: 0 0 0 3px var(--accent-soft);
    color: var(--ink-2);
  }
  .lookup-search input {
    flex: 1;
    min-width: 0;
    appearance: none;
    border: 0;
    background: transparent;
    outline: none;
    font: inherit;
    font-size: 12px;
    color: var(--ink);
    user-select: text;
    caret-color: var(--accent-ui);
  }
  .lookup-search input::placeholder {
    color: var(--ink-3);
  }
  .clear {
    appearance: none;
    border: 0;
    background: transparent;
    padding: 2px;
    display: grid;
    place-items: center;
    color: var(--ink-3);
    border-radius: 50%;
  }
  .clear:hover {
    color: var(--ink);
    background: var(--fill);
  }

  .lookup-list {
    flex: 1;
    min-height: 0;
    overflow-y: auto;
    padding: 0 var(--sp-1);
    display: flex;
    flex-direction: column;
    gap: 1px;
  }
  .lookup-empty {
    padding: 22px var(--sp-3);
    text-align: center;
    font-size: 11.5px;
    line-height: 1.6;
    color: var(--ink-3);
  }
  .hit {
    appearance: none;
    border: 0;
    background: transparent;
    width: 100%;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
    padding: 7px var(--sp-2);
    border-radius: 7px;
    font: inherit;
    text-align: left;
    color: var(--ink-3);
    cursor: default;
  }
  .hit:hover {
    background: var(--fill);
    color: var(--ink-2);
  }
  .hit-main {
    display: flex;
    align-items: baseline;
    flex-wrap: wrap;
    gap: var(--sp-1) var(--sp-2);
    min-width: 0;
  }
  .hit-term {
    font-family: var(--font-cue);
    font-size: 14px;
    color: var(--ink);
  }
  .hit-romaji {
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .hit-meaning {
    font-size: 11.5px;
    color: var(--ink-2);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .mono {
    font-family: var(--font-mono);
  }

  .lookup-foot {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
    margin-top: 6px;
    padding: var(--sp-2) var(--sp-2) 2px;
    border-top: 0.5px solid var(--line-2);
  }
  .foot-note {
    font-size: var(--fs-label);
    color: var(--ink-3);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
</style>
