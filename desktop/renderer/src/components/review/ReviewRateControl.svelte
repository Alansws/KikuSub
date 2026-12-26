<script lang="ts">
  /**
   * 走带条上的倍速控件：常驻胶囊 + 浮层（读数与 ±0.1 微调 + 对数刻度滑杆 + 5 档分段条 + 键位提示）。
   *
   * 2026-12-11 用户报障「倍速播放支持无极，现在 1.5 倍和 2 倍不够用」。当时
   * 倍速标签是 `{#if rate !== 1}` 才渲染的，**1× 时界面上根本没有入口**——这也是
   * 「不知道能调」的直接原因。所以这颗胶囊改成常驻，点开就是一个连续可调的滑杆。
   *
   * 三条口径（与 `lib/playbackRate.ts` 的注释对应）：
   * 1. 滑杆是对数刻度：`1×` 正好在正中，`2×` 在 75%，两侧对称。
   * 2. 拖动与微调**不 toast**（`oninput` 每帧都触发，会刷屏）；键盘与分段预设才提示。
   * 3. 浮层必须走 `PopoverControl`（portal + 视口夹紧）：它贴着走带条，
   *    手写 `position: absolute` 会被祖先的 `overflow` 裁掉
   *    （`desktop/test/popover-portal-guard.test.cjs` 拦这条）。
   */
  import Icon from '../Icon.svelte';
  import { IconButton, MacButton, PopoverControl } from '../ui';
  import {
    KEY_STEP,
    MAX_RATE,
    MIN_RATE,
    PRESETS,
    rateToSlider,
    sliderToRate,
    speedLabel,
    stepRate,
  } from '../../lib/playbackRate';
  import { setRate, transport } from '../../lib/transport.svelte';

  const label = $derived(speedLabel(transport.rate));
  const sliderPos = $derived(rateToSlider(transport.rate));
  const isPreset = (rate: number) => Math.abs(transport.rate - rate) < 0.005;

  /** 滑杆拖动：连续值直接落，不 toast。 */
  function onSlide(e: Event) {
    setRate(sliderToRate(Number((e.currentTarget as HTMLInputElement).value)), {
      notify: false,
    });
  }
</script>

