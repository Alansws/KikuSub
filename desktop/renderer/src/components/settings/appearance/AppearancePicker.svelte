<script lang="ts">
  /**
   * 外观三选一（跟随系统 / 日间校样 / 夜间配音），装入 InsetGroup 卡片。
   */
  import Icon from '../../Icon.svelte';
  import { InsetGroup } from '../../ui';
  import {
    THEME_PREVIEW_CUE,
    paletteShot,
    type AppearanceId,
    type PaletteId,
    type ThemeId,
  } from '../../../lib/themes';

  let {
    current,
    resolved,
    systemDark,
    palette,
    onselect,
  }: {
    current: AppearanceId;
    resolved: ThemeId;
    systemDark: boolean;
    palette: PaletteId;
    onselect: (id: AppearanceId) => void;
  } = $props();

  const light = $derived(paletteShot(palette, 'light'));
  const dark = $derived(paletteShot(palette, 'dark'));

  const cards = $derived([
    {
      id: 'auto' as AppearanceId,
      name: '跟随系统',
      note: `当前：${resolved === 'dark' ? '夜间' : '日间'}${systemDark ? '（系统深色）' : '（系统浅色）'}`,
      split: true,
      shot: light,
    },
    {
      id: 'light' as AppearanceId,
      name: '日间校样',
      note: '浅灰底盘 · 明亮校对',
      split: false,
      shot: light,
    },
    {
      id: 'dark' as AppearanceId,
      name: '夜间配音',
      note: '中性炭黑 · 暗室监看',
      split: false,
      shot: dark,
    },
  ]);

  function shotStyle(split: boolean, shot: typeof light): string {
    const base = (s: typeof light) =>
      [
        `--shot-canvas:${s.canvas}`,
        `--shot-paper:${s.paper}`,
        `--shot-card:${s.card}`,
        `--shot-ink:${s.ink}`,
        `--shot-accent:${s.accent}`,
        `--shot-rule:${s.rule}`,
      ].join(';');
    return split
      ? `${base(light)};--shot-canvas-r:${dark.canvas};--shot-paper-r:${dark.paper};--shot-card-r:${dark.card};--shot-accent-r:${dark.accent}`
      : base(shot);
  }
</script>

<InsetGroup>
  <div class="appearance-grid">
    {#each cards as card (card.id)}
      <button
        class="appearance-card"
        class:on={current === card.id}
        type="button"
        aria-pressed={current === card.id}
        aria-label={`外观：${card.name}。${card.note}`}
        onclick={() => onselect(card.id)}
      >
        <span class="shot" class:split={card.split} style={shotStyle(card.split, card.shot)} aria-hidden="true">
          <span class="shot-rail">
            <i class="rail-line accent"></i>
            <i class="rail-line"></i>
            <i class="rail-line"></i>
          </span>
          <span class="shot-body">
            <i class="shot-title"></i>
            <span class="shot-card">
              <i class="shot-bar"></i>
              <span class="shot-cue">{THEME_PREVIEW_CUE}</span>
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
            <span class="card-check"><Icon name="check" size={13} /></span>
          {/if}
        </span>
      </button>
    {/each}
  </div>
</InsetGroup>

<style>
  .appearance-grid {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: var(--sp-3);
    padding: var(--sp-3);
  }
  @media (max-width: 640px) {
    .appearance-grid {
      grid-template-columns: minmax(0, 1fr);
    }
  }

  .appearance-card {
    appearance: none;
    text-align: left;
    font: inherit;
    padding: var(--sp-2);
    border-radius: var(--rad-control);
    border: 0;
    background: var(--well);
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    cursor: default;
    transition:
      box-shadow var(--dur-fast) var(--ease),
      background var(--dur-fast) var(--ease);
  }
  .appearance-card:hover {
    background: var(--well-hover);
  }
  .appearance-card.on {
    box-shadow: 0 0 0 2px var(--accent-ui);
    background: var(--accent-soft);
  }

  .shot {
    --shot-gap: 4px;
    --shot-pad: 6px;
    display: flex;
    height: 88px;
    border-radius: var(--rad-shot);
    overflow: hidden;
    border: 1px solid var(--shot-rule);
    background: var(--shot-canvas);
  }
  .shot.split {
    background: linear-gradient(90deg, var(--shot-canvas) 0 50%, var(--shot-canvas-r) 50% 100%);
  }
  .shot-rail {
    width: 32px;
    flex: 0 0 32px;
    background: var(--shot-paper);
    border-right: 1px solid var(--shot-rule);
    padding: 5px var(--sp-1);
    display: flex;
    flex-direction: column;
    gap: var(--shot-gap);
  }
  .shot.split .shot-rail {
    background: linear-gradient(90deg, var(--shot-paper) 0 50%, var(--shot-paper-r) 50% 100%);
  }
  .rail-line {
    display: block;
    height: 4px;
    border-radius: 2px;
    background: var(--shot-ink);
    opacity: 0.18;
  }
  .rail-line.accent {
    background: var(--shot-accent);
    opacity: 0.85;
  }
  .shot.split .rail-line.accent {
    background: linear-gradient(90deg, var(--shot-accent) 0 50%, var(--shot-accent-r) 50% 100%);
    opacity: 1;
  }
  .shot-body {
    flex: 1;
    min-width: 0;
    background: var(--shot-paper);
    padding: var(--shot-pad);
    display: flex;
    flex-direction: column;
    gap: 5px;
  }
  .shot.split .shot-body {
    background: linear-gradient(90deg, var(--shot-paper) 0 50%, var(--shot-paper-r) 50% 100%);
  }
  .shot-title {
    display: block;
    height: 4px;
    width: 42%;
    border-radius: 2px;
    background: var(--shot-ink);
    opacity: 0.5;
  }
  .shot-card {
    flex: 1;
    border-radius: 3px;
    background: var(--shot-card);
    border: 1px solid var(--shot-rule);
    padding: 5px;
    display: flex;
    flex-direction: column;
    gap: var(--shot-gap);
    min-width: 0;
  }
  .shot.split .shot-card {
    background: linear-gradient(90deg, var(--shot-card) 0 50%, var(--shot-card-r) 50% 100%);
  }
  .shot-bar {
    display: block;
    height: 3px;
    width: 58%;
    border-radius: 2px;
    background: var(--shot-accent);
    opacity: 0.8;
  }
  .shot-cue {
    font-family: var(--font-cue);
    font-size: var(--fs-label);
    line-height: 1.3;
    color: var(--shot-ink);
    opacity: 0.72;
    overflow: hidden;
    display: -webkit-box;
    -webkit-line-clamp: 2;
    line-clamp: 2;
    -webkit-box-orient: vertical;
  }
  .shot-btn {
    display: block;
    margin-top: auto;
    height: 7px;
    width: 22px;
    border-radius: 2px;
    background: var(--shot-accent);
  }

  .card-meta {
    display: flex;
    align-items: flex-start;
    gap: var(--sp-1);
    padding: 0 var(--sp-1);
  }
  .card-copy {
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: 1px;
  }
  .card-name {
    font-size: var(--fs-ui);
    font-weight: 600;
    color: var(--ink);
  }
  .card-note {
    font-size: 11px;
    line-height: 15px;
    color: var(--ink-3);
  }
  .card-check {
    margin-left: auto;
    color: var(--accent-text);
    flex: 0 0 auto;
  }
</style>
