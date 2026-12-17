<script lang="ts">
  /**
   * 核对台视频下方的「播放走带」行 + 「时间轴工具」行。
   *
   * 2026-11-24 从 `ReviewView.svelte` 纯搬运（Phase 0，视觉零变化）：
   * 那个文件有行数预算（只许变短），而这两行是完整的小界面单元，状态全在
   * ReviewView 里，这里只读 props + 回调。
   *
   * 两条契约不能动（red line 6）：
   * - 进度条复用 `click-to-seek` 的同一个擦洗器（`onTrackDown/Move/Up` 由父组件给），
   *   禁止在这里另起一套 seek；
   * - 缩放步进 `duration/69` 由 `lib/timelineView.ts` 决定，这里只调 `onZoomAt`。
   */
  import Icon from '../Icon.svelte';
  import ChapterDraftBar from '../ChapterDraftBar.svelte';
  import ReviewGlossaryEntry from '../glossary/ReviewGlossaryEntry.svelte';
  import SelectionBar from '../SelectionBar.svelte';
  import AudioRescueBar from './AudioRescueBar.svelte';
  import ReviewRateControl from './ReviewRateControl.svelte';
  import { MacButton } from '../ui';
  import { condensed, toggleAutoPause, toggleSkipSilence } from '../../lib/condensedState.svelte';
  import { formatDuration, tc } from '../../lib/time';

  let {
    playing = false,
    time = 0,
    duration = 0,
    progressPct = 0,
    fps = null,
    trackDrag = false,
    zoomX = 1,
    sliderValue = 0,
    follow = true,
    selection = null,
    laneSelection = [],
    rangeBusy = false,
    focusTitle = '',
    ontogglePlay,
    onTrackDown,
    onTrackMove,
    onTrackUp,
    onZoomAt,
    onZoomSlider,
    onFit,
    onToggleFollow,
    onDelete,
    onTranscribe,
    onFocusSelection,
    onSendSelection,
    onSeekSelection,
    onClearLane,
    onClearSelection,
  }: {
    playing?: boolean;
    time?: number;
    duration?: number;
    progressPct?: number;
    fps?: number | null;
    trackDrag?: boolean;
    zoomX?: number;
    sliderValue?: number;
    follow?: boolean;
    selection?: { start: number; end: number } | null;
    laneSelection?: string[];
    rangeBusy?: boolean;
    focusTitle?: string;
    ontogglePlay: () => void;
    onTrackDown: (e: PointerEvent) => void;
    onTrackMove: (e: PointerEvent) => void;
    onTrackUp: (e: PointerEvent) => void;
    onZoomAt: (time: number, factor: number) => void;
    onZoomSlider: (e: Event) => void;
    onFit: () => void;
    onToggleFollow: () => void;
    onDelete: () => void;
    onTranscribe: () => void;
    onFocusSelection: () => void;
    onSendSelection: () => void;
    onSeekSelection: () => void;
    onClearLane: () => void;
    onClearSelection: () => void;
  } = $props();
</script>