<div class="rate-control">
  <PopoverControl align="left" width={232} variant="sheet" ariaLabel="播放倍速">
    {#snippet trigger({ open, toggle })}
      <!-- 类名 `.tp-rate` 不能改：`tools/shots/verify_review_transport.mjs` 按它取元素。 -->
      <MacButton
        variant="ghost"
        size="sm"
        class="mini-text tp-rate"
        active={open}
        onclick={toggle}
        title="播放倍速（点开连续调节；不是波形缩放）"
        ariaLabel="播放倍速"
        ariaHaspopup="dialog"
        ariaExpanded={open}
      >
        <Icon name="gauge" size={11} /><span class="tp-rate-val">{label}</span>
      </MacButton>
    {/snippet}

    {#snippet children()}
      <div class="rate-panel">
        <div class="rate-head">
          <span class="rate-readout" data-rate-readout>{label}</span>
          <div class="rate-stepper">
            <IconButton
              label="降低倍速"
              hint="1"
              disabled={transport.rate <= MIN_RATE}
              onclick={() => setRate(stepRate(transport.rate, -KEY_STEP), { notify: false })}
            >
              <Icon name="minus" size={11} />
            </IconButton>
            <IconButton
              label="提高倍速"
              hint="3"
              disabled={transport.rate >= MAX_RATE}
              onclick={() => setRate(stepRate(transport.rate, KEY_STEP), { notify: false })}
            >
              <Icon name="plus" size={11} />
            </IconButton>
          </div>
        </div>
        <div class="rate-slider-wrap">
          <input
            class="rate-slider"
            type="range"
            min="0"
            max="100"
            step="0.5"
            value={sliderPos}
            style="--rate-pct:{sliderPos}%"
            oninput={onSlide}
            title="拖动调速（1/3 ±0.1×，⇧2 归 1×）"
            aria-label="播放倍速"
            data-rate-slider
          />
          <div class="rate-ticks" aria-hidden="true">
            <span class="rate-tick t-05">0.5×</span>
            <span class="rate-tick t-1 mid">1×</span>
            <span class="rate-tick t-2">2×</span>
            <span class="rate-tick t-4">4×</span>
          </div>
        </div>
        <div class="rate-presets" role="tablist" aria-label="常用倍速">
          {#each PRESETS as preset (preset)}
            <button
              type="button"
              role="tab"
              class="rate-preset"
              class:active={isPreset(preset)}
              aria-selected={isPreset(preset)}
              data-rate-preset={preset}
              onclick={() => setRate(preset, { notify: true })}
            >
              {speedLabel(preset)}
            </button>
          {/each}
        </div>
        <div class="rate-keys">1/3 ±0.1 · ⇧1/3 ±0.5 · ⇧2 归 1×</div>
      </div>
    {/snippet}
  </PopoverControl>
</div>

<style>
  /* 胶囊常驻：1× 时也在，宽度按 `2.75×` 留够，免得调节时整条走带左右抖。 */
  .rate-control {
    display: inline-flex;
    align-items: center;
    flex: 0 0 auto;
  }
  .rate-control :global(.tp-rate) {
    height: 22px;
    min-width: 42px;
    padding: 0 6px;
    gap: var(--sp-1);
    color: var(--accent-text);
    font-size: var(--fs-label);
    font-variant-numeric: tabular-nums;
    justify-content: center;
  }
  .rate-panel {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
  .rate-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
  }
  .rate-readout {
    font-size: var(--fs-heading);
    font-weight: 600;
    font-family: var(--font-mono);
    line-height: 20px;
    color: var(--ink);
    font-variant-numeric: tabular-nums;
  }
  .rate-stepper {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
  }
  .rate-slider-wrap {
    display: flex;
    flex-direction: column;
    gap: 2px;
  }
  /* 与走带条同一套滑块语言：已选段实心 accent + 凹槽轨道。 */
  .rate-slider {
    appearance: none;
    width: 100%;
    height: 16px;
    margin: 0;
    background: transparent;
    cursor: default;
  }
  .rate-slider::-webkit-slider-runnable-track {
    height: 4px;
    border-radius: 2px;
    background: linear-gradient(
      to right,
      var(--accent-ui) var(--rate-pct, 0%),
      var(--line) var(--rate-pct, 0%)
    );
  }
  .rate-slider::-webkit-slider-thumb {
    appearance: none;
    width: 11px;
    height: 11px;
    margin-top: -3.5px;
    border-radius: 50%;
    background: var(--accent-ui);
    border: 0;
    box-shadow: 0 1px 2px rgba(27, 39, 64, 0.28);
  }
  .rate-slider:hover::-webkit-slider-thumb {
    box-shadow: 0 0 0 3px var(--accent-soft);
  }
  .rate-ticks {
    position: relative;
    height: 14px;
  }
  .rate-tick {
    position: absolute;
    top: 0;
    font-size: var(--fs-mono);
    line-height: 14px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }
  .rate-tick.t-05 {
    left: 25%;
    transform: translateX(-50%);
  }
  .rate-tick.t-1 {
    left: 50%;
    transform: translateX(-50%);
  }
  .rate-tick.t-2 {
    left: 75%;
    transform: translateX(-50%);
  }
  .rate-tick.t-4 {
    right: 0;
  }
  .rate-tick.mid {
    color: var(--ink-2);
    font-weight: 600;
  }
  .rate-presets {
    display: grid;
    grid-template-columns: repeat(5, 1fr);
    gap: 2px;
    height: 26px;
    padding: 2px;
    border-radius: var(--rad-seg);
    background: var(--seg-track);
  }
  .rate-preset {
    appearance: none;
    border: 0;
    background: transparent;
    color: var(--ink-2);
    font: inherit;
    font-size: var(--fs-label);
    line-height: 22px;
    font-variant-numeric: tabular-nums;
    height: 22px;
    padding: 0;
    text-align: center;
    border-radius: var(--rad-tab);
    cursor: pointer;
    transition:
      background var(--dur-fast) var(--ease),
      color var(--dur-fast) var(--ease);
  }
  .rate-preset:hover {
    color: var(--ink);
  }
  /* 当前值高亮：实心 accent 分段滑块（不写主题分支）。 */
  .rate-preset.active {
    background: var(--accent-ui);
    color: var(--on-accent);
    font-weight: 600;
  }
  .rate-keys {
    white-space: nowrap;
    font-size: var(--fs-label);
    line-height: 14px;
    color: var(--ink-3);
    text-align: center;
  }
</style>
