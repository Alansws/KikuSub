<script lang="ts">
  /**
   * 选区工具条：时间框选、轨道多选、以及「⇧ 连选」出来的两者同时存在。
   *
   * 从 `ReviewView.svelte` 抽出来的原因有两条：
   * - 那个文件有行数预算（只许变短），而这一块是一个完整的小界面单元；
   * - 批量复核入口已按产品决定删除（Q1/R1）；单句复核仍留在检查器与质检面板。
   *
   * 组件不拥有状态：选区归 ReviewView 管，这里只读 + 回调。
   * 两种选中同时存在时只出一根条：先报块数，再报时间范围，删除与转写一起给，
   * 否则 ⇧ 连选后时间选区会被「该不该显示」的条件藏掉。
   */
  import Icon from './Icon.svelte';
  import { CheckBox, FloatingPill, MacButton } from './ui';
  import { tcShort } from '../lib/time';
  import { vocalSeparation } from '../lib/vocalSeparation.svelte';
  import { audioRescue, rescueBar, rescueRange } from '../lib/audioRescue.svelte';
  import { extractVisualTextRange, cancelVisualTextExtract, handoff } from '../lib/handoff.svelte';

  let {
    selection = null,
    laneSelection = [],
    rangeBusy = false,
    onDelete,
    onTranscribe,
    onFocus,
    onSendSelection,
    onSeekSelection,
    onClearLane,
    onClearSelection,
  }: {
    selection?: { start: number; end: number } | null;
    laneSelection?: string[];
    rangeBusy?: boolean;
    onDelete: () => void;
    onTranscribe: () => void;
    onFocus: () => void;
    onSendSelection: () => void;
    onSeekSelection: () => void;
    onClearLane: () => void;
    onClearSelection: () => void;
  } = $props();

  const laneCount = $derived(laneSelection.length);

  /** 勾了「急救」时按同一个选区生成候选（只读，不写字幕）。 */
  function rescueSelection() {
    if (!selection) return;
    void rescueRange(selection.start, selection.end);
  }

  function clearAll() {
    onClearLane();
    if (selection) onClearSelection();
  }

  /** 识别进行中时按钮变成「取消」：长选区可能要跑几十秒，必须能中途放弃。 */
  const ocrBusyHere = $derived(handoff.ocrBusy && handoff.ocrBusyId === '__selection__');

  function extractSelectionOcr() {
    if (!selection) return;
    if (handoff.ocrBusy) {
      // 本次选区正在识别 → 取消；别的入口在跑 → 只提示，不打断它
      if (ocrBusyHere) cancelVisualTextExtract();
      return;
    }
    void extractVisualTextRange(selection.start, selection.end);
  }
</script>

