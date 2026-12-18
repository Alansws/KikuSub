<script lang="ts">
  import Icon from '../Icon.svelte';
  import IconButton from './IconButton.svelte';
  import { splitMiddlePath } from '../../lib/formatPath';

  let {
    path = '',
    placeholder = '—',
    variant = 'well',
    kind = 'dir',
    mono = undefined,
    copyable = false,
    onOpen = undefined,
    openLabel = '在访达中显示',
  }: {
    path?: string;
    placeholder?: string;
    variant?: 'well' | 'inline';
    kind?: 'dir' | 'file' | 'command';
    mono?: boolean;
    copyable?: boolean;
    onOpen?: () => void;
    openLabel?: string;
  } = $props();

  let copied = $state(false);
  let copyTimer: ReturnType<typeof setTimeout> | null = null;

  const isMono = $derived(mono !== undefined ? mono : variant === 'well' || kind === 'command');
  const raw = $derived((path ?? '').trim());
  const parts = $derived(
    kind === 'command'
      ? { isPath: false, full: raw, contracted: raw, prefix: '', tail: raw }
      : splitMiddlePath(raw),
  );
  const iconName = $derived(kind === 'command' ? 'terminal' : kind === 'file' ? 'file' : 'folder');

  async function doCopy(e: MouseEvent) {
    e.stopPropagation();
    if (!raw) return;
    try {
      if (typeof window !== 'undefined' && typeof window.kikusub?.writeClipboard === 'function') {
        await window.kikusub.writeClipboard(raw);
      } else if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(raw);
      }
      copied = true;
      if (copyTimer) clearTimeout(copyTimer);
      copyTimer = setTimeout(() => {
        copied = false;
        copyTimer = null;
      }, 1600);
    } catch {
      // 忽略剪贴板权限异常
    }
  }

  function handleOpen(e: MouseEvent) {
    e.stopPropagation();
    onOpen?.();
  }
</script>

{#if !raw}
  <span class="path-empty" class:well={variant === 'well'}>{placeholder}</span>
{:else if kind === 'command'}
  <div class="path-well path-command" title={raw}>
    <span class="path-icon"><Icon name="terminal" size={12} /></span>
    <code class="path-cmd-text">{raw}</code>
    {#if copyable}
      <div class="path-actions">
        <IconButton label={copied ? '已复制命令' : '复制命令'} onclick={doCopy}>
          <Icon name={copied ? 'check' : 'copy'} size={12} />
        </IconButton>
      </div>
    {/if}
  </div>
{:else if variant === 'well'}
  <div
    class="path-well"
    class:is-mono={isMono}
    class:is-clickable={Boolean(onOpen)}
    title={parts.full}
    onclick={onOpen ? handleOpen : undefined}
    role={onOpen ? 'button' : undefined}
    tabindex={onOpen ? 0 : undefined}
    onkeydown={onOpen ? (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onOpen(); } } : undefined}
  >
    <span class="path-icon"><Icon name={iconName} size={12} /></span>
    <span class="path-text" class:is-mono={isMono}>
      {#if parts.prefix}
        <span class="path-prefix">{parts.prefix}</span>
      {/if}
      <span class="path-tail">{parts.tail}</span>
    </span>
    {#if copyable || onOpen}
      <div class="path-actions">
        {#if copyable}
          <IconButton label={copied ? '已复制路径' : '复制路径'} onclick={doCopy}>
            <Icon name={copied ? 'check' : 'copy'} size={12} />
          </IconButton>
        {/if}
        {#if onOpen}
          <IconButton label={openLabel} onclick={handleOpen}>
            <Icon name="folder" size={12} />
          </IconButton>
        {/if}
      </div>
    {/if}
  </div>
{:else}
  <div class="path-inline" class:is-mono={isMono} title={parts.full}>
    <span class="path-text" class:is-mono={isMono}>
      {#if parts.prefix}
        <span class="path-prefix">{parts.prefix}</span>
      {/if}
      <span class="path-tail">{parts.tail}</span>
    </span>
    {#if copyable || onOpen}
      <div class="path-actions">
        {#if copyable}
          <IconButton label={copied ? '已复制路径' : '复制路径'} onclick={doCopy}>
            <Icon name={copied ? 'check' : 'copy'} size={12} />
          </IconButton>
        {/if}
        {#if onOpen}
          <IconButton label={openLabel} onclick={handleOpen}>
            <Icon name="folder" size={12} />
          </IconButton>
        {/if}
      </div>
    {/if}
  </div>
{/if}

<style>
  .path-empty {
    font-size: var(--fs-label);
    color: var(--ink-3);
  }
  .path-empty.well {
    display: flex;
    align-items: center;
    width: 100%;
    min-height: 28px;
    padding: var(--sp-1) var(--sp-2);
    border-radius: var(--rad-control);
    background: var(--fill);
    border: 0.5px solid var(--line);
    box-sizing: border-box;
  }
  .path-well {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    width: 100%;
    min-height: 28px;
    padding: var(--sp-1) var(--sp-2);
    border-radius: var(--rad-control);
    background: var(--fill);
    border: 0.5px solid var(--line);
    box-sizing: border-box;
    min-width: 0;
  }
  .path-well.is-clickable {
    cursor: default;
    transition: border-color var(--dur-fast) var(--ease);
  }
  .path-well.is-clickable:hover {
    border-color: var(--line-2);
  }
  .path-inline {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    flex: 1 1 180px;
    min-width: 0;
  }
  .path-icon {
    display: inline-flex;
    align-items: center;
    flex: 0 0 auto;
    color: var(--ink-3);
  }
  .path-text {
    display: flex;
    align-items: center;
    flex: 1 1 auto;
    min-width: 0;
    font-size: var(--fs-label);
    color: var(--ink-2);
    line-height: 18px;
  }
  .path-text.is-mono {
    font-family: var(--font-mono);
    font-size: var(--fs-mono);
  }
  .path-prefix {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    min-width: 0;
  }
  .path-tail {
    flex: 0 0 auto;
    white-space: nowrap;
    color: var(--ink);
  }
  .path-cmd-text {
    flex: 1 1 auto;
    min-width: 0;
    overflow-x: auto;
    white-space: nowrap;
    font-family: var(--font-mono);
    font-size: var(--fs-mono);
    color: var(--ink);
    user-select: all;
  }
  .path-actions {
    display: inline-flex;
    align-items: center;
    flex: 0 0 auto;
    gap: 2px;
  }
</style>
