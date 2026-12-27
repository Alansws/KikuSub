<script lang="ts">
  /**
   * 选区按播放头重断为两句（N → 2）的非模态行内词块切分条。
   *
   * 挂在 `ReviewTransport.svelte` 走带条正上方（`bottom: calc(100% + 8px)`），
   * 完全不遮挡下方 `SelectionBar` 与 `ReviewWaveTrack` 波形，且与 `AudioRescueBar` 互斥。
   */
  import { FloatingPill, MacButton } from '../ui';
  import { rescueBar } from '../../lib/audioRescue.svelte';
  import { tc } from '../../lib/time';
  import { app } from '../../lib/store.svelte';
  import {
    closeResplitBar,
    commitResplitBar,
    resplitPreviewTexts,
    resplitUi,
  } from '../../lib/cueResplit.svelte';

  const plan = $derived(resplitUi.plan);
  const preview = $derived(resplitUi.open ? resplitPreviewTexts() : null);
  const bothEmpty = $derived(
    !preview || (!preview.leftText.trim() && !preview.rightText.trim()),
  );

  $effect(() => {
    if (
      resplitUi.open &&
      (app.cuesRevision !== resplitUi.openedRevision ||
        (app.media?.path ?? '') !== resplitUi.openedMediaPath ||
        app.view !== 'review' ||
        rescueBar.open)
    ) {
      closeResplitBar();
    }
  });
</script>

