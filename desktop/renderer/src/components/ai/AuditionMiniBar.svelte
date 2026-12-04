<script lang="ts">
  import Icon from '../Icon.svelte';
  import { FloatingPill } from '../ui';
  import { audition, auditionMeta, stopAudition } from './auditionMeta.svelte';
</script>

<FloatingPill
  visible={Boolean(audition.key)}
  position="bottom-right"
  ariaLabel="原声试听条"
  class="audition-mini-bar"
>
  <span class="amb-dot" aria-hidden="true"></span>
  {#if auditionMeta.tc}
    <span class="amb-tc">{auditionMeta.tc}</span>
  {/if}
  {#if auditionMeta.label}
    <span class="amb-label">{auditionMeta.label}</span>
  {/if}
  {#if auditionMeta.text}
    <span class="amb-text" title={auditionMeta.text}>{auditionMeta.text}</span>
  {/if}
  <button
    type="button"
    class="amb-stop"
    onclick={stopAudition}
    aria-label="停止试听"
    title="停止试听"
  >
    <Icon name="stop" size={10} />
    <span>停止</span>
  </button>
</FloatingPill>

<style>
  .amb-dot {
    width: 6px;
    height: 6px;
    border-radius: 50%;
    background: var(--accent);
    flex: 0 0 auto;
    animation: ambPulse 1.4s ease-in-out infinite;
  }
  .amb-tc {
    font-family: var(--font-mono);
    font-size: 11px;
    font-weight: 600;
    font-variant-numeric: tabular-nums;
    color: var(--hud-ink);
    flex: 0 0 auto;
  }
  .amb-label {
    font-size: 11px;
    color: var(--hud-ink-2);
    font-variant-numeric: tabular-nums;
    flex: 0 0 auto;
  }
  .amb-text {
    max-width: 240px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    font-size: 12px;
    color: var(--hud-ink);
  }
  .amb-stop {
    appearance: none;
    border: 0;
    height: 22px;
    padding: 0 var(--sp-2);
    border-radius: var(--rad-pill);
    background: color-mix(in srgb, #ffffff 14%, transparent);
    color: var(--hud-ink);
    font: inherit;
    font-size: 11px;
    font-weight: 500;
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    cursor: default;
    flex: 0 0 auto;
    transition: background var(--dur-fast) var(--ease);
  }
  .amb-stop:hover {
    background: color-mix(in srgb, #ffffff 24%, transparent);
  }
  .amb-stop:focus-visible {
    outline: 2px solid var(--accent-ring);
    outline-offset: 1px;
  }

  @keyframes ambPulse {
    0%,
    100% {
      opacity: 1;
    }
    50% {
      opacity: 0.4;
    }
  }

  @media (prefers-reduced-motion: reduce) {
    .amb-dot {
      animation: none;
    }
  }
</style>
