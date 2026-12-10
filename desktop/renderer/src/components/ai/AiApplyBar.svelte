<script lang="ts">
  import type { Snippet } from 'svelte';
  import { MacButton } from '../ui';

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
    <span class="aiw-applybar-note danger">已失效 · 请先重新生成</span>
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
      <input
        type="checkbox"
        checked={changedOnly}
        onchange={(event) => onChangedOnly(event.currentTarget.checked)}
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
        ? '源文本已变化：重新生成或重新粘贴后才能应用'
        : '只应用「已采纳且确有差异」的条目；⌘Z 一次全退')}
  >
    {busy ? '应用中…' : applyLabel}
  </MacButton>
</div>

<style>
  .aiw-applybar-note {
    font-size: 12px;
    line-height: 18px;
  }
  .aiw-applybar-note.danger {
    color: var(--danger);
  }
</style>
