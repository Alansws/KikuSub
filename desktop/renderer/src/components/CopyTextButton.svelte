<script lang="ts">
  /**
   * 轻量「复制」按钮：写系统剪贴板并给出短暂反馈。
   *
   * 统一复用 `IconButton` / `MacButton size="sm"`（24px 命中区），不再手写 22px 散装按钮。
   */
  import { onDestroy } from 'svelte';
  import Icon from './Icon.svelte';
  import { IconButton, MacButton } from './ui';

  let {
    text,
    compact = false,
    iconOnly = false,
    title = '复制这段文本到剪贴板',
  }: { text: string; compact?: boolean; iconOnly?: boolean; title?: string } = $props();

  let state = $state<'idle' | 'copied' | 'failed'>('idle');
  let timer: ReturnType<typeof setTimeout> | null = null;

  function clearTimer() {
    if (timer !== null) {
      clearTimeout(timer);
      timer = null;
    }
  }

  async function copy() {
    const value = String(text ?? '');
    if (!value) return;
    try {
      if (window.kikusub?.writeClipboard) {
        const ok = await window.kikusub.writeClipboard(value);
        if (ok === false) throw new Error('剪贴板写入失败');
      } else if (navigator.clipboard) {
        await navigator.clipboard.writeText(value);
      } else {
        throw new Error('当前环境没有剪贴板');
      }
      state = 'copied';
    } catch {
      state = 'failed';
    }
    clearTimer();
    timer = setTimeout(() => {
      state = 'idle';
      timer = null;
    }, 1500);
  }

  const label = $derived(
    state === 'copied'
      ? '已复制'
      : state === 'failed'
        ? '复制失败，可手动划选文本后按 ⌘C'
        : title,
  );

  onDestroy(clearTimer);
</script>

{#if iconOnly}
  <IconButton
    class="copy icon-only"
    variant="ghost"
    size="sm"
    {label}
    disabled={!text}
    onclick={copy}
  >
    <Icon name={state === 'copied' ? 'check' : 'copy'} size={12} />
  </IconButton>
{:else}
  <MacButton
    class="copy {compact ? 'compact' : ''}"
    variant="ghost"
    size="sm"
    disabled={!text}
    title={label}
    ariaLabel={state === 'copied' ? '已复制' : title}
    onclick={copy}
  >
    <Icon name={state === 'copied' ? 'check' : 'copy'} size={12} />
    <span>{state === 'copied' ? '已复制' : state === 'failed' ? '复制失败' : '复制'}</span>
  </MacButton>
{/if}