<div class="transport">
  <MacButton
    variant="secondary"
    size="sm"
    icon
    class="playbtn"
    onclick={ontogglePlay}
    title="播放 / 暂停（空格）"
    ariaLabel={playing ? '暂停' : '播放'}
  >
    <Icon name={playing ? 'pause' : 'play'} size={11} />
  </MacButton>
  <span
    class="tp-time"
    title={fps ? `${fps.toFixed(3)} fps` : '未探测到帧率，逐帧按 30fps 步进'}
  >
    {tc(time)}
  </span>
  <!-- 倍速胶囊常驻（2026-12-11）：原来只有非 1× 时出现，1× 时没有任何入口，
       这正是「不知道能调」的原因。点开是对数滑杆 + 九档预设。 -->
  <ReviewRateControl />
  <div
    class="tp-track"
    class:dragging={trackDrag}
    role="slider"
    tabindex="-1"
    aria-label="播放进度"
    aria-valuemin="0"
    aria-valuemax={duration}
    aria-valuenow={time}
    onpointerdown={onTrackDown}
    onpointermove={onTrackMove}
    onpointerup={onTrackUp}
    onpointercancel={onTrackUp}
    title="拖动逐帧预览画面"
  >
    <div class="tp-rail">
      <div class="tp-fill" style="width:{progressPct}%"></div>
    </div>
    <div class="tp-knob" style="left:{progressPct}%"></div>
  </div>
  <span class="tp-dur">{formatDuration(duration)}</span>

  <!-- 缩放 / 全景 / 聚焦 / 跟随（2026-11-24 Phase 2：与播放行合并成一条 34px）。
       润色 / 导出在顶栏，代理与原文 / 译文轨的导入删除在「⋯」里。 -->
  <div class="tl-sep" aria-hidden="true"></div>
  <!-- 第二组：波形缩放 / 适配（与左侧播放倍速用图标区分：缩放=放大镜，倍速=仪表盘）。 -->
  <div class="zoom-group" role="group" aria-label="波形缩放与适配">
    <span class="zoom-ico" title="波形缩放倍率（不是播放倍速）" aria-hidden="true">
      <Icon name="search" size={11} />
    </span>
    <MacButton
      variant="ghost"
      size="sm"
      icon
      class="zbtn"
      onclick={() => onZoomAt(time, 1.5)}
      title="缩小波形"
      ariaLabel="缩小波形"
    >
      <Icon name="minus" size={12} />
    </MacButton>
    <input
      class="zoom-slider"
      type="range"
      min="0"
      max="100"
      step="1"
      value={sliderValue}
      style="--zoom-pct:{sliderValue}%"
      oninput={onZoomSlider}
      title="波形缩放"
      aria-label="波形缩放"
    />
    <MacButton
      variant="ghost"
      size="sm"
      icon
      class="zbtn"
      onclick={() => onZoomAt(time, 1 / 1.5)}
      title="放大波形（滚轮 / 捏合同效）"
      ariaLabel="放大波形"
    >
      <Icon name="plus" size={12} />
    </MacButton>
    <span class="zoom-x" title="波形缩放倍率（不是播放倍速）">{zoomX >= 10 ? Math.round(zoomX) : zoomX.toFixed(1)}×</span>
  </div>
  <MacButton variant="ghost" size="sm" class="mini-text" onclick={onFit} title="显示全片">全景</MacButton>
  <div class="tl-sep" aria-hidden="true"></div>
  <div class="grow"></div>
  <!-- 第三组：跟随 / 专名 / 选区与章节上下文。 -->
  <!--
    跟随是**布尔开关**（§2.3「布尔开关状态」一栏）：工具栏里用
    `MacButton ghost` 的标准 pressed 态（`--accent-soft` + `--accent-text`），
    不再私写白色凸起胶囊。
  -->
  <MacButton
    variant="ghost"
    size="sm"
    active={follow}
    ariaPressed={follow}
    class="follow-pill"
    onclick={onToggleFollow}
    title={follow
      ? '跟随中：播放与跳转时保持播放头在视窗内；缩放/平移不会关闭它'
      : '开启后，播放或跳转字幕时波形会跟随播放头'}
  >
    <i aria-hidden="true"></i>{follow ? '跟随中' : '跟随'}
  </MacButton>
  <MacButton
    variant="ghost"
    size="sm"
    active={condensed.skipSilence}
    ariaPressed={condensed.skipSilence}
    class="follow-pill"
    data-condensed-skip
    onclick={toggleSkipSilence}
    title="浓缩播放：跳过长静音段"
  >
    <i aria-hidden="true"></i>浓缩
  </MacButton>
  <MacButton
    variant="ghost"
    size="sm"
    active={condensed.autoPauseAfterCue}
    ariaPressed={condensed.autoPauseAfterCue}
    class="follow-pill"
    data-condensed-autopause
    onclick={toggleAutoPause}
    title="单句末自动暂停（空格继续）"
  >
    <i aria-hidden="true"></i>句停
  </MacButton>

  <!-- 专名词表主入口（2026-12-13 Q1-S3）：精校主战场原来完全没有这个词表的入口。 -->
  <ReviewGlossaryEntry />

  <ChapterDraftBar />

  <AudioRescueBar />

  <SelectionBar
    {selection}
    {laneSelection}
    {rangeBusy}
    onDelete={onDelete}
    onTranscribe={onTranscribe}
    onFocus={onFocusSelection}
    onSendSelection={onSendSelection}
    onSeekSelection={onSeekSelection}
    onClearLane={onClearLane}
    onClearSelection={onClearSelection}
  />
</div>

