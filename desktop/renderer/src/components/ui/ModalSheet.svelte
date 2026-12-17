<script lang="ts">
  import type { Snippet } from 'svelte';
  import Icon from '../Icon.svelte';

  let {
    open = $bindable(false),
    title,
    subtitle = '',
    width = 460,
    maxHeight = 'min(82vh, 720px)',
    closeOnBackdrop = true,
    /**
     * 内容区自己正在接管 Esc 时返回 true（2026-12-11 · Wave 3）。
     *
     * 快捷键面板录制新组合时，Esc 应该只取消录制而不是关掉整个面板。窗口级
     * 捕获监听按注册顺序执行，弹窗的 Esc 处理器总比面板内后注册的处理器先跑，
     * 所以这里要显式让位——否则用户每按一次 Esc 就丢掉整个面板。
     */
    escapeGuard = undefined,
    onclose = undefined,
    children = undefined,
    footer = undefined,
  }: {
    open?: boolean;
    title: string;
    subtitle?: string;
    width?: number;
    maxHeight?: string;
    closeOnBackdrop?: boolean;
    escapeGuard?: () => boolean;
    onclose?: () => void;
    children?: Snippet;
    footer?: Snippet;
  } = $props();

  function close() {
    if (!open) return;
    open = false;
    onclose?.();
  }

  $effect(() => {
    if (!open) return;
    const onKeydown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        if (escapeGuard?.()) return;
        e.stopPropagation();
        e.preventDefault();
        close();
      }
    };
    window.addEventListener('keydown', onKeydown, true);
    return () => window.removeEventListener('keydown', onKeydown, true);
  });
</script>

{#if open}
  <div class="ui-sheet-backdrop" role="presentation">
    <button
      type="button"
      class="ui-sheet-scrim"
      tabindex="-1"
      aria-label="关闭窗口"
      onclick={() => {
        if (closeOnBackdrop) close();
      }}
    ></button>

    <div
      class="ui-sheet"
      style:width="min({width}px, calc(100vw - var(--sp-8)))"
      style:max-height={maxHeight}
      role="dialog"
      aria-modal="true"
      aria-label={title}
    >
      <header class="ui-sheet-head">
        <div class="ui-sheet-titles">
          <h2 class="ui-sheet-title">{title}</h2>
          {#if subtitle}
            <p class="ui-sheet-sub">{subtitle}</p>
          {/if}
        </div>
        <button
          type="button"
          class="ui-sheet-close"
          aria-label="关闭"
          onclick={close}
        >
          <Icon name="close" size={12} />
        </button>
      </header>

      <div class="ui-sheet-body-wrap">
        <div class="ui-sheet-body">
          {@render children?.()}
        </div>
      </div>

      {#if footer}
        <footer class="ui-sheet-foot">
          {@render footer()}
        </footer>
      {/if}
    </div>
  </div>
{/if}

<style>
  .ui-sheet-backdrop {
    position: fixed;
    inset: 0;
    z-index: 210;
    display: grid;
    place-items: center;
    padding: var(--sp-6);
  }
  .ui-sheet-scrim {
    position: absolute;
    inset: 0;
    border: 0;
    padding: 0;
    background: var(--scrim);
    cursor: default;
  }

  .ui-sheet {
    position: relative;
    z-index: 1;
    max-height: min(82vh, 720px);
    display: flex;
    flex-direction: column;
    background: var(--raise);
    border: 1px solid var(--line);
    border-radius: var(--rad-sheet);
    box-shadow: var(--shadow-pop);
    overflow: hidden;
    isolation: isolate;
    contain: layout paint;
    color: var(--ink);
    animation: uiSheetIn 180ms var(--ease);
  }

  .ui-sheet-head {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: var(--sp-3);
    padding: var(--sp-4) var(--sp-5) var(--sp-3);
    border-bottom: 0.5px solid var(--line-2);
  }
  .ui-sheet-titles {
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: 2px;
  }
  .ui-sheet-title {
    margin: 0;
    font-size: 15px;
    font-weight: 600;
    line-height: 20px;
    color: var(--ink);
  }
  .ui-sheet-sub {
    margin: 0;
    font-size: 12px;
    line-height: 17px;
    color: var(--ink-3);
  }
  .ui-sheet-close {
    appearance: none;
    border: 0;
    background: transparent;
    width: 24px;
    height: 24px;
    border-radius: var(--rad-control);
    display: grid;
    place-items: center;
    color: var(--ink-3);
    flex: 0 0 auto;
    cursor: default;
    transition:
      background var(--dur-fast) var(--ease),
      color var(--dur-fast) var(--ease);
  }
  .ui-sheet-close:hover {
    background: var(--fill);
    color: var(--ink);
  }
  .ui-sheet-close:focus-visible {
    outline: 2px solid var(--accent-ring);
    outline-offset: 1px;
  }

  .ui-sheet-body-wrap {
    position: relative;
    flex: 1 1 auto;
    min-height: 0;
    display: flex;
    flex-direction: column;
    overflow: hidden;
  }
  .ui-sheet-body-wrap::after {
    content: '';
    position: absolute;
    left: 0;
    right: 0;
    bottom: 0;
    height: 12px;
    pointer-events: none;
    background: linear-gradient(to bottom, transparent, var(--raise));
  }
  .ui-sheet-body {
    flex: 1 1 auto;
    min-height: 0;
    overflow-y: auto;
    padding: var(--sp-4) var(--sp-5) var(--sp-5);
  }

  .ui-sheet-foot {
    display: flex;
    align-items: center;
    justify-content: flex-end;
    gap: var(--sp-2);
    padding: var(--sp-3) var(--sp-5) var(--sp-4);
    border-top: 0.5px solid var(--line-2);
  }

  @keyframes uiSheetIn {
    from {
      opacity: 0;
      transform: translateY(6px) scale(0.985);
    }
  }
</style>
