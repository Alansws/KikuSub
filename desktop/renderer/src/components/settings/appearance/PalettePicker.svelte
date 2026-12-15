<script lang="ts">
  /**
   * 界面配色：四套双模色板，2×2 装入 InsetGroup 卡片。
   */
  import Icon from '../../Icon.svelte';
  import { InsetGroup } from '../../ui';
  import {
    PALETTES,
    paletteShot,
    type PaletteId,
    type PaletteShot,
    type ThemeId,
  } from '../../../lib/themes';

  let {
    current,
    resolved,
    onselect,
  }: {
    current: PaletteId;
    resolved: ThemeId;
    onselect: (id: PaletteId) => void;
  } = $props();

  const cards = $derived(
    PALETTES.map((palette) => ({
      ...palette,
      shot: paletteShot(palette.id, resolved),
    })),
  );

  function shotStyle(shot: PaletteShot): string {
    return [
      `--shot-canvas:${shot.canvas}`,
      `--shot-paper:${shot.paper}`,
      `--shot-card:${shot.card}`,
      `--shot-ink:${shot.ink}`,
      `--shot-accent:${shot.accent}`,
      `--shot-rule:${shot.rule}`,
    ].join(';');
  }
</script>

<InsetGroup>
  <div class="palette-grid" role="group" aria-label="界面配色">
    {#each cards as card (card.id)}
      <button
        class="palette-card"
        class:on={current === card.id}
        type="button"
        aria-pressed={current === card.id}
        aria-label={`界面配色：${card.name}。${card.note}`}
        title={`${card.name}：${card.note}`}
        onclick={() => onselect(card.id)}
      >
        <span class="shot" style={shotStyle(card.shot)} aria-hidden="true">
          <span class="shot-rail">
            <i class="rail-line accent"></i>
            <i class="rail-line"></i>
            <i class="rail-line"></i>
          </span>
          <span class="shot-body">
            <i class="shot-title"></i>
            <span class="shot-card">
              <i class="shot-bar"></i>
              <i class="shot-line"></i>
              <i class="shot-line short"></i>
              <i class="shot-btn"></i>
            </span>
          </span>
        </span>
        <span class="card-meta">
          <span class="card-copy">
            <span class="card-name">{card.name}</span>
            <span class="card-note">{card.note}</span>
          </span>
          {#if current === card.id}
            <span class="card-check"><Icon name="check" size={12} /></span>
          {/if}
        </span>
      </button>
    {/each}
  </div>
</InsetGroup>

<style>
  /* 4 套色板同排一屏可见（配合 860×600 偏好窗）：紧凑卡高 + 4 列。 */
  .palette-grid {
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: var(--sp-2);
    padding: var(--sp-3);
  }
  @media (max-width: 680px) {
    .palette-grid {
      grid-template-columns: repeat(2, minmax(0, 1fr));
    }
  }

  .palette-card {
    appearance: none;
    text-align: left;
    font: inherit;
    padding: 6px;
    border-radius: var(--rad-control);
    border: 0;
    background: var(--well);
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
    min-width: 0;
    cursor: default;
    transition:
      box-shadow var(--dur-fast) var(--ease),
      background var(--dur-fast) var(--ease);
  }
  .palette-card:hover {
    background: var(--well-hover);
  }
  .palette-card.on {
    box-shadow: 0 0 0 2px var(--accent-ui);
    background: var(--accent-soft);
  }

  .shot {
    --shot-gap: 2px;
    --shot-pad: 4px;
    display: flex;
    height: 48px;
    border-radius: var(--rad-shot);
    overflow: hidden;
    border: 1px solid var(--shot-rule);
    background: var(--shot-canvas);
  }
  .shot-rail {
    width: 20px;
    flex: 0 0 20px;
    background: var(--shot-paper);
    border-right: 1px solid var(--shot-rule);
    padding: var(--sp-1) 3px;
    display: flex;
    flex-direction: column;
    gap: var(--shot-gap);
  }
  .rail-line {
    display: block;
    height: 3px;
    border-radius: 2px;
    background: var(--shot-ink);
    opacity: 0.18;
  }
  .rail-line.accent {
    background: var(--shot-accent);
    opacity: 0.85;
  }
  .shot-body {
    flex: 1;
    min-width: 0;
    background: var(--shot-paper);
    padding: var(--shot-pad);
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
  }
  .shot-title {
    display: block;
    height: 4px;
    width: 38%;
    border-radius: 2px;
    background: var(--shot-ink);
    opacity: 0.45;
  }
  .shot-card {
    flex: 1;
    border-radius: 3px;
    background: var(--shot-card);
    border: 1px solid var(--shot-rule);
    padding: 3px;
    display: flex;
    flex-direction: column;
    gap: var(--shot-gap);
    min-width: 0;
  }
  .shot-bar {
    display: block;
    height: 3px;
    width: 52%;
    border-radius: 2px;
    background: var(--shot-accent);
    opacity: 0.8;
  }
  .shot-line {
    display: none;
  }
  .shot-btn {
    display: block;
    margin-top: auto;
    height: 6px;
    width: 20px;
    border-radius: 2px;
    background: var(--shot-accent);
  }

  .card-meta {
    display: flex;
    align-items: flex-start;
    gap: var(--sp-1);
    padding: 0 2px;
  }
  .card-copy {
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: 1px;
  }
  .card-name {
    font-size: var(--fs-sm);
    font-weight: 600;
    color: var(--ink);
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .card-note {
    font-size: var(--fs-label);
    line-height: 14px;
    color: var(--ink-3);
    display: -webkit-box;
    -webkit-line-clamp: 2;
    line-clamp: 2;
    -webkit-box-orient: vertical;
    overflow: hidden;
    min-height: 28px;
  }
  .card-check {
    margin-left: auto;
    color: var(--accent-text);
    flex: 0 0 auto;
  }
</style>