<style>
  /* 单行走带条 34px（2026-11-24 Phase 2）：左 = 播放 + 等宽时间码 + 进度 + 时长，
     右 = 缩放 / 全景 / 聚焦 / 跟随。原来拆两行（32 + 30 + 间距）白吃掉 35px 垂直高度。 */
  /* 走带与时间轴、字幕表共用一条 16px 页边（2026-11-25 Step 4.2）。
     原来这里是 26px：比时间轴宽 10px，播放按钮那一路左缘和波形对不齐。 */
  .transport {
    position: relative;
    display: flex;
    align-items: center;
    gap: 9px;
    height: 34px;
    flex: 0 0 34px;
    margin-top: var(--sp-1);
    padding: 0 var(--sp-4);
  }
  .transport :global(.playbtn) {
    width: 24px;
    height: 24px;
    flex: 0 0 24px;
    padding: 0;
    border-radius: var(--rad-pill);
  }
  .transport :global(.playbtn:hover) {
    border-color: var(--accent-line);
    color: var(--accent);
  }
  .tp-time {
    font-size: 12px;
    line-height: 16px;
    font-variant-numeric: tabular-nums;
    color: var(--ink);
    font-family: var(--font-mono);
    letter-spacing: -0.01em;
    white-space: nowrap;
    min-width: 84px;
  }
  .tp-dur {
    font-size: 12px;
    line-height: 16px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
    font-family: var(--font-mono);
    min-width: 38px;
    text-align: right;
  }
  .tp-track {
    flex: 1 1 auto;
    min-width: 60px;
    height: 16px; /* 比视觉轨道高：4px 的细线根本捏不住 */
    position: relative;
    cursor: pointer;
    touch-action: none;
    display: flex;
    align-items: center;
  }
  .tp-track::before {
    /* 悬停时给一条淡淡的底，提示这里可拖动 */
    content: '';
    position: absolute;
    inset: -2px -4px;
    border-radius: 4px;
    background: transparent;
    transition: background 120ms var(--ease);
  }
  .tp-track:hover::before,
  .tp-track.dragging::before {
    background: var(--accent-soft);
  }
  .tp-rail {
    position: relative;
    width: 100%;
    height: 3px;
    border-radius: 2px;
    background: var(--line);
    transition: height var(--dur-fast) var(--ease);
  }
  .tp-track:hover .tp-rail,
  .tp-track.dragging .tp-rail {
    height: 5px;
  }
  .tp-fill {
    position: absolute;
    inset: 0 auto 0 0;
    border-radius: 2px;
    background: var(--accent-ui);
  }
  .tp-knob {
    position: absolute;
    top: 50%;
    width: 9px;
    height: 9px;
    margin-left: -4.5px;
    border-radius: 50%;
    background: var(--raise);
    border: 1px solid var(--accent-ui);
    box-shadow: 0 1px 2px rgba(27, 39, 64, 0.18);
    transform: translateY(-50%);
    transition: transform var(--dur-fast) var(--ease);
  }
  .tp-track:hover .tp-knob,
  .tp-track.dragging .tp-knob {
    transform: translateY(-50%) scale(1.18);
  }

  /* 时间线第二行：只放时间轴工具 */
  /* 播放行与缩放行之间的竖分隔线：比一整行高度便宜得多 */
  .tl-sep {
    width: 1px;
    height: 14px;
    flex: 0 0 1px;
    background: var(--separator);
  }
  /* 这一行在小窗口里会挤：每个控件声明「不收缩、不折字」，
     让可收缩的只剩进度条本身（否则「全景」会被压成竖排两个字）。 */
  .zoom-group {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    flex: 0 0 auto;
  }
  .zoom-ico {
    display: inline-flex;
    align-items: center;
    color: var(--ink-3);
    margin-right: 1px;
  }
  .transport :global(.zbtn) {
    flex: 0 0 20px;
    width: 20px;
    height: 20px;
    padding: 0;
  }
  .zoom-slider {
    appearance: none;
    width: 64px;
    height: 14px;
    background: transparent;
    cursor: default;
  }
  /* 和播放进度同一种滑块语言：已选段实心 accent + 凹槽轨道 */
  .zoom-slider::-webkit-slider-runnable-track {
    height: 4px;
    border-radius: 2px;
    background: linear-gradient(
      to right,
      var(--accent-ui) var(--zoom-pct, 0%),
      var(--line) var(--zoom-pct, 0%)
    );
  }
  .zoom-slider::-webkit-slider-thumb {
    appearance: none;
    width: 10px;
    height: 10px;
    margin-top: -3px;
    border-radius: 50%;
    background: var(--accent-ui);
    border: 0;
    box-shadow: 0 1px 2px rgba(27, 39, 64, 0.28);
  }
  .zoom-slider:hover::-webkit-slider-thumb {
    box-shadow: 0 0 0 3px var(--accent-soft);
  }
  .zoom-x {
    font-size: var(--fs-mono);
    line-height: 16px;
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
    min-width: 32px;
    text-align: right;
    font-family: var(--font-mono);
  }
  .transport :global(.mini-text) {
    flex: 0 0 auto;
    padding: 0 7px;
  }
  .grow {
    flex: 1;
  }
  /* 跟随是「开关」，走 MacButton 的标准 pressed 态（`--accent-soft` 底 +
     `--accent-text` 字，由 `active` 属性提供）。原来这里自绘了白色凸起胶囊 +
     `--shadow-seg` —— 那是**分段控件的选中语法**，混在左侧扁平的 ghost 工具
     （全景 / 聚焦）旁边看着像「误激活」。这里只留小圆点与紧凑内边距。 */
  .transport :global(.follow-pill) {
    flex: 0 0 auto;
    gap: 5px;
    padding: 0 var(--sp-2);
    font-size: 11.5px;
  }
  .transport :global(.follow-pill i) {
    width: 5px;
    height: 5px;
    border-radius: 50%;
    background: var(--ink-muted);
  }
  .transport :global(.follow-pill.ui-btn-active i) {
    background: var(--accent-ui);
  }
  .tl-spacer {
    flex: 1;
  }
  /* 小窗口（≤1220）先把缩放滑杆让出去：± 与倍率读数仍在，一条滑杆排不下时
     它是最先可以让位的东西（滚轮 / 捏合仍然缩放）。 */
  @media (max-width: 1220px) {
    .zoom-slider {
      display: none;
    }
    .transport {
      gap: 7px;
    }
  }
  /* 紧凑模式：走带行收紧 7px；规则从父组件搬回来（scoped 样式跨不过组件边界）。 */
  @media (max-width: 900px) {
    .transport {
      gap: 7px;
    }
  }
</style>
