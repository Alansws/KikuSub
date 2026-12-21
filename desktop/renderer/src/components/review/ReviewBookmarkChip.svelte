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
    <div class="bk-group">
      <button
        type="button"
        class="bk-chip"
        onclick={() => gotoBookmark()}
        title={gotoHint.title}
        aria-label={gotoHint.ariaLabel}
      >
        <span class="bk-jump" aria-hidden="true"><Icon name="target" size={10} /></span>
        <span class="bk-label">{label}</span>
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
    </div>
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
    z-index: 2;
  }
  .bk-wrap :global(.bk-ghost) {
    width: 20px;
    height: 20px;
    border-radius: var(--rad-control);
    color: var(--ink-3);
    opacity: 0.68;
  }
  .bk-wrap :global(.bk-ghost:hover:not(:disabled)) {
    opacity: 1;
    background: var(--accent-soft);
    color: var(--accent);
  }
  .bk-group {
    height: 20px;
    border-radius: var(--rad-control);
    border: 1px solid var(--line-2);
    background: var(--surface);
    overflow: hidden;
    display: inline-flex;
    align-items: stretch;
  }
  /* 徽章 = 分段组合条左段：目标图标 + 等宽位置读数，无外框与圆角。 */
  .bk-chip {
    appearance: none;
    display: inline-flex;
    align-items: center;
    gap: 5px;
    height: 100%;
    padding: 0 7px 0 6px;
    border: 0;
    border-radius: 0;
    background: transparent;
    color: var(--accent-text);
    font: inherit;
    font-size: var(--fs-label);
    line-height: 1;
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
    cursor: default;
    transition: background var(--dur-fast) var(--ease);
  }
  .bk-chip:hover {
    background: var(--accent-soft);
  }
  .bk-chip:focus-visible {
    outline: 2px solid var(--accent-ring);
    outline-offset: -2px;
  }
  .bk-jump {
    display: inline-flex;
    align-items: center;
    color: var(--accent);
  }
  .bk-label {
    font-family: var(--font-mono);
    letter-spacing: -0.01em;
  }
  .bk-wrap .bk-group :global(.bk-mark),
  .bk-wrap .bk-group :global(.bk-clear) {
    height: 100%;
    width: 20px;
    border-radius: 0;
    border: 0;
    border-left: 1px solid var(--line);
    color: var(--ink-3);
  }
  .bk-wrap .bk-group :global(.bk-mark:active),
  .bk-wrap .bk-group :global(.bk-clear:active) {
    transform: none;
  }
  .bk-wrap .bk-group :global(.bk-mark:hover:not(:disabled)) {
    background: var(--accent-soft);
    color: var(--accent);
  }
  .bk-wrap .bk-group :global(.bk-clear:hover:not(:disabled)) {
    background: var(--fill);
    color: var(--ink);
  }
</style>
