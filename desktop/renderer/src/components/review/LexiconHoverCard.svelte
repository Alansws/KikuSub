<script lang="ts">
  /**
   * 核对台高亮词条的轻量悬停释义浮卡（portal 到 body + 视口夹紧）。
   */
  import { MacButton } from '../ui';
  import { openLexiconDeriveFrom, readingLabel } from '../../lib/lexicon.svelte';
  import {
    cancelLexiconHoverClose,
    clearLexiconHover,
    lexiconHover,
    scheduleLexiconHoverClose,
    type LexiconHoverScope,
  } from '../../lib/lexiconHover.svelte';
  import { jumpToLexiconCard } from '../../lib/lexiconJump.svelte';
  import { anchorPopover } from '../../lib/popoverAnchor';
  import { exitStageFullscreen, stageFullscreen } from '../../lib/stageFullscreen.svelte';
  import { app } from '../../lib/store.svelte';

  let { scope }: { scope: LexiconHoverScope } = $props();

  let lastFs = stageFullscreen.active;

  $effect(() => {
    const view = app.view;
    const fs = stageFullscreen.active;
    if (view !== 'review' || fs !== lastFs) {
      lastFs = fs;
      clearLexiconHover();
    }
  });

  const anchorOpts = $derived.by(() => {
    const el = lexiconHover.anchorEl;
    void lexiconHover.card?.id;
    return {
      anchor: () => el,
      align: 'center' as const,
      width: 256,
      z: 320,
      onOutside: clearLexiconHover,
      onDetach: clearLexiconHover,
      onEscape: clearLexiconHover,
    };
  });
</script>

{#if app.view === 'review' && lexiconHover.scope === scope && lexiconHover.card && lexiconHover.anchorEl}
  {@const card = lexiconHover.card}
  {@const reading = readingLabel(card)}
  {@const meaning = card.meaning || card.preferred_zh || '（待补释义）'}
  {@const encounters = card.encounters ?? 1}
  <div
    class="lex-hover-card"
    role="tooltip"
    use:anchorPopover={anchorOpts}
    onmouseenter={cancelLexiconHoverClose}
    onmouseleave={scheduleLexiconHoverClose}
    onpointerdown={(e) => e.stopPropagation()}
  >
    <div class="lex-hc-head">
      <span class="lex-hc-term">{card.term}</span>
      {#if reading}
        <span class="lex-hc-reading">{reading}</span>
      {/if}
    </div>
    <div class="lex-hc-meaning">{meaning}</div>
    <div class="lex-hc-foot">
      {#if encounters >= 2}
        <span class="lex-hc-enc">遇见 {encounters} 次</span>
      {:else}
        <span></span>
      {/if}
      <div class="lex-hc-acts">
        <MacButton
          size="sm"
          variant="ghost"
          onclick={async (e: MouseEvent) => {
            e.stopPropagation();
            const cue = lexiconHover.cueIndex;
            clearLexiconHover();
            if (stageFullscreen.active) {
              await exitStageFullscreen();
            }
            openLexiconDeriveFrom(card, { cueIndex: cue });
          }}
        >
          以此句引申新卡
        </MacButton>
        <button
          type="button"
          class="lex-hc-jump"
          onclick={(e) => {
            e.stopPropagation();
            void jumpToLexiconCard(card.id);
          }}
        >
          查看词卡详情
        </button>
      </div>
    </div>
  </div>
{/if}

<style>
  .lex-hover-card {
    width: 256px;
    padding: var(--sp-2) var(--sp-3);
    border-radius: var(--rad-lg, 12px);
    background: var(--raise);
    border: 1px solid var(--line);
    box-shadow: var(--shadow-pop);
    color: var(--ink);
    display: flex;
    flex-direction: column;
    gap: 6px;
    pointer-events: auto;
  }
  .lex-hc-head {
    display: flex;
    align-items: baseline;
    gap: var(--sp-2);
    min-width: 0;
  }
  .lex-hc-term {
    font-family: var(--font-cue);
    font-size: var(--fs-base, 13.5px);
    font-weight: 600;
    color: var(--ink);
    flex-shrink: 0;
  }
  .lex-hc-reading {
    font-size: var(--fs-label, 11px);
    color: var(--ink-3);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .lex-hc-meaning {
    font-size: var(--fs-sm, 12px);
    line-height: 1.45;
    color: var(--ink-2);
    display: -webkit-box;
    line-clamp: 2;
    -webkit-line-clamp: 2;
    -webkit-box-orient: vertical;
    overflow: hidden;
  }
  .lex-hc-foot {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-1) var(--sp-2);
    padding-top: 2px;
    border-top: 1px solid var(--line-2);
  }
  .lex-hc-enc {
    font-size: var(--fs-label, 11px);
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }
  .lex-hc-acts {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    margin-left: auto;
  }
  .lex-hc-jump {
    appearance: none;
    border: 0;
    background: transparent;
    padding: 2px var(--sp-1);
    border-radius: var(--rad-sm, 4px);
    font-size: var(--fs-label, 11px);
    font-weight: 500;
    color: var(--accent-text);
    cursor: pointer;
    white-space: nowrap;
  }
  .lex-hc-jump:hover {
    background: var(--accent-soft);
  }
</style>