{#if resplitUi.open && plan}
  <div class="resplit-hud-anchor" role="region" aria-label="在播放头重断为两句">
    <FloatingPill class="resplit-bar" position="static" ariaLabel="在播放头重断为两句">
      <div class="resplit-inner" role="group" data-resplit-bar>
        <div class="resplit-head">
          <span class="resplit-title">
            {plan.first === plan.last
              ? `重断 #${plan.first + 1} 为 2 句 · 播放头 ${tc(plan.at)}`
              : `重断 #${plan.first + 1}–#${plan.last + 1} 为 2 句 · 播放头 ${tc(plan.at)}`}
          </span>
          <span class="resplit-kbd-hint">
            {resplitUi.trLang && resplitUi.trChunks.length > 0
              ? '←/→ 调原文 · ⇧←/→ 调译文 · Space 复听'
              : '←/→ 调词块 · Space 复听'}
          </span>
          <MacButton
            variant="primary"
            size="sm"
            class="resplit-commit"
            disabled={bothEmpty || resplitUi.busy}
            onclick={() => void commitResplitBar()}
            title="确认重断（Enter）"
          >
            确认重断 ↩
          </MacButton>
          <MacButton
            variant="ghost"
            size="sm"
            class="resplit-cancel"
            onclick={closeResplitBar}
            title="取消（Esc）"
          >
            取消 Esc
          </MacButton>
        </div>

        <div class="resplit-row" aria-label="原文切分位置">
          {#if plan.beforeIndices.length > 0}
            <span class="resplit-edge is-left">前 +{plan.beforeIndices.length} 句</span>
          {/if}
          <div class="resplit-chunks">
            <button
              type="button"
              class="resplit-cut"
              class:is-active={resplitUi.srcPos === 0}
              tabindex="-1"
              onmousedown={(e) => e.preventDefault()}
              onclick={() => (resplitUi.srcPos = 0)}
              aria-label="在句首切分"
              title="在句首切分"
            ></button>
            {#each resplitUi.srcChunks as chunk, idx (idx)}
              <span
                class="resplit-token"
                class:is-left={idx < resplitUi.srcPos}
                class:is-right={idx >= resplitUi.srcPos}
              >
                {chunk}
              </span>
              <button
                type="button"
                class="resplit-cut"
                class:is-active={resplitUi.srcPos === idx + 1}
                tabindex="-1"
                onmousedown={(e) => e.preventDefault()}
                onclick={() => (resplitUi.srcPos = idx + 1)}
                aria-label={`在第 ${idx + 1} 个词块后切分`}
                title={`在第 ${idx + 1} 个词块后切分`}
              ></button>
            {/each}
          </div>
          {#if plan.afterIndices.length > 0}
            <span class="resplit-edge is-right">后 +{plan.afterIndices.length} 句</span>
          {/if}
        </div>

        {#if resplitUi.trLang && resplitUi.trChunks.length > 0}
          <div class="resplit-row is-tr" aria-label="译文切分位置">
            <span class="resplit-tr-tag">译文</span>
            <div class="resplit-chunks">
              <button
                type="button"
                class="resplit-cut"
                class:is-active={resplitUi.trPos === 0}
                tabindex="-1"
                onmousedown={(e) => e.preventDefault()}
                onclick={() => (resplitUi.trPos = 0)}
                aria-label="译文在句首切分"
                title="译文在句首切分"
              ></button>
              {#each resplitUi.trChunks as chunk, idx (idx)}
                <span
                  class="resplit-token"
                  class:is-left={idx < resplitUi.trPos}
                  class:is-right={idx >= resplitUi.trPos}
                >
                  {chunk}
                </span>
                <button
                  type="button"
                  class="resplit-cut"
                  class:is-active={resplitUi.trPos === idx + 1}
                  tabindex="-1"
                  onmousedown={(e) => e.preventDefault()}
                  onclick={() => (resplitUi.trPos = idx + 1)}
                  aria-label={`译文在第 ${idx + 1} 块后切分`}
                  title={`译文在第 ${idx + 1} 块后切分`}
                ></button>
              {/each}
            </div>
            <span class="resplit-tr-hint">译文可点选切点，也可确认后手改</span>
          </div>
        {/if}
      </div>
    </FloatingPill>
  </div>
{/if}

<style>
  .resplit-hud-anchor {
    position: absolute;
    left: 50%;
    bottom: calc(100% + 8px);
    transform: translateX(-50%);
    z-index: 19;
    width: min(740px, calc(100vw - 48px));
    pointer-events: none;
  }
  .resplit-hud-anchor :global(.resplit-bar) {
    pointer-events: auto;
    display: flex;
    width: 100%;
    max-width: 100%;
    padding: var(--sp-2) var(--sp-3);
    border-radius: var(--rad-popover);
    min-height: 0;
  }
  .resplit-inner {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    width: 100%;
    min-width: 0;
  }
  .resplit-head {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    min-width: 0;
  }
  .resplit-title {
    font-size: var(--fs-sm);
    font-weight: 600;
    color: var(--hud-ink);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }
  .resplit-kbd-hint {
    flex: 1 1 auto;
    min-width: 0;
    font-size: var(--fs-label);
    color: var(--hud-ink-2);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .resplit-row {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    flex-wrap: wrap;
    min-width: 0;
  }
  .resplit-edge,
  .resplit-tr-tag,
  .resplit-tr-hint {
    font-size: var(--fs-label);
    line-height: 16px;
    white-space: nowrap;
    flex: 0 0 auto;
  }
  .resplit-edge {
    padding: 1px var(--sp-2);
    border-radius: var(--rad-tag);
    color: var(--hud-ink);
  }
  .resplit-edge.is-left {
    background: color-mix(in srgb, var(--accent-ui) 28%, transparent);
  }
  .resplit-edge.is-right {
    background: color-mix(in srgb, var(--warn) 26%, transparent);
  }
  .resplit-tr-tag {
    color: var(--hud-ink-2);
  }
  .resplit-tr-hint {
    color: var(--hud-ink-2);
    margin-left: auto;
  }
  .resplit-chunks {
    display: inline-flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 1px;
    min-width: 0;
  }
  .resplit-token {
    font-size: var(--fs-body);
    line-height: 20px;
    padding: 1px var(--sp-1);
    border-radius: var(--rad-tag);
    color: var(--hud-ink);
    user-select: none;
  }
  .resplit-token.is-left {
    background: color-mix(in srgb, var(--accent-ui) 28%, transparent);
  }
  .resplit-token.is-right {
    background: color-mix(in srgb, var(--warn) 24%, transparent);
  }
  .resplit-cut {
    appearance: none;
    border: 0;
    padding: 0;
    width: 6px;
    height: 20px;
    border-radius: 3px;
    background: transparent;
    cursor: pointer;
    position: relative;
    flex: 0 0 auto;
  }
  .resplit-cut::after {
    content: '';
    position: absolute;
    left: 2px;
    top: 3px;
    bottom: 3px;
    width: 2px;
    border-radius: 1px;
    background: transparent;
  }
  .resplit-cut:hover::after {
    background: var(--hud-ink-2);
  }
  .resplit-cut.is-active::after {
    left: 1.5px;
    top: 1px;
    bottom: 1px;
    width: 3px;
    background: var(--hud-accent);
  }
</style>
