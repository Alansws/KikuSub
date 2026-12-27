<script lang="ts">
  /**
   * 走带条右侧「精听与吸附」弹层：收纳浓缩播放、单句末停顿与磁吸吸附开关。
   */
  import Icon from '../Icon.svelte';
  import { MacButton, PopoverControl, ToggleSwitch } from '../ui';
  import { condensed, toggleAutoPause, toggleSkipSilence } from '../../lib/condensedState.svelte';
  import { comboOf, formatCombo } from '../../lib/shortcuts.svelte';
  import { snapPrefs, toggleSnap } from '../../lib/snapPrefs.svelte';

  const activeModes = $derived(
    [condensed.skipSilence ? '浓缩' : '', condensed.autoPauseAfterCue ? '句停' : ''].filter(
      Boolean,
    ),
  );
  const isActive = $derived(activeModes.length > 0);
  const triggerLabel = $derived(activeModes.length ? activeModes.join('·') : '精听');
  const condensedKey = $derived(formatCombo(comboOf('review.toggleCondensed')));
  const autoPauseKey = $derived(formatCombo(comboOf('review.toggleAutoPause')));
  const snapKey = $derived(formatCombo(comboOf('review.toggleSnap')));
</script>

<div class="playback-modes">
  <PopoverControl align="right" width={236} variant="sheet" ariaLabel="精听与吸附选项">
    {#snippet trigger({ open, toggle })}
      <MacButton
        variant="ghost"
        size="sm"
        active={open || isActive}
        ariaExpanded={open}
        class="mode-trigger"
        onclick={toggle}
        title="精听模式与磁吸吸附"
      >
        <Icon name="sliders" size={11} /><span>{triggerLabel}</span>
      </MacButton>
    {/snippet}

    {#snippet children()}
      <div class="mode-sheet">
        <div class="mode-row" data-condensed-skip>
          <div class="mode-copy">
            <span class="mode-title">浓缩播放</span>
            <span class="mode-sub">跳过长静音段{condensedKey !== '—' ? `（${condensedKey}）` : ''}</span>
          </div>
          <ToggleSwitch
            size="sm"
            checked={condensed.skipSilence}
            onclick={toggleSkipSilence}
            ariaLabel="浓缩播放"
          />
        </div>
        <div class="mode-row" data-condensed-autopause>
          <div class="mode-copy">
            <span class="mode-title">单句末停顿</span>
            <span class="mode-sub">播完当前句自动暂停{autoPauseKey !== '—' ? `（${autoPauseKey}）` : ''}</span>
          </div>
          <ToggleSwitch
            size="sm"
            checked={condensed.autoPauseAfterCue}
            onclick={toggleAutoPause}
            ariaLabel="单句末停顿"
          />
        </div>
        <div class="mode-sep" aria-hidden="true"></div>
        <div class="mode-row" data-snap-toggle>
          <div class="mode-copy">
            <span class="mode-title">磁吸吸附</span>
            <span class="mode-sub">拖字幕边缘自动对齐{snapKey !== '—' ? `（${snapKey}）` : ''}</span>
          </div>
          <ToggleSwitch
            size="sm"
            checked={snapPrefs.enabled}
            onclick={toggleSnap}
            ariaLabel="磁吸吸附"
          />
        </div>
      </div>
    {/snippet}
  </PopoverControl>
</div>

<style>
  .playback-modes {
    display: inline-flex;
    align-items: center;
    flex: 0 0 auto;
  }
  .playback-modes :global(.mode-trigger) {
    flex: 0 0 auto;
    gap: var(--sp-1);
    padding: 0 var(--sp-2);
    font-size: var(--fs-sm);
  }
  .mode-sheet {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
  .mode-row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-3);
  }
  .mode-copy {
    display: flex;
    flex-direction: column;
    gap: 2px;
    min-width: 0;
  }
  .mode-title {
    font-size: var(--fs-sm);
    line-height: 1.3;
    font-weight: 500;
    color: var(--ink);
  }
  .mode-sub {
    font-size: var(--fs-label);
    line-height: 1.3;
    color: var(--ink-3);
  }
  .mode-sep {
    height: 1px;
    background: var(--line-2);
  }
</style>
