<script lang="ts">
  /**
   * 字幕字体：黑体 / 明朝，装入 InsetGroup 卡片。
   */
  import Icon from '../../Icon.svelte';
  import { InsetGroup } from '../../ui';
  import { CUE_FONTS, THEME_PREVIEW_CUE, type CueFontId } from '../../../lib/themes';

  let {
    current,
    onselect,
  }: {
    current: CueFontId;
    onselect: (id: CueFontId) => void;
  } = $props();

  function fontOf(id: CueFontId): string {
    return id === 'mincho' ? 'var(--font-cue-mincho)' : 'var(--font-cue-sans)';
  }
</script>

<InsetGroup>
  <div class="cue-fonts" role="group" aria-label="字幕字体">
    {#each CUE_FONTS as font (font.id)}
      <button
        class="font-card"
        class:on={current === font.id}
        type="button"
        aria-pressed={current === font.id}
        onclick={() => onselect(font.id)}
      >
        <span class="sample" style={`font-family:${fontOf(font.id)}`} aria-hidden="true">
          {THEME_PREVIEW_CUE}
        </span>
        <span class="font-meta">
          <span class="font-copy">
            <span class="font-name">{font.name}</span>
            <span class="font-note">{font.note}</span>
          </span>
          {#if current === font.id}
            <span class="font-check"><Icon name="check" size={13} /></span>
          {/if}
        </span>
      </button>
    {/each}
  </div>
</InsetGroup>

<style>
  .cue-fonts {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: var(--sp-3);
    padding: var(--sp-3);
  }
  @media (max-width: 640px) {
    .cue-fonts {
      grid-template-columns: minmax(0, 1fr);
    }
  }

  .font-card {
    appearance: none;
    text-align: left;
    font: inherit;
    padding: var(--sp-3);
    border-radius: var(--rad-control);
    border: 0;
    background: var(--well);
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    min-width: 0;
    cursor: default;
    transition:
      box-shadow var(--dur-fast) var(--ease),
      background var(--dur-fast) var(--ease);
  }
  .font-card:hover {
    background: var(--well-hover);
  }
  .font-card.on {
    box-shadow: 0 0 0 2px var(--accent-ui);
    background: var(--accent-soft);
  }
  .sample {
    font-size: 16px;
    line-height: 24px;
    color: var(--ink);
    letter-spacing: 0.01em;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .font-meta {
    display: flex;
    align-items: flex-start;
    gap: var(--sp-2);
  }
  .font-copy {
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: 1px;
  }
  .font-name {
    font-size: var(--fs-ui);
    font-weight: 600;
    color: var(--ink);
  }
  .font-note {
    font-size: 11px;
    line-height: 15px;
    color: var(--ink-3);
  }
  .font-check {
    margin-left: auto;
    color: var(--accent-text);
    flex: 0 0 auto;
  }
</style>
