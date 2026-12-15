<script lang="ts">
  /**
   * 导出页监看舞台（清单 §4.2 / D3）。
   *
   * 「成片监看」标签与「互动画面 / 字幕精渲 / 字体特写」三段切换**已删除**：
   * 拖到任意时刻都能直接看画面，那三种模式本来就是同一件事的三种伪装。
   * 现在这里只有一件事——实时播视频 + 按目标画幅塑形 + **全模式实时叠字**，
   * 硬字幕/ASS 用 `exportStyleRender.ts` 按后端同一套公式做 1:1 还原
   * （字体 / 字重 / 字号 / 描边 / 阴影 / 边距 / 双语副行），软字幕与仅封装用清爽默认样式。
   * 顶栏右端只留「字幕显隐」+ 分隔线 +「回到核对台」。
   */
  import Icon from '../Icon.svelte';
  import { MacButton } from '../ui';
  import type { ExportAspect, ExportFitMode, SubtitleStylePayload } from '../../lib/api';
  import { targetAspectRatio } from '../../lib/exportHelpers';
  import { captionLayout, captionStyleVars } from '../../lib/exportStyleRender';
  import { exporter } from '../../lib/store.svelte';
  import { tcShort } from '../../lib/time';
  import type { Snippet } from 'svelte';

  let {
    videoSrc = '',
    hasMedia = false,
    hasVideo = true,
    poster = '',
    posterFit = 'cover',
    onpickcover,
    mediaWidth = 1280,
    mediaHeight = 720,
    planWidth = 0,
    planHeight = 0,
    aspect = 'source',
    fitMode = 'cover',
    aspectChanged = false,
    showBurnStyle = true,
    style,
    liveCaptionLines = [],
    playing = false,
    currentTime = 0,
    duration = 0,
    fps = 30,
    clipStart = 0,
    clipEnd = 0,
    loopSelection = false,
    disabled = false,
    onvideo,
    ontoggleplay,
    onstepframe,
    onmarkin,
    onmarkout,
    onjumpin,
    onjumpout,
    onloopchange,
    onimport,
    ontimeupdate,
    onplaystate,
    headExtra = undefined,
    headRight = undefined,
    active = true,
  }: {
    videoSrc?: string;
    hasMedia?: boolean;
    /** 片源本身有没有视频轨；纯音频且未挂封面时给一张引导卡，而不是黑框报错。 */
    hasVideo?: boolean;
    /** 纯音频 + 封面图（D3）：封面图的 `?proxy=1` 地址；空串表示没有封面。 */
    poster?: string;
    /** 引导卡里的「选择封面图」。 */
    onpickcover?: () => void;
    /** 封面图怎么摆：`cover` 铺满（默认）/ `contain` 完整显示。 */
    posterFit?: 'cover' | 'contain';
    mediaWidth?: number;
    mediaHeight?: number;
    planWidth?: number;
    planHeight?: number;
    aspect?: ExportAspect;
    fitMode?: ExportFitMode;
    aspectChanged?: boolean;
    showBurnStyle?: boolean;
    style: SubtitleStylePayload;
    liveCaptionLines?: string[];
    playing?: boolean;
    currentTime?: number;
    duration?: number;
    fps?: number;
    clipStart?: number;
    clipEnd?: number;
    loopSelection?: boolean;
    disabled?: boolean;
    onvideo?: (node: HTMLVideoElement | null) => void;
    ontoggleplay?: () => void;
    onstepframe?: (delta: number) => void;
    onmarkin?: () => void;
    onmarkout?: () => void;
    onjumpin?: () => void;
    onjumpout?: () => void;
    onloopchange?: (on: boolean) => void;
    onimport?: () => void;
    ontimeupdate?: (time: number) => void;
    onplaystate?: (playing: boolean) => void;
    /** 卡片头左侧插槽：导出范围（2026-12 · P4-2，子工具栏删掉后搬进这里）。 */
    headExtra?: Snippet;
    /** 卡片头右侧插槽：回到核对台（P4-2）。 */
    headRight?: Snippet;
    /** 当前是否停留在导出页：切走后释放 `<video>` 解码器（内存生命周期 P2）。 */
    active?: boolean;
  } = $props();

  let videoEl = $state<HTMLVideoElement | null>(null);
  let videoFailed = $state(false);
  let lastSrc = '';
  /**
   * 切离导出页超过 15 秒就把 `<video>` 的 src 摘掉（`load()` 释放解码器）。
   * 核对台的 `<video>` 因为 Keep-Alive 永远活着，两套 1080p/4K 硬件解码器同时
   * 常驻就是几百 MB——而导出页在后台根本不需要出帧。切回来时自动重新挂上。
   */
  let srcSuspended = $state(false);

  $effect(() => {
    if (active) {
      srcSuspended = false;
      return;
    }
    const timer = setTimeout(() => {
      videoEl?.pause();
      srcSuspended = true;
    }, 15_000);
    return () => clearTimeout(timer);
  });

  $effect(() => {
    onvideo?.(videoEl);
    return () => onvideo?.(null);
  });

  $effect(() => {
    if (videoSrc !== lastSrc) {
      lastSrc = videoSrc;
      videoFailed = false;
    }
  });

  const frameRatio = $derived(
    targetAspectRatio(aspect, mediaWidth, mediaHeight, planWidth, planHeight),
  );
  const isPortrait = $derived(frameRatio < 0.92);
  const hasRange = $derived(clipEnd > 0 && clipEnd > clipStart + 0.05);

  let captionsVisible = $state(true);

  const videoObjectFit = $derived(
    !aspectChanged || fitMode === 'cover' ? 'cover' : 'contain',
  );

  // 画框实际展示尺寸：字号必须跟着它走，否则监看里的字与成片对不上（清单 D3）。
  let boxW = $state(0);
  let boxH = $state(0);
  let boxEl = $state<HTMLDivElement | null>(null);
  let boxObserver: ResizeObserver | null = null;

  $effect(() => {
    boxObserver?.disconnect();
    if (!boxEl) return;
    boxW = boxEl.clientWidth;
    boxH = boxEl.clientHeight;
    // 相等短路 + rAF 节流：回调里直接写回尺寸会触发容器重排，再触发 ResizeObserver，
    // 形成「越量越变」的循环（现场 effect_update_depth_exceeded 的同款放大器）。
    let pending = 0;
    boxObserver = new ResizeObserver(() => {
      if (pending) return;
      pending = requestAnimationFrame(() => {
        pending = 0;
        if (!boxEl) return;
        const nextW = boxEl.clientWidth;
        const nextH = boxEl.clientHeight;
        if (nextW === boxW && nextH === boxH) return;
        boxW = nextW;
        boxH = nextH;
      });
    });
    boxObserver.observe(boxEl);
    return () => boxObserver?.disconnect();
  });

  // 字体栈与「副行自动配哪款」都由后端下发（`GET /api/export/styles`）：
  // 监看必须用**和后端烧录同一条回退链**，否则同一条字幕在两边字宽不一样（W4-5）。
  const captionFonts = $derived({
    stacks: Object.fromEntries(
      (exporter.styles?.fonts ?? []).map((font) => [font.key, font.css_stack]),
    ),
    secondaryAuto: exporter.styles?.secondary_auto ?? {},
  });
  const caption = $derived(
    boxW > 0 && boxH > 0
      ? captionLayout(style, boxW, boxH, captionFonts)
      : captionLayout(
          style,
          planWidth || mediaWidth || 1280,
          planHeight || mediaHeight || 720,
          captionFonts,
        ),
  );
  const captionStyleText = $derived(captionStyleVars(caption));
  // 只有硬字幕/ASS 才做 1:1 还原；软字幕与仅封装用清爽默认样式（但依然显示）。
  const faithful = $derived(Boolean(showBurnStyle));


  function handleTimeUpdate() {
    if (!videoEl) return;
    const t = videoEl.currentTime;
    ontimeupdate?.(t);
    if (loopSelection && hasRange && !videoEl.paused && t >= clipEnd - 0.02) {
      videoEl.pause();
      videoEl.currentTime = clipEnd;
      onplaystate?.(false);
    }
  }
