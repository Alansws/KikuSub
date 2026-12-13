<script lang="ts">
  import type { Snippet } from 'svelte';
  import { CheckBox, MacButton } from '../ui';

  let {
    applyLabel,
    accepted = 0,
    changed = 0,
    busy = false,
    requireAccepted = true,
    invalid = false,
    changedOnly = true,
    showChangedOnly = true,
    showSelectAll = true,
    applyDisabled = false,
    applyTitle = '',
    onChangedOnly = () => {},
    onAll = () => {},
    onApply,
    summary,
    extra,
  }: {
    applyLabel: string;
    accepted?: number;
    changed?: number;
    busy?: boolean;
    requireAccepted?: boolean;
    invalid?: boolean;
    changedOnly?: boolean;
    showChangedOnly?: boolean;
    showSelectAll?: boolean;
    applyDisabled?: boolean;
    applyTitle?: string;
    onChangedOnly?: (value: boolean) => void;
    onAll?: (value: boolean) => void;
    onApply: () => void;
    summary?: Snippet;
    extra?: Snippet;
  } = $props();
</script>

<div class="aiw-applybar">
  {#if summary}
    {@render summary()}
  {:else if invalid}
    <!-- 2026-12-14 T7：这里原来是红色 `.danger` 一行「已失效 · 请先重新生成」，
         和顶栏那条红底失效条重复喊同一件事。现在只留一句中性灰字，说清「怎么办」，
         按钮本身保持 disabled——用户直接重来，不用先处理一条报错。 -->
    <span class="aiw-applybar-note">原字幕已变动，请重新生成或重新粘贴后再写入</span>
  {:else}
    <span class="aiw-hint">
      ⌘Z 一次整批退回{changed ? ` · 改动 ${changed}` : ''}{accepted && requireAccepted
        ? ` · 采纳 ${accepted}`
        : ''}
    </span>
  {/if}
  <div class="aiw-spacer"></div>
  {#if showChangedOnly}
    <label class="aiw-check">
      <CheckBox
        checked={changedOnly}
        ariaLabel="只看改动"
        onclick={() => onChangedOnly(!changedOnly)}
      />
      只看改动
    </label>
  {/if}
  {#if showSelectAll}
    <MacButton variant="ghost" size="sm" onclick={() => onAll(true)}>全选</MacButton>
    <MacButton variant="ghost" size="sm" onclick={() => onAll(false)}>全不选</MacButton>
  {/if}
  {@render extra?.()}
  <MacButton
    variant="primary"
    size="md"
    onclick={onApply}
    disabled={invalid || busy || applyDisabled || (requireAccepted && accepted === 0)}
    title={applyTitle ||
      (invalid
        ? '原字幕已变动：重新生成或重新粘贴后才能写入'
        : '只应用「已采纳且确有差异」的条目；⌘Z 一次全退')}
  >
    {busy ? '应用中…' : applyLabel}
  </MacButton>
</div>

<style>
  .aiw-applybar-note {
    font-size: 12px;
    line-height: 18px;
    /* 中性灰：这是「提示」不是「报错」，红色留给真正需要中断操作的问题。 */
    color: var(--ink-3);
  }
</style>
