<script lang="ts">
  /**
   * 统一的行内提示条（信息 / 警告 / 危险 / 成功）：图标 + 语义色 + 一句话。
   *
   * 页面与弹窗不再各自拼一套 `.inline-warn` / `.err-bar` / `.log-warn`；
   * 语义色统一走 `--fill` / `--warn-soft` / `--danger-soft` / `--success-soft`。
   */
  import type { Snippet } from 'svelte';
  import Icon from '../Icon.svelte';

  let {
    tone = 'info' as 'info' | 'warn' | 'danger' | 'success',
    icon = '',
    class: extraClass = '',
    children,
    ...rest
  }: {
    tone?: 'info' | 'warn' | 'danger' | 'success';
    icon?: string;
    class?: string;
    children?: Snippet;
  } & Record<string, unknown> = $props();

  const iconName = $derived(icon || (tone === 'danger' || tone === 'warn' ? 'warn' : 'info'));
</script>

<div class="note-box {tone} {extraClass}" {...rest}>
  <span class="note-icon"><Icon name={iconName} size={13} /></span>
  <div class="note-body">{@render children?.()}</div>
</div>