</script>

<div class="stage-monitor">
  <div class="monitor-top">
    <!--
      2026-12 前端优化 · P4-2：原来导出页有一条独立的子工具栏（导出范围 /
      源片规格 / 回到核对台），和这张预览卡的卡片头信息重叠。现在**整条子工具栏
      删掉**，两个入口搬进卡片头：
        - 左：导出范围（`headExtra` 插槽）
        - 右：回到核对台（`headRight` 插槽）
    -->
    {#if headExtra}
      <div class="monitor-head-extra">{@render headExtra()}</div>
    {/if}
    <!--
      P4-3：规格**只留在底部规格卡一处**（G1 的 planSpec）。这里原来还有一行
      `640×360 · 740 KB · 7s`，和底部规格卡说的是同一件事。
    -->
    <div class="monitor-tools">
      {#if hasMedia}
        <!--
          「安全区」按钮已删（2026-12-10）：它是为 9:16 社媒导出准备的常驻入口，
          实际 95% 的时间是灰的（只有竖屏有意义），还占着舞台头的位置。
          以后真要做社媒预设，以「导出预设 = 抖音」的形式带回来，而不是常驻按钮。
        -->
        <!--
          「字幕」是**显隐开关**，必须有可见的开/关状态：旧版只写了 aria-pressed、
          没写 class:on，开与关长得一模一样；而且 eye / eye-off 两个图标在
          Icon.svelte 里根本不存在，按钮上只剩两个字。
        -->
        <button
          type="button"
          class="guide-btn"
          class:on={captionsVisible}
          aria-pressed={captionsVisible}
          onclick={() => (captionsVisible = !captionsVisible)}
          title={captionsVisible ? '隐藏监看画面上的字幕（不影响成片）' : '显示监看画面上的字幕'}
        >
          <Icon name={captionsVisible ? 'eye' : 'eye-off'} size={12} />字幕
        </button>
      {/if}
      {#if headRight}
        <span class="tools-sep" aria-hidden="true"></span>
        {@render headRight()}
      {/if}
    </div>
  </div>

  <div class="viewport-stage">
    {#if !hasMedia}
      <div class="preview-empty-box">
        <Icon name="film" size={24} />
        <div class="preview-empty">先导入视频并完成转写，即可监看画面、打入/出点并导出成片。</div>
        <MacButton variant="primary" size="sm" onclick={() => onimport?.()}>去导入</MacButton>
      </div>
    {:else}
      <!-- 成片比例画框：竖屏挺拔居中、横屏舒展铺满，永不被强拉变形 -->
      <div
        class="canvas-box"
        bind:this={boxEl}
        class:portrait={isPortrait}
        class:blur-bg={aspectChanged && fitMode === 'blur'}
        class:faithful={faithful}
        style={`aspect-ratio:${frameRatio.toFixed(4)};`}
      >
          {#if videoSrc && !videoFailed}
            <!--
              纯音频 + 封面图时 `<video>` 必须留在 DOM 里：声音、seek、倍速、入出点
              循环全靠它，只是把画面设成透明让封面 `<img>` 露出来（`pointer-events:none`
              避免它抢走点击播放）。
            -->
            <video
              bind:this={videoEl}
              src={srcSuspended ? undefined : videoSrc}
              preload="auto"
              playsinline
              class:hidden-by-poster={Boolean(poster)}
              style={`object-fit:${videoObjectFit};`}
              ontimeupdate={handleTimeUpdate}
              onplay={() => onplaystate?.(true)}
              onpause={() => onplaystate?.(false)}
              onended={() => onplaystate?.(false)}
              onerror={() => (videoFailed = true)}
              onclick={() => ontoggleplay?.()}
            >
              <track kind="captions" />
            </video>
          {:else}
            <div class="preview-empty">当前监看视频无法播放；可到核对台压制代理。</div>
          {/if}

          {#if poster}
            <img class="monitor-poster" src={poster} alt="" style={`object-fit:${posterFit};`} />
          {:else if !hasVideo}
            <!--
              纯音频还没选封面图（D4）：这里本来会是一块黑框 + 「无法播放」。
              说清「差什么、怎么补」，并给一颗直通按钮；右侧「导出字幕」页签不受影响。
            -->
            <div class="still-guide">
              <Icon name="wave" size={22} />
              <div class="still-guide-title">纯音频工程还没有绑定封面图</div>
              <div class="still-guide-sub">选择一张封面图后即可导出带字幕的视频</div>
              <MacButton variant="primary" size="sm" onclick={() => onpickcover?.()}>
                选择封面图
              </MacButton>
            </div>
          {/if}

          {#if captionsVisible && liveCaptionLines.length}
            <div class="live-caption" class:portrait={isPortrait} style={captionStyleText}>
              {#each liveCaptionLines as line, idx (idx)}
                <span class:secondary={liveCaptionLines.length > 1 && idx === 0}>{line}</span>
              {/each}
            </div>
          {/if}

      </div>
    {/if}
  </div>

  {#if hasMedia}
    <div class="transport-bar">
      <div class="tr-group">
        <button
          type="button"
          class="tr-btn primary"
          onclick={() => ontoggleplay?.()}
          title="播放 / 暂停（Space）"
          aria-label={playing ? '暂停' : '播放'}
        >
          <Icon name={playing ? 'pause' : 'play'} size={12} />
        </button>
        <button
          type="button"
          class="tr-btn"
          onclick={() => onstepframe?.(-1)}
          title={`上一帧（, · ${(1000 / Math.max(1, fps)).toFixed(0)}ms）`}
          aria-label="上一帧"
        >
          <Icon name="chevron-left" size={12} />
        </button>
        <button
          type="button"
          class="tr-btn"
          onclick={() => onstepframe?.(1)}
          title={`下一帧（. · ${(1000 / Math.max(1, fps)).toFixed(0)}ms）`}
          aria-label="下一帧"
        >
          <Icon name="chevron-right" size={12} />
        </button>
        <span class="tr-clock mono">
          <b>{tcShort(currentTime)}</b>
          <span class="sep">/</span>
          <span>{tcShort(duration)}</span>
        </span>
      </div>

      <div class="tr-group io-group">
        <button
          type="button"
          class="io-btn in"
          onclick={() => onmarkin?.()}
          {disabled}
          title="将当前播放头设为导出入点（快捷键 I）"
        >
          <span class="kbd">I</span>入点
        </button>
        <button
          type="button"
          class="io-btn out"
          onclick={() => onmarkout?.()}
          {disabled}
          title="将当前播放头设为导出出点（快捷键 O）"
        >
          <span class="kbd">O</span>出点
        </button>
        {#if hasRange}
          <!-- 走带条永远单行（.transport-bar 定高 26px + nowrap）：低频动作图标化，
               否则出现入/出点后多 4 个按钮，窄窗一折行就把视频区压矮 26px。 -->
          <button
            type="button"
            class="tr-btn icon"
            onclick={() => onjumpin?.()}
            title="跳到入点（[）"
            aria-label="跳到入点"
          >
            <Icon name="chevron-left" size={12} />
            <i class="bar" aria-hidden="true"></i>
          </button>
          <button
            type="button"
            class="tr-btn icon"
            onclick={() => onjumpout?.()}
            title="跳到出点（]）"
            aria-label="跳到出点"
          >
            <i class="bar" aria-hidden="true"></i>
            <Icon name="chevron-right" size={12} />
          </button>
          <button
            type="button"
            class="tr-btn icon"
            class:active={loopSelection}
            aria-pressed={loopSelection}
            onclick={() => onloopchange?.(!loopSelection)}
            title="仅播选区：播到出点自动停住，方便核对切口"
            aria-label="仅播选区"
          >
            <Icon name="loop" size={12} />
          </button>
          <!-- 「全片」按钮已删：裁切台头部已有「重置全片」，作用完全相同，
               两个入口说的是同一件事（快捷键 X 仍然有效）。 -->
        {/if}
      </div>
    </div>

  {/if}
</div>

<style>
  .stage-monitor {
    flex: 1 1 auto;
    min-height: 240px;
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
    padding: var(--sp-3);
    border-radius: var(--rad-card);
    background: var(--stage-bg);
    box-shadow:
      inset 0 0 0 1px var(--stage-frame),
      var(--shadow-video);
  }
  .monitor-top {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    min-width: 0;
    /* 舞台定高（契约 §3.8.2.3）：范围胶囊本身就是 28px，这里钉死同一个值，
       视频区的高度才不会被卡片头内容牵着走。 */
    flex: 0 0 28px;
    height: 28px;
  }
  .monitor-title {
    font-size: 12px;
    font-weight: 600;
    color: var(--hud-ink);
    white-space: nowrap;
    flex: 0 0 auto;
  }
  /* P4-2：卡片头左侧的「导出范围」入口（原是独立子工具栏）。 */
  .monitor-head-extra {
    display: flex;
    align-items: center;
    gap: var(--sp-3);
    min-width: 0;
    flex: 0 1 auto;
    overflow: hidden;
    /* 与右侧工具按钮拉开一点，避免两段读数贴成一串。 */
    padding-right: var(--sp-2);
  }
  .monitor-spec {
    font-size: 11px;
    color: var(--hud-ink-2);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .monitor-tools {
    margin-left: auto;
    display: flex;
    align-items: center;
    gap: 6px;
    flex: 0 0 auto;
  }
  .guide-btn {
    appearance: none;
    height: 22px;
    padding: 0 7px;
    border-radius: var(--rad-control);
    border: 1px solid var(--hud-border);
    background: rgba(255, 255, 255, 0.06);
    color: var(--hud-ink-2);
    font: inherit;
    font-size: 11px;
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    cursor: default;
  }
  .guide-btn:hover {
    color: var(--hud-ink);
    background: rgba(255, 255, 255, 0.12);
  }
  .guide-btn:disabled {
    opacity: 0.4;
    cursor: default;
  }
  .guide-btn.on {
    border-color: var(--accent);
    background: var(--accent-soft);
    color: var(--accent-text);
  }
  /* 预览辅助（字幕）与页面导航（核对台）之间的一条竖分隔。 */
  .tools-sep {
    width: 1px;
    height: 16px;
    margin: 0 2px;
    background: var(--hud-border);
    flex: 0 0 auto;
  }

  /**
   * 视频容器自适应撑满卡片高度（2026-12 前端优化 · P4-1）。
   *
   * 旧写法 `.viewport-stage { min-height:210px; max-height:46vh }` + `.canvas-box`
   * 的 `aspect-ratio`，两者叠在一起会在视频下方留一条**纯黑死区**（实测 70px）：
   * 舞台按 46vh 封顶，但画面按自己的宽高比居中，多出来的就是死地。
   *
   * 现在：舞台 `flex: 1 1 auto` 吃掉剩余高度（不再有 max-height），画面用
   * `height:100%` + `object-fit: contain`，横屏时不再因 aspect-ratio 留 letterbox。
   *
   * **硬约束（A4）**：底部裁切台（`ExportTrimTimeline`，`flex: 0 0 auto`）与规格卡
   * 必须有 `flex-shrink: 0` 保底 —— 在最小窗 1080×680 下绝不被视频区压扁或挤出视口。
   */
  .viewport-stage {
    position: relative;
    flex: 1 1 auto;
    min-height: 210px;
    width: 100%;
    display: flex;
    align-items: center;
    justify-content: center;
    overflow: hidden;
    border-radius: var(--rad-control);
    background: var(--stage-room);
  }
  .viewport-stage.zoomed {
    min-height: 140px;
    max-height: 280px;
  }
  .canvas-box {
    position: relative;
    /* 横屏：画框**撑满舞台**（宽高都 100%），画面在框内按比例缩放。
       旧写法是 `height: auto` + aspect-ratio —— 舞台比画面高，多出来的就是
       画面下方那条纯黑死区。 */
    width: 100%;
    height: 100%;
    max-width: 100%;
    max-height: 100%;
    background: #000;
    overflow: hidden;
    box-shadow: 0 0 0 1px rgba(255, 255, 255, 0.12);
    display: flex;
    align-items: center;
    justify-content: center;
  }
  /* 竖屏：画框是**窄高**的一条（按目标画幅比例算宽），居中摆在舞台里。 */
  .canvas-box.portrait {
    width: auto;
    height: 100%;
  }
  .canvas-box.blur-bg {
    background: radial-gradient(
      circle at 50% 45%,
      var(--stage-room-glow) 0%,
      var(--stage-room-mid) 75%,
      var(--stage-room-deep) 100%
    );
  }
  .canvas-box video,
  .canvas-box img {
    width: 100%;
    height: 100%;
    display: block;
    transition: opacity var(--dur) var(--ease);
  }
  .canvas-box video {
    /* 横屏时按比例缩满、不裁切；竖屏时铺满画框（构图由成片画幅决定）。 */
    object-fit: contain;
  }
  .canvas-box img {
    object-fit: contain;
  }
  /* 纯音频 + 封面图：`<video>` 透明留底负责出声，封面图铺在上面。 */
  .still-guide {
    position: absolute;
    inset: 0;
    z-index: 1;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: var(--sp-2);
    padding: var(--sp-4);
    text-align: center;
    color: var(--ink-3);
  }
  .still-guide-title {
    font-size: var(--fs-sm);
    font-weight: 550;
    color: var(--ink-2);
  }
  .still-guide-sub {
    font-size: var(--fs-label);
  }
  .canvas-box video.hidden-by-poster {
    opacity: 0;
    pointer-events: none;
  }
  .canvas-box .monitor-poster {
    position: absolute;
    inset: 0;
    z-index: 0;
  }
  .canvas-box.busy img,
  .zoom-wrap.busy img {
    opacity: 0.65;
  }
  .zoom-wrap {
    position: relative;
    width: 100%;
    height: 100%;
    display: grid;
    place-items: center;
  }
  .zoom-wrap img {
    max-width: 100%;
    max-height: 100%;
    object-fit: contain;
    display: block;
  }

  .live-caption {
    position: absolute;
    left: 6%;
    right: 6%;
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 2px;
    text-align: center;
    /* 字体族 / 字号 / 字重 / 描边 / 阴影 / 边距全部由 exportStyleRender.ts 内联给出
       （与后端 style_metrics() 同公式），这里只留排版骨架。 */
    font-family: var(--font-cue);
    line-height: 1.16;
    pointer-events: none;
    paint-order: stroke fill;
  }
  /* 软字幕 / 仅封装：不假装 1:1，用清爽默认样式保证「拖到任意时刻都看得见字」。 */
  .canvas-box:not(.faithful) .live-caption {
    font-family: var(--font-cue);
    font-weight: 600;
    font-size: clamp(12px, 1.9vw, 17px);
    text-shadow: 0 1px 3px rgba(0, 0, 0, 0.9);
  }
  .live-caption span.secondary {
    font-size: calc(1em * var(--caption-secondary-scale, 0.78));
    /* 副行字体与主行解耦（W4-3）：日文原文行可以单独选一款日文字体。
       变量由 exportStyleRender 内联给出，没给时跟随主行。 */
    font-family: var(--caption-secondary-family, var(--font-sans));
    /* 副行颜色由 exportStyleRender 内联给出（`--caption-secondary-fill`）；
       兜底用语义令牌而不是写死色值，否则换主题时副行会脱离色板。 */
    color: var(--caption-secondary-fill, var(--ink-2));
    opacity: 0.92;
  }

  .preview-empty-box {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: var(--sp-3);
    color: var(--hud-ink-2);
    padding: var(--sp-4);
    text-align: center;
  }
  .preview-empty {
    font-size: 12px;
    color: var(--hud-ink-2);
    text-align: center;
    padding: var(--sp-3);
  }
  .preview-badge {
    position: absolute;
    right: var(--sp-2);
    top: var(--sp-2);
    font-size: 11px;
    padding: 2px var(--sp-2);
    border-radius: var(--rad-pill);
    background: var(--hud-bg);
    border: 1px solid var(--hud-border);
    color: var(--hud-ink);
  }

  .transport-bar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    /* 舞台定高：永远单行。出现入/出点按钮后窄窗会折成两行，
       那一折就把视频区压矮 26px —— 折行不是「挤一点」，是几何跳变。 */
    flex: 0 0 26px;
    flex-wrap: nowrap;
    overflow: hidden;
    gap: var(--sp-2);
    padding-top: 2px;
  }
  .tr-group {
    display: flex;
    align-items: center;
    gap: 5px;
  }
  .tr-btn {
    appearance: none;
    height: 26px;
    min-width: 26px;
    padding: 0 6px;
    border-radius: var(--rad-control);
    border: 1px solid var(--hud-border);
    background: rgba(255, 255, 255, 0.06);
    color: var(--hud-ink);
    font: inherit;
    font-size: 11.5px;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: var(--sp-1);
    cursor: default;
  }
  .tr-btn:hover:not(:disabled) {
    background: rgba(255, 255, 255, 0.14);
  }
  .tr-btn.primary {
    background: var(--accent);
    border-color: var(--accent);
    color: var(--on-accent);
  }
  .tr-btn.active {
    border-color: var(--accent);
    background: var(--accent-soft);
    color: var(--accent-text);
  }
  /* 图标化低频动作（跳入点 / 跳出点 / 仅播选区）：22px 方按钮，窄窗也不折行 */
  .tr-btn.icon {
    min-width: 22px;
    width: 22px;
    height: 22px;
    padding: 0;
    gap: 0;
  }
  /* 入点 / 出点那一小竖线：告诉人「这是边界，不是普通箭头」 */
  .tr-btn.icon .bar {
    width: 1.5px;
    height: 10px;
    border-radius: 1px;
    background: currentColor;
    opacity: 0.75;
  }
  .tr-clock {
    font-size: 11.5px;
    color: var(--hud-ink-2);
    margin-left: var(--sp-1);
    font-variant-numeric: tabular-nums;
  }
  .tr-clock b {
    color: var(--hud-ink);
    font-weight: 600;
  }
  .tr-clock .sep {
    opacity: 0.45;
    margin: 0 3px;
  }

  .io-btn {
    appearance: none;
    height: 26px;
    padding: 0 9px;
    border-radius: var(--rad-control);
    border: 1px solid var(--hud-border);
    background: rgba(255, 255, 255, 0.08);
    color: var(--hud-ink);
    font: inherit;
    font-size: 11.5px;
    font-weight: 500;
    display: inline-flex;
    align-items: center;
    gap: 5px;
    cursor: default;
  }
  .io-btn:hover:not(:disabled) {
    background: rgba(255, 255, 255, 0.16);
    border-color: var(--accent);
  }
  .io-btn:disabled {
    opacity: 0.45;
  }
  .kbd {
    font-family: var(--font-mono);
    font-size: var(--fs-label);
    font-weight: 600;
    padding: 0 var(--sp-1);
    height: 15px;
    line-height: 15px;
    border-radius: 3px;
    background: rgba(255, 255, 255, 0.14);
    color: var(--hud-ink);
  }

  .monitor-foot {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
  }
  .preview-text {
    flex: 1 1 auto;
    min-width: 0;
    border: 1px solid var(--hud-border);
    border-radius: var(--rad-control);
    background: rgba(255, 255, 255, 0.06);
    color: var(--hud-ink);
    font: inherit;
    font-size: 12px;
    height: 26px;
    padding: 0 var(--sp-2);
    outline: none;
  }
  .preview-text::placeholder {
    color: var(--hud-ink-2);
  }
  .preview-text:focus {
    border-color: var(--accent);
  }
  .preview-meta {
    font-size: 11px;
    color: var(--hud-ink-2);
    white-space: nowrap;
    font-variant-numeric: tabular-nums;
  }
  .mono {
    font-family: var(--font-mono);
  }
</style>