{#if laneCount > 1 || selection}
  <div class="sel-hud-anchor">
    <FloatingPill class="sel-bar" position="static" ariaLabel="选区操作">
      <span class="sel-info">
        {#if laneCount > 1}
          <span class="sel-count">已选 {laneCount} 块</span>
        {/if}
        {#if selection}
          <span class="sel-range">{tcShort(selection.start)} → {tcShort(selection.end)}</span>
          <b>{(selection.end - selection.start).toFixed(2)}s</b>
        {:else}
          <b>可一起删除</b>
        {/if}
      </span>

      <span class="hud-sep" aria-hidden="true"></span>

      <div class="hud-actions">
        {#if laneCount > 1}
          <MacButton
            variant="destructive"
            size="sm"
            class="hud-btn hud-danger"
            onclick={onDelete}
            title="删除选中的全部字幕（⌘Z 可撤销）"
          >
            <Icon name="trash" size={11} />删除
          </MacButton>
        {/if}
        {#if selection}
          <MacButton
            variant="ghost"
            size="sm"
            class="hud-btn"
            onclick={onSeekSelection}
            title="只播放选区"
          >
            <Icon name="play" size={10} />试听
          </MacButton>
          <label
            class="sel-sep"
            title="人声分离（强 BGM / 歌曲）：只对本次选区生效；首次会下载约 80MB 权重，分离结果会缓存"
          >
            <CheckBox bind:checked={vocalSeparation.enabled} ariaLabel="人声分离" />
            <span>分离</span>
          </label>
          <label
            class="sel-sep sel-rescue"
            title="音频急救：从原始立体声取音，生成 4 条候选轨（左声道 / 右声道 / 单声道 / 单声道+局部电平归一化）供逐条试听。勾上后「转写选区」只生成候选、不写字幕；听完点「采纳」才写入（一步 ⌘Z 可退）。"
          >
            <CheckBox bind:checked={audioRescue.enabled} ariaLabel="音频急救" />
            <span>急救</span>
          </label>
          <MacButton
            variant="primary"
            size="sm"
            class="hud-primary"
            onclick={audioRescue.enabled ? rescueSelection : onTranscribe}
            disabled={rangeBusy || rescueBar.running}
            title={audioRescue.enabled
              ? '只生成 4 条候选轨供试听，不写字幕；听完点「采纳」才写入'
              : '按当前参数转写选区并写入'}
          >
            {#if rangeBusy || rescueBar.running}
              <span class="spin"></span>{audioRescue.enabled ? '生成中' : '转写中'}
            {:else}
              <Icon name="wave" size={11} />{audioRescue.enabled ? '生成候选' : '转写选区'}
            {/if}
          </MacButton>
          <MacButton
            variant="ghost"
            size="sm"
            class="hud-btn"
            onclick={extractSelectionOcr}
            disabled={rangeBusy || (handoff.ocrBusy && !ocrBusyHere)}
            title={ocrBusyHere
              ? '点击取消当前画面文字识别'
              : '提取选区内的画面文字：动态实拍镜头里连续多张解说卡会自动切出各自的出现/隐藏时间；选中空占位块时会原地替换成多条（可 ⌘Z 一步撤回）'}
          >
            {#if ocrBusyHere}
              <span class="spin"></span>取消
            {:else}
              <Icon name="sparkle" size={11} />画面文字
            {/if}
          </MacButton>
          <MacButton
            variant="ghost"
            size="sm"
            class="hud-btn"
            onclick={onSendSelection}
            title="把当前起止时间（含在音轨上微调后的结果）填到转写页的局部区间"
          >
            同步到转写页
          </MacButton>
          <MacButton
            variant="ghost"
            size="sm"
            class="hud-btn"
            onclick={onFocus}
            title="放大到选区"
          >
            聚焦
          </MacButton>
        {/if}
        <MacButton
          variant="ghost"
          size="sm"
          icon
          class="hud-btn hud-close"
          onclick={clearAll}
          title="取消选择"
          ariaLabel="取消选择"
        >
          <Icon name="close" size={10} />
        </MacButton>
      </div>
    </FloatingPill>
  </div>
{/if}

<style>
  /* 悬浮于波形上方（居中在走带条轴线上）：绝对定位不触发任何布局高度跳动 */
  .sel-hud-anchor {
    position: absolute;
    left: 50%;
    top: 50%;
    transform: translate(-50%, -50%);
    z-index: 30;
    max-width: calc(100% - var(--sp-4));
    pointer-events: none;
  }
  .sel-hud-anchor :global(.sel-bar) {
    pointer-events: auto;
    max-width: 100%;
    padding: 2px var(--sp-2) 2px 10px;
    gap: 5px;
    overflow-x: auto;
    scrollbar-width: none;
  }
  .sel-hud-anchor :global(.sel-bar::-webkit-scrollbar) {
    display: none;
  }

  .sel-info {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-size: var(--fs-mono);
    line-height: 16px;
    color: var(--hud-ink-2);
    font-variant-numeric: tabular-nums;
    font-family: var(--font-mono);
    white-space: nowrap;
  }
  .sel-info b {
    color: var(--hud-ink);
    font-weight: 600;
  }
  .sel-count {
    font-family: var(--font-sans);
    color: var(--hud-ink);
    font-weight: 500;
  }

  .hud-sep {
    width: 1px;
    height: 14px;
    flex: 0 0 1px;
    background: rgba(255, 255, 255, 0.16);
  }

  .hud-actions {
    display: inline-flex;
    align-items: center;
    gap: 2px;
    flex: 0 0 auto;
  }

  .sel-hud-anchor :global(.hud-btn) {
    color: var(--hud-ink);
    border-radius: var(--rad-pill);
    padding: 0 6px;
  }
  .sel-hud-anchor :global(.hud-btn:hover:not(:disabled)) {
    background: rgba(255, 255, 255, 0.14);
    color: var(--hud-ink);
  }
  .sel-hud-anchor :global(.hud-primary) {
    border-radius: var(--rad-pill);
    padding: 0 var(--sp-2);
  }
  /**
   * S2（2026-12 前端优化）：危险动作用**令牌**，不再硬编码 `#ff9c92`。
   *
   * 旧写法是亮色主题的固定值 —— 在暗色主题下碰巧合适，浅色主题（HUD 仍是
   * 暗底，但 --danger 是浅色主题的 #C43828）会显得突兀。现在走 `--danger`
   * 再用 color-mix 提亮，两套主题都对。
   */
  .sel-hud-anchor :global(.hud-danger) {
    background: color-mix(in srgb, var(--danger) 16%, transparent);
    border-color: color-mix(in srgb, var(--danger) 32%, transparent);
    color: color-mix(in srgb, var(--danger) 78%, white);
  }
  .sel-hud-anchor :global(.hud-danger:hover:not(:disabled)) {
    background: color-mix(in srgb, var(--danger) 28%, transparent);
    border-color: color-mix(in srgb, var(--danger) 50%, transparent);
  }
  .sel-hud-anchor :global(.hud-close) {
    width: 22px;
    height: 22px;
    padding: 0;
    color: var(--hud-ink-2);
  }

  .sel-sep {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    height: 24px;
    padding: 0 6px;
    border-radius: var(--rad-pill);
    font-size: 11.5px;
    color: var(--hud-ink-2);
    white-space: nowrap;
    cursor: default;
  }
  .sel-sep:hover {
    background: rgba(255, 255, 255, 0.08);
    color: var(--hud-ink);
  }
  .sel-sep input {
    margin: 0;
  }

  .spin {
    width: 9px;
    height: 9px;
    border-radius: 50%;
    border: 1.5px solid currentColor;
    border-top-color: transparent;
    animation: spin 650ms linear infinite;
  }
  @keyframes spin {
    to {
      transform: rotate(360deg);
    }
  }
  @media (max-width: 1220px) {
    .sel-range {
      display: none;
    }
  }
</style>
