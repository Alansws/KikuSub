<script lang="ts">
  let {
    text,
    placement = 'top',
    label = '说明',
  }: {
    text: string;
    placement?: 'top' | 'bottom' | 'left' | 'right';
    label?: string;
  } = $props();

  let open = $state(false);

  function onKeydown(e: KeyboardEvent) {
    if (e.key === 'Escape' && open) {
      e.stopPropagation();
      open = false;
    }
  }
</script>

<span
  class="ui-tip-wrap"
  role="presentation"
  onmouseenter={() => (open = true)}
  onmouseleave={() => (open = false)}
>
  <button
    type="button"
    class="ui-tip-btn"
    aria-label={label}
    onfocus={() => (open = true)}
    onblur={() => (open = false)}
    onclick={(e) => {
      e.stopPropagation();
      open = !open;
    }}
    onkeydown={onKeydown}
  >
    <svg viewBox="0 0 16 16" width="14" height="14" fill="none" aria-hidden="true">
      <circle cx="8" cy="8" r="6" stroke="currentColor" stroke-width="1.25" />
      <path d="M8 7.2v4" stroke="currentColor" stroke-width="1.35" stroke-linecap="round" />
      <circle cx="8" cy="4.9" r="0.85" fill="currentColor" />
    </svg>
  </button>

  {#if open && text}
    <span class="ui-tip ui-tip-{placement}" role="tooltip">{text}</span>
  {/if}
</span>

<style>
  .ui-tip-wrap {
    position: relative;
    display: inline-flex;
    align-items: center;
    flex: 0 0 auto;
  }

  .ui-tip-btn {
    appearance: none;
    border: 0;
    background: transparent;
    padding: 0;
    width: 16px;
    height: 16px;
    border-radius: 50%;
    display: grid;
    place-items: center;
    color: var(--ink-3);
    cursor: default;
    transition: color var(--dur-fast) var(--ease);
  }
  .ui-tip-btn:hover,
  .ui-tip-btn:focus-visible {
    color: var(--ink);
  }
  .ui-tip-btn:focus-visible {
    outline: 2px solid var(--accent-ring);
    outline-offset: 1px;
  }

  .ui-tip {
    position: absolute;
    z-index: 90;
    width: max-content;
    max-width: 260px;
    padding: 6px 10px;
    border-radius: var(--rad-control);
    background: var(--hud-bg);
    border: 1px solid var(--hud-border);
    color: var(--hud-ink);
    backdrop-filter: var(--hud-blur);
    -webkit-backdrop-filter: var(--hud-blur);
    box-shadow: var(--hud-shadow);
    font-size: 11.5px;
    line-height: 16px;
    font-weight: 400;
    white-space: normal;
    pointer-events: none;
    animation: uiTipIn 120ms var(--ease);
  }

  .ui-tip-top {
    bottom: calc(100% + 6px);
    left: 50%;
    transform: translateX(-50%);
  }
  .ui-tip-bottom {
    top: calc(100% + 6px);
    left: 50%;
    transform: translateX(-50%);
  }
  .ui-tip-left {
    right: calc(100% + 6px);
    top: 50%;
    transform: translateY(-50%);
  }
  .ui-tip-right {
    left: calc(100% + 6px);
    top: 50%;
    transform: translateY(-50%);
  }

  @keyframes uiTipIn {
    from {
      opacity: 0;
    }
  }
</style>
