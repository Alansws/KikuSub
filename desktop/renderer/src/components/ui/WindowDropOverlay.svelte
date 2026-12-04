<script lang="ts">
  import Icon from '../Icon.svelte';

  let {
    active = false,
    title = '松手导入视频或字幕',
    subtitle = '支持 MP4 · MKV · MOV · WAV · SRT · VTT',
  }: {
    active?: boolean;
    title?: string;
    subtitle?: string;
  } = $props();
</script>

{#if active}
  <div class="ui-drop" role="status" aria-live="polite" aria-label={title}>
    <div class="ui-drop-card">
      <div class="ui-drop-ico">
        <Icon name="tray" size={22} />
      </div>
      <div class="ui-drop-title">{title}</div>
      {#if subtitle}
        <div class="ui-drop-sub">{subtitle}</div>
      {/if}
    </div>
  </div>
{/if}

<style>
  .ui-drop {
    position: fixed;
    inset: 0;
    z-index: 300;
    pointer-events: none;
    display: grid;
    place-items: center;
    background: color-mix(in srgb, var(--accent) 8%, var(--scrim-soft));
    box-shadow: inset 0 0 0 3px var(--accent);
    backdrop-filter: blur(2px);
    -webkit-backdrop-filter: blur(2px);
    animation: uiDropIn 120ms var(--ease);
  }

  .ui-drop-card {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 6px;
    padding: var(--sp-5) var(--sp-8);
    border-radius: var(--rad-sheet);
    background: var(--raise);
    border: 1px solid var(--accent-line);
    box-shadow: var(--shadow-pop);
    text-align: center;
  }

  .ui-drop-ico {
    width: 40px;
    height: 40px;
    border-radius: 50%;
    display: grid;
    place-items: center;
    background: var(--accent-soft);
    color: var(--accent);
    margin-bottom: var(--sp-1);
  }

  .ui-drop-title {
    font-size: 14px;
    font-weight: 600;
    color: var(--ink);
  }
  .ui-drop-sub {
    font-size: 11.5px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
  }

  @keyframes uiDropIn {
    from {
      opacity: 0;
    }
  }
</style>
