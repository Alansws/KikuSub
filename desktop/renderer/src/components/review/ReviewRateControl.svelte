<script lang="ts">
  /**
   * 走带条上的倍速控件：常驻胶囊 + 浮层（对数滑杆 + 九档预设 + 键位提示）。
   *
   * 2026-12-11 用户报障「倍速播放支持无极，现在 1.5 倍和 2 倍不够用」。当时
   * 倍速标签是 `{#if rate !== 1}` 才渲染的，**1× 时界面上根本没有入口**——这也是
   * 「不知道能调」的直接原因。所以这颗胶囊改成常驻，点开就是一个连续可调的滑杆。
   *
   * 三条口径（与 `lib/playbackRate.ts` 的注释对应）：
   * 1. 滑杆是对数刻度：`1×` 正好在正中，`2×` 在 75%，两侧对称。
   * 2. 拖动**不 toast**（`oninput` 每帧都触发，会刷屏）；键盘与预设胶囊才提示。
   * 3. 浮层必须走 `PopoverControl`（portal + 视口夹紧）：它贴着走带条，
   *    手写 `position: absolute` 会被祖先的 `overflow` 裁掉
   *    （`desktop/test/popover-portal-guard.test.cjs` 拦这条）。
   */
  import Icon from '../Icon.svelte';
  import { MacButton, PopoverControl } from '../ui';
  import { PRESETS, rateToSlider, sliderToRate, speedLabel } from '../../lib/playbackRate';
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
  <PopoverControl align="left" width={224} variant="sheet" ariaLabel="播放倍速">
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
          <span class="rate-range">0.25×–4×</span>
        </div>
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
        <div class="rate-presets">
          {#each PRESETS as preset (preset)}
            <button
              type="button"
              class="rate-preset"
              class:active={isPreset(preset)}
              aria-pressed={isPreset(preset)}
              data-rate-preset={preset}
              onclick={() => setRate(preset, { notify: true })}
            >
              {speedLabel(preset)}
            </button>
          {/each}
        </div>
        <div class="rate-keys">1 / 3 ±0.1 · ⇧1 / ⇧3 ±0.5 · 2 暂停 · ⇧2 归 1×</div>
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
    font-size: 11px;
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
    align-items: baseline;
    justify-content: space-between;
    gap: var(--sp-2);
  }
  .rate-readout {
    font-size: 15px;
    font-weight: 600;
    line-height: 18px;
    color: var(--ink);
    font-variant-numeric: tabular-nums;
  }
  .rate-range {
    font-size: 11px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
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
  .rate-presets {
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    gap: var(--sp-1);
  }
  .rate-preset {
    appearance: none;
    border: 1px solid var(--line);
    background: transparent;
    color: var(--ink-2);
    font: inherit;
    font-size: 11px;
    line-height: 16px;
    font-variant-numeric: tabular-nums;
    height: 24px;
    padding: 0 var(--sp-1);
    text-align: center;
    border-radius: var(--rad-pill);
    cursor: pointer;
  }
  .rate-preset:hover {
    border-color: var(--accent-line);
    color: var(--ink);
  }
  /* 当前值高亮：实心 accent 胶囊，与走带条其它 pill 同一套语法（不写主题分支）。 */
  .rate-preset.active {
    border-color: var(--accent-ui);
    background: var(--accent-ui);
    color: var(--on-accent);
  }
  .rate-keys {
    font-size: var(--fs-label);
    line-height: 14px;
    color: var(--ink-3);
  }
</style>
