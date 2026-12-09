<script lang="ts">
  import type { Snippet } from 'svelte';
  import type { HTMLButtonAttributes } from 'svelte/elements';

  type Variant = 'primary' | 'secondary' | 'ghost' | 'destructive' | 'toolbar';
  type Size = 'sm' | 'md' | 'lg';

  let {
    variant = 'secondary',
    destructiveSolid = false,
    toolbarEmph = false,
    size = 'md',
    icon = false,
    active = false,
    disabled = false,
    type = 'button',
    title = undefined,
    ariaLabel = undefined,
    ariaExpanded = undefined,
    ariaPressed = undefined,
    ariaHaspopup = undefined,
    el = $bindable<HTMLButtonElement | null>(null),
    class: extraClass = '',
    onclick = undefined,
    children,
    ...rest
  }: {
    variant?: Variant;
    destructiveSolid?: boolean;
    /** `variant="toolbar"` 的强调态（更深一档的文字色 + 500 字重）。 */
    toolbarEmph?: boolean;
    size?: Size;
    icon?: boolean;
    active?: boolean;
    disabled?: boolean;
    type?: 'button' | 'submit' | 'reset';
    title?: string;
    ariaLabel?: string;
    ariaExpanded?: boolean;
    ariaPressed?: boolean;
    ariaHaspopup?: HTMLButtonAttributes['aria-haspopup'];
    el?: HTMLButtonElement | null;
    class?: string;
    onclick?: (e: MouseEvent) => void;
    children?: Snippet;
  } & Omit<HTMLButtonAttributes, 'class' | 'type' | 'disabled' | 'title' | 'onclick'> = $props();
</script>

<button
  bind:this={el}
  {type}
  class="ui-btn ui-btn-{variant} ui-btn-{size} {extraClass}"
  class:ui-btn-icon={icon}
  class:ui-btn-active={active}
  class:ui-btn-destructive-solid={variant === 'destructive' && destructiveSolid}
  class:ui-btn-toolbar-emph={variant === 'toolbar' && toolbarEmph}
  {disabled}
  {title}
  aria-label={ariaLabel}
  aria-expanded={ariaExpanded}
  aria-pressed={ariaPressed}
  aria-haspopup={ariaHaspopup}
  {onclick}
  {...rest}
>
  {@render children?.()}
</button>

<style>
  .ui-btn {
    appearance: none;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 6px;
    border-radius: var(--rad-control);
    font-family: var(--font-sans);
    font-size: var(--fs-control);
    font-weight: 500;
    line-height: 1;
    white-space: nowrap;
    cursor: default;
    user-select: none;
    transition:
      background var(--dur-fast) var(--ease),
      border-color var(--dur-fast) var(--ease),
      color var(--dur-fast) var(--ease),
      box-shadow var(--dur-fast) var(--ease);
  }

  .ui-btn-sm {
    height: 24px;
    padding: 0 var(--sp-2);
    font-size: 12px;
  }
  .ui-btn-md {
    height: 28px;
    padding: 0 var(--sp-3);
  }
  .ui-btn-lg {
    height: 32px;
    padding: 0 var(--sp-4);
    font-weight: 550;
  }

  .ui-btn-icon.ui-btn-sm {
    width: 24px;
    padding: 0;
  }
  .ui-btn-icon.ui-btn-md {
    width: 28px;
    padding: 0;
  }
  .ui-btn-icon.ui-btn-lg {
    width: 32px;
    padding: 0;
  }

  .ui-btn-secondary {
    background: var(--raise);
    color: var(--ink);
    border: 1px solid var(--btn-line);
    box-shadow: var(--shadow-btn);
  }
  .ui-btn-secondary:hover:not(:disabled) {
    background: var(--raise-hover);
    border-color: var(--btn-line-hover);
  }

  .ui-btn-primary {
    background: var(--accent);
    color: var(--on-accent);
    border: 1px solid var(--accent);
    box-shadow: none;
    font-weight: 550;
  }
  .ui-btn-primary:hover:not(:disabled) {
    background: var(--accent-hover);
    border-color: var(--accent-hover);
  }

  .ui-btn-ghost {
    background: transparent;
    color: var(--ink-2);
    border: 1px solid transparent;
    box-shadow: none;
  }
  .ui-btn-ghost:hover:not(:disabled) {
    background: var(--fill);
    color: var(--ink);
  }
  .ui-btn-ghost.ui-btn-active {
    background: var(--accent-soft);
    color: var(--accent-text);
  }

  .ui-btn-destructive {
    background: var(--raise);
    color: var(--danger);
    border: 1px solid var(--btn-line);
    box-shadow: var(--shadow-btn);
  }
  .ui-btn-destructive:hover:not(:disabled) {
    background: var(--danger-soft);
    border-color: color-mix(in srgb, var(--danger) 36%, transparent);
  }
  .ui-btn-destructive.ui-btn-destructive-solid {
    background: var(--danger);
    color: var(--on-accent);
    border-color: var(--danger);
    box-shadow: none;
  }
  .ui-btn-destructive.ui-btn-destructive-solid:hover:not(:disabled) {
    filter: brightness(0.94);
  }

  /* 标题栏动作（`toolbar`）：26px 高、无边框、Hover 浮现灰底圆角。
     这是顶栏三个高频动作（清理标点 / 锁轴润色 / 导出）与 `⋯` 的统一皮肤——
     旧代码在 Toolbar.svelte 里用 `.top-act` 私写了一套，和全站其它次级按钮
     长得不一样（G6）。
     `toolbar-emph` 是强调态：文字更深一档，用来标出「这一屏最重要的动作」。 */
  .ui-btn-toolbar {
    height: 26px;
    padding: 0 var(--sp-2);
    gap: 5px;
    font-size: 12px;
    color: var(--ink-2);
    background: transparent;
    border: 1px solid transparent;
    box-shadow: none;
  }
  .ui-btn-toolbar:hover:not(:disabled) {
    background: var(--fill);
    color: var(--ink);
  }
  .ui-btn-toolbar.ui-btn-toolbar-emph {
    color: var(--ink);
    font-weight: 550;
  }
  .ui-btn-toolbar.ui-btn-active {
    background: var(--accent-soft);
    color: var(--accent-text);
  }

  .ui-btn:active:not(:disabled) {
    transform: translateY(0.5px);
  }
  .ui-btn:focus-visible {
    outline: 2px solid var(--accent-ring);
    outline-offset: 1px;
  }
  .ui-btn:disabled {
    opacity: 0.45;
    pointer-events: none;
  }
  .ui-btn-primary:disabled {
    background: var(--fill);
    border-color: transparent;
    color: var(--ink-muted);
    opacity: 1;
  }
</style>
