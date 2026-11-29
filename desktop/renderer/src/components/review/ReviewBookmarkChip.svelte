<script lang="ts">
  /**
   * 核对进度徽章（校对断点）。
   *
   * 隐喻：校对员停笔时把一支蓝铅笔横压在台本某一行下面。全片只有**一条**水位线，
   * 未设置时这里只留一枚 24px 的铅笔按钮（几乎零占用）；设置后显示
   * 「第 N 句 · 时间码」，点一下跳回、点 × 清除。
   *
   * 状态在 `app.bookmark`（服务端会话快照，随统一历史回滚），动作在
   * `lib/reviewBookmark.svelte.ts`，纯计算在 `lib/reviewBookmark.ts`。
   * 组件自己 import store，不给 `ReviewView.svelte` 增加行数预算（红线 11）。
   */
  import Icon from '../Icon.svelte';
  import { app } from '../../lib/store.svelte';
  import { bookmarkLabel } from '../../lib/reviewBookmark';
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

  const label = $derived(bookmarkLabel(app.bookmark));
  const hint = $derived(
    app.bookmark
      ? `校对断点：${label}。点击跳回（⇧⌘B）；⌘B 重新标记 / 推进到下一句`
      : `标记校对断点（⌘B）：把当前这一句记成全片的校对进度水位线`,
  );
</script>

<div class="bk-wrap">
  {#if app.bookmark}
    <button
      class="bk-chip"
      onclick={() => gotoBookmark()}
      title={hint}
      aria-label={`跳回校对断点：${label}`}
    >
      <span class="bk-rule" aria-hidden="true"></span>
      <Icon name="pencil" size={10} />
      <span class="bk-label">{label}</span>
    </button>
    <button
      class="bk-clear"
      onclick={() => void clearBookmark()}
      title="清除校对断点（⌘Z 可撤回）"
      aria-label="清除校对断点"
    >
      <Icon name="close" size={9} />
    </button>
  {:else}
    <button
      class="bk-ghost"
      onclick={() => void markBookmark()}
      title={hint}
      aria-label="标记校对断点"
    >
      <Icon name="pencil" size={11} />
    </button>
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
  .bk-ghost {
    appearance: none;
    border: 0;
    background: transparent;
    color: var(--ink-3);
    width: 24px;
    height: 24px;
    padding: 0;
    border-radius: var(--rad-control);
    display: grid;
    place-items: center;
    cursor: default;
    opacity: 0.62;
    transition: opacity var(--dur-fast) var(--ease), background var(--dur-fast) var(--ease);
  }
  .bk-ghost:hover {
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
    cursor: default;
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
  .bk-clear {
    appearance: none;
    border: 0;
    background: transparent;
    color: var(--ink-3);
    width: 16px;
    height: 16px;
    padding: 0;
    display: grid;
    place-items: center;
    border-radius: 50%;
    cursor: default;
  }
  .bk-clear:hover {
    background: var(--line);
    color: var(--ink);
  }
</style>
