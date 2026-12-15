<script lang="ts">
  /**
   * 告警横幅单槽（K-3 §2.3.4）。
   *
   * 三页原来把 4–5 条 aiw-banner 垂直堆叠，内部术语连篇，表格每多一条就被推 31px。
   * 这里只显示**优先级最高的一条**，其余收进「详情 N 条」；文案由调用方给，
   * 统一说人话 + 动作导向（更新建议 / 定位 / 丢弃 / 重新定计划…）。
   *
   * 2026-12 4D：润色 / 翻译改用 `variant="inline"` 的行内轻提示条——去掉整条
   * 高饱和底色，只留发丝线与语义色图标；快捷链接（只看改动 / 回退）仍走 actions。
   *
   * 用法：把三页原来的 `{#snippet banners()}` 内容换成若干 `<StatusItem>` 风格的
   * `items` 数组；每条 `{ tone, text, actions?, detail? }`。
   */
  import type { Snippet } from 'svelte';
  import Icon from '../Icon.svelte';
  import { PopoverControl } from '../ui';

  export interface StatusItem {
    id: string;
    /** 越小越优先：0=错误/失效，1=需要动作，2=信息提示。 */
    level?: number;
    tone?: 'err' | 'warn' | 'info';
    text: string;
    /** 横幅右侧 1–2 个动作按钮（主按钮放第一个）。 */
    actions?: Snippet;
    /** 收进详情面板里的补充说明；不写就只显示原文。 */
    detail?: string;
  }

  let {
    items = [],
    actions = undefined,
    variant = 'banner' as 'banner' | 'inline',
  }: {
    items?: StatusItem[];
    actions?: Snippet;
    variant?: 'banner' | 'inline';
  } = $props();

  const sorted = $derived([...items].sort((a, b) => (a.level ?? 2) - (b.level ?? 2)));
  const primary = $derived(sorted[0] ?? null);
  const rest = $derived(sorted.slice(1));
</script>

{#if primary}
  <div
    class="status-strip aiw-banner {primary.tone ?? 'warn'}"
    class:is-inline={variant === 'inline'}
    role="status"
  >
    <span class="status-ico"><Icon name={primary.tone === 'err' || primary.tone === 'warn' ? 'warn' : 'info'} size={12} /></span>
    <span class="status-text">{primary.text}</span>
    {#if primary.actions}{@render primary.actions()}{/if}
    {#if rest.length}
      <div class="spacer"></div>
      <PopoverControl align="right" width={380} ariaLabel="其余提示">
        {#snippet trigger({ toggle })}
          <button type="button" class="aiw-link" onclick={toggle}>详情 {rest.length} 条</button>
        {/snippet}
        {#snippet children()}
          <div class="status-details">
            {#each rest as item (item.id)}
              <div class="status-detail {item.tone ?? 'warn'}">
                <span>{item.text}</span>
                {#if item.detail}<span class="status-detail-note">{item.detail}</span>{/if}
                {#if item.actions}<div class="status-detail-actions">{@render item.actions()}</div>{/if}
              </div>
            {/each}
          </div>
        {/snippet}
      </PopoverControl>
    {/if}
    {#if actions}{@render actions()}{/if}
  </div>
{/if}

<style>
  .status-strip { display: flex; align-items: center; gap: var(--sp-2); min-height: 31px; }
  .status-ico { display: inline-flex; align-items: center; flex: 0 0 auto; }
  .status-text { min-width: 0; overflow: hidden; text-overflow: ellipsis; }
  .spacer { flex: 1; }
  .status-details { display: flex; flex-direction: column; gap: var(--sp-2); padding: var(--sp-2); }
  .status-detail { display: flex; flex-direction: column; gap: 2px; font-size: 12px; line-height: 1.5; }
  .status-detail.err { color: var(--danger); }
  .status-detail.warn { color: var(--warn); }
  .status-detail.info { color: var(--accent-text); }
  .status-detail-note { color: var(--ink-3); font-size: 11px; }
  .status-detail-actions { display: flex; gap: var(--sp-2); }
</style>
