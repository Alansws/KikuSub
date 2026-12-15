<script lang="ts">
  /**
   * 核对进度徽章（校对断点）。
   *
   * 隐喻：校对员停笔时把一支蓝铅笔横压在台本某一行下面。全片只有**一条**水位线。
   *
   * 三个动作**分开呈现**，各自只做一件事：
   *
   * - 徽章本体「第 N 句 · 时间码」= 跳回断点（⇧⌘B）；
   * - 铅笔 = **光标在哪，断点就放到哪**（⌘B）；按住 ⇧ 点它 = 往后推进一句；
   * - × = 清除断点。
   *
   * 2026-12-09 修 bug：铅笔以前只看「断点是否在当前选中句上」，没看光标与断点的
   * 前后关系 —— 光标停在两句之间的空隙里点一下会无脑 +1，连续点还会来回横跳。
   * 规则与纯计算现在都在 `lib/reviewBookmarkPlan.ts`（附单测），这里只渲染。
   *
   * 状态在 `app.bookmark`（服务端会话快照，随统一历史回滚），动作用
   * `lib/reviewBookmark.svelte.ts`。组件自己 import store，
   * 不给 `ReviewView.svelte` 增加行数预算（红线 11）。
   */
  import Icon from '../Icon.svelte';
  import { MacButton } from '../ui';
  import { app, play } from '../../lib/store.svelte';
  import { bookmarkLabel } from '../../lib/reviewBookmark';
  import { markHintFor as planHintFor } from '../../lib/reviewBookmarkPlan';
  import {
    clearBookmark,
    gotoBookmark,
    markBookmark,
    syncBookmarkCache,
  } from '../../lib/reviewBookmark.svelte';

  // 换片 / 撤销 / 标记之后把摘要同步进导入页用的 localStorage（只读缓存）。
  $effect(() => {
    void app.media?.path;
    void app.bookmark;
    syncBookmarkCache();
  });

  const label = $derived(bookmarkLabel(app.bookmark, undefined, app.cues));
  const hasBookmark = $derived(Boolean(app.bookmark && label));
  /** 铅笔这一次按下去会做什么（纯计算，含「已经在这里，不会动」的状态）。 */
  const hint = $derived(planHintFor(app.cues, app.bookmark, play.selected, play.time));
  const gotoHint = $derived({
    title: `跳回校对断点：${label}（⇧⌘B）。旁边的铅笔才是「更新 / 推进」`,
    ariaLabel: `跳回校对断点：${label}`,
  });
</script>

<div class="bk-wrap">
  {#if hasBookmark}
    <!--
      2026-12（§1.2 列表头右簇）：它**可点**（跳回断点），但原来是「只读蓝色状态
      胶囊」的长相 —— 没有跳转图标、hover 只换描边。现在补 `target` 跳转图标 +
      hover 浮起反馈，让它一眼看出是个能按的入口。高度仍是 20px，
      表头零额外高度约束不变（用户曾否决 26px 独立条）。
    -->
    <button
      class="bk-chip"
      onclick={() => gotoBookmark()}
      title={gotoHint.title}
      aria-label={gotoHint.ariaLabel}
    >
      <span class="bk-rule" aria-hidden="true"></span>
      <span class="bk-label">{label}</span>
      <span class="bk-jump" aria-hidden="true"><Icon name="target" size={9} /></span>
    </button>
    <!-- 铅笔 = 更新 / 推进（不跳回）；图标从徽章本体里独立出来，避免两件事共用一个热区 -->
    <MacButton
      variant="ghost"
      size="sm"
      icon
      class="bk-mark"
      onclick={(e) => void markBookmark(e.shiftKey)}
      title={hint.title}
      ariaLabel={hint.ariaLabel}
    >
      <Icon name="pencil" size={10} />
    </MacButton>
    <MacButton
      variant="ghost"
      size="sm"
      icon
      class="bk-clear"
      onclick={() => void clearBookmark()}
      title="清除校对断点（⌘Z 可撤回）"
      ariaLabel="清除校对断点"
    >
      <Icon name="close" size={9} />
    </MacButton>
  {:else}
    <MacButton
      variant="ghost"
      size="sm"
      icon
      class="bk-ghost"
      onclick={(e) => void markBookmark(e.shiftKey)}
      title={hint.title}
      ariaLabel={hint.ariaLabel}
    >
      <Icon name="pencil" size={11} />
    </MacButton>
  {/if}
</div>

<style>
  /* 2026-12-09 修 bug：这里原本是 `position:absolute; right:52px`，于是它完全
     脱离父级 `.hdr-tools` 的 flex 流——父级只量到疑难胶囊的宽度，断点徽章又被
     绝对定位钉在同一个右缘上，两者直接**叠在一起**（用户截图里小旗、铅笔、
     「2/2」糊成一团）。表头右端这一簇的定位归 `.hdr-tools` 统一管，这里只做
     流内的一格：宽高由内容决定，永远和左边的疑难胶囊并排、不重叠。 */
  .bk-wrap {
    position: relative;
    flex: 0 0 auto;
    display: flex;
    align-items: center;
    gap: 2px;
    z-index: 2;
  }
  .bk-wrap :global(.bk-ghost) {
    color: var(--ink-3);
    opacity: 0.68;
  }
  .bk-wrap :global(.bk-ghost:hover) {
    opacity: 1;
    background: var(--accent-soft);
    color: var(--accent);
  }
  /* 徽章 = 一枚**能按**的标签：蓝铅笔色的细线 + 句号位置 + 跳转图标。
     2026-12 补交互态：hover 时描边变实、底色提亮、整枚上浮 0.5px —— 与只读
     `Badge`（永不 hover、永不 cursor:pointer）在「遮住文字只看外形」时分开。 */
  .bk-chip {
    appearance: none;
    display: inline-flex;
    align-items: center;
    gap: 5px;
    height: 20px;
    padding: 0 6px 0 0;
    border: 1px solid var(--accent-line);
    border-radius: 10px;
    background: var(--accent-soft);
    color: var(--accent-text);
    font: inherit;
    font-size: var(--fs-label);
    line-height: 1;
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
    cursor: default;
    transition:
      border-color var(--dur-fast) var(--ease),
      background var(--dur-fast) var(--ease),
      transform var(--dur-fast) var(--ease);
  }
  .bk-chip:hover {
    border-color: var(--accent);
    background: color-mix(in srgb, var(--accent) 16%, transparent);
    transform: translateY(-0.5px);
  }
  .bk-chip:focus-visible {
    outline: 2px solid var(--accent-ring);
    outline-offset: 1px;
  }
  .bk-jump {
    display: inline-flex;
    align-items: center;
    opacity: 0.72;
  }
  .bk-chip:hover .bk-jump {
    opacity: 1;
  }
  .bk-rule {
    width: 3px;
    align-self: stretch;
    border-radius: 10px 0 0 10px;
    background: var(--accent);
  }
  .bk-label {
    font-family: var(--font-mono);
    letter-spacing: -0.01em;
  }
  /* 铅笔与 × 是 18px 的安静图标按钮：比徽章再低一档，只有悬停才浮起来。 */
  .bk-wrap :global(.bk-mark),
  .bk-wrap :global(.bk-clear) {
    width: 18px;
    height: 18px;
    border-radius: var(--rad-pill);
    color: var(--ink-3);
  }
  .bk-wrap :global(.bk-mark:hover),
  .bk-wrap :global(.bk-clear:hover) {
    background: var(--accent-soft);
    color: var(--accent);
  }
</style>
