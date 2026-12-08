<script lang="ts">
  /**
   * 核对进度徽章（校对断点）。
   *
   * 隐喻：校对员停笔时把一支蓝铅笔横压在台本某一行下面。全片只有**一条**水位线。
   *
   * 2026-12-08 起三个动作**分开呈现**，各自只做一件事（用户报障「再点铅笔又回到
   * 旧点」，那正是以前徽章本体同时承担跳回与更新造成的）：
   *
   * - 徽章本体「第 N 句 · 时间码」= 跳回断点（⇧⌘B）；
   * - 铅笔按钮 = 设置 / 更新到当前句 / 推进到下一句（⌘B，复用 `markBookmark()`）；
   * - × = 清除断点。
   *
   * 未设置时这里只留一枚 24px 铅笔按钮（几乎零占用）。
   *
   * 状态在 `app.bookmark`（服务端会话快照，随统一历史回滚），动作在
   * `lib/reviewBookmark.svelte.ts`，纯计算在 `lib/reviewBookmark.ts` /
   * `lib/reviewBookmarkActions.ts`。组件自己 import store，
   * 不给 `ReviewView.svelte` 增加行数预算（红线 11）。
   */
  import Icon from '../Icon.svelte';
  import { MacButton } from '../ui';
  import { app, play } from '../../lib/store.svelte';
  import { bookmarkLabel, resolveBookmarkIndex } from '../../lib/reviewBookmark';
  import { gotoHintFor, markHintFor } from '../../lib/reviewBookmarkActions';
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
  /** 断点是否就落在当前这一句（决定铅笔是「推进」还是「更新」）。 */
  const onCurrent = $derived(
    Boolean(app.bookmark) &&
      play.selected >= 0 &&
      resolveBookmarkIndex(app.cues, app.bookmark) === play.selected,
  );
  const hint = $derived(markHintFor(hasBookmark, onCurrent, play.selected));
  const gotoHint = $derived(gotoHintFor(label));
</script>

<div class="bk-wrap">
  {#if hasBookmark}
    <button
      class="bk-chip"
      onclick={() => gotoBookmark()}
      title={gotoHint.title}
      aria-label={gotoHint.ariaLabel}
    >
      <span class="bk-rule" aria-hidden="true"></span>
      <span class="bk-label">{label}</span>
    </button>
    <!-- 铅笔 = 更新 / 推进（不跳回）；图标从徽章本体里独立出来，避免两件事共用一个热区 -->
    <MacButton
      variant="ghost"
      size="sm"
      icon
      class="bk-mark"
      onclick={() => void markBookmark()}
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
      onclick={() => void markBookmark()}
      title={hint.title}
      ariaLabel={hint.ariaLabel}
    >
      <Icon name="pencil" size={11} />
    </MacButton>
  {/if}
</div>

<style>
  .bk-wrap {
    position: absolute;
    right: 52px;
    top: 50%;
    transform: translateY(-50%);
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
  /* 徽章 = 一枚安静的标签：蓝铅笔色的细线 + 句号位置，不抢「当前句」的朱线。 */
  .bk-chip {
    appearance: none;
    display: inline-flex;
    align-items: center;
    gap: 5px;
    height: 20px;
    padding: 0 7px 0 0;
    border: 1px solid var(--accent-line);
    border-radius: 10px;
    background: var(--accent-soft);
    color: var(--accent-text);
    font: inherit;
    font-size: 10.5px;
    line-height: 1;
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
    cursor: pointer;
  }
  .bk-chip:hover {
    border-color: var(--accent);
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
