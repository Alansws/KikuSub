<script lang="ts">
  /**
   * 核对台的视频监看区：画面 + 字幕叠加 + 代理提示。
   *
   * 2026-11-24 从 `ReviewView.svelte` 纯搬运（Phase 0，视觉零变化）。
   * `<video>` 的生命周期、`theatre` 擦洗、首帧探测与布局恢复都还在父组件：
   * 这里只把节点交回去（`onvideo`），并把所有原生事件原样转发。
   *
   * `{@attach bindVideo}` 的挂载 / 卸载语义不能改：`bindVideo` 返回的清理函数
   * 负责 detach，视频节点换掉时必须走到它。
   */
  import { untrack } from 'svelte';
  import ProxyGate from '../ProxyGate.svelte';
  import Icon from '../Icon.svelte';
  import { MacButton, PopoverControl, SegmentedControl, ToggleSwitch } from '../ui';
  import LexiconHoverCard from './LexiconHoverCard.svelte';
  import ReviewFullscreenHud from './ReviewFullscreenHud.svelte';
  import { app, play, translationAt } from '../../lib/store.svelte';
  import { captionEntriesAt, cueIndexAtTimeExclusive, type CaptionLineEntry } from '../../lib/reviewCues';
  import {
    captionPrefs,
    setCaptionPreset,
    setCaptionWrap,
    toggleLexiconHighlight,
  } from '../../lib/captionStyleState.svelte';
  import type { CaptionStylePreset } from '../../lib/captionStylePrefs';
  import { lexicon } from '../../lib/lexicon.svelte';
  import { matchLexiconSpans } from '../../lib/lexiconMatch';
  import { getLexiconMatcher } from '../../lib/lexiconMatcherState.svelte';
  import {
    clearLexiconHover,
    lexiconHover,
    scheduleLexiconHover,
    scheduleLexiconHoverClose,
  } from '../../lib/lexiconHover.svelte';
  import { jumpToLexiconCard } from '../../lib/lexiconJump.svelte';
  import { togglePlayback } from '../../lib/transport.svelte';
  import {
    bindFullscreenSync,
    exitStageFullscreen,
    notifyFullscreenPointerMove,
    stageFullscreen,
    toggleStageFullscreen,
  } from '../../lib/stageFullscreen.svelte';

  let {
    src = '',
    captionLines = [],
    stageHeight = 0,
    maxStageHeight = 0,
    ondragbar,
    gate = null,
    proxyReason = '',
    onvideo,
    attach,
    onerror,
    onloadedmetadata,
    onloadeddata,
    onstartproxy,
    onimportproxy,
    poster = '',
    posterFit = 'contain',
    hasVideo = true,
    mediaName = '',
    onpickcover,
    onwheelscrub,
    scrubHud = null,
    scrubActive = false,
  }: {
    src?: string;
    /** 封面图的 `?proxy=1` 地址（空串 = 没有封面图）。 */
    poster?: string;
    posterFit?: 'contain' | 'cover';
    /** 片源本身有没有视频轨；纯音频时显示占位层而不是黑框。 */
    hasVideo?: boolean;
    mediaName?: string;
    /** 纯音频占位层里的「选择封面图」。 */
    onpickcover?: () => void;
    captionLines?: string[];
    gate?: unknown;
    proxyReason?: string;
    onvideo?: (node: HTMLVideoElement) => void;
    attach: (node: HTMLVideoElement) => void | (() => void);
    onerror: (el: HTMLVideoElement, e: Event) => void;
    onloadedmetadata: (el: HTMLVideoElement, e: Event) => void;
    onloadeddata: (el: HTMLVideoElement, e: Event) => void;
    onstartproxy: () => void;
    onimportproxy: () => void;
    /** 监看舞台高度（0 = 用 16:9 的自然高度）；可拖高，见下方 splitter。 */
    stageHeight?: number;
    /** 拖高的上限（窗口可用高度的一半），由父组件按视口算。 */
    maxStageHeight?: number;
    ondragbar?: (height: number) => void;
    onwheelscrub?: (e: WheelEvent) => void;
    scrubHud?: { timeText: string; deltaText: string; keyframe: boolean } | null;
    scrubActive?: boolean;
  } = $props();

  $effect(() => {
    stageFullscreen.scrubbing = scrubActive;
    return () => {
      stageFullscreen.scrubbing = false;
    };
  });

  let frameEl = $state<HTMLDivElement | null>(null);
  let videoEl = $state<HTMLVideoElement | null>(null);
  /** 封面图加载失败（被删 / 换盘 / 不是图片）：降级成占位提示，不留浏览器裂图。 */
  let posterBroken = $state(false);
  const showPoster = $derived(Boolean(poster) && !posterBroken);

  /** 「关闭画面」只收起监看区，字幕 / 时间轴 / 声音都还在：视频节点不卸载，播放不中断。 */
  let closed = $state(false);
  let lastMediaId = '';
  let stylePopOpen = $state(false);

  const captionEntries = $derived.by<CaptionLineEntry[]>(() => {
    void app.track;
    void app.trackLang;
    void app.cuesRevision;
    void app.translations[app.trackLang]?.texts.length;
    void app.translationsRevision;
    if (app.cues.length > 0) {
      return captionEntriesAt(app.cues, play.time, app.track, translationAt);
    }
    return captionLines.map((text, i) => ({
      text,
      role: i === 0 ? 'source' : 'target',
    }));
  });

  const captionSignature = $derived(captionEntries.map((e) => e.text).join('\n'));
  const lexiconMatcher = $derived(getLexiconMatcher());
  const cardById = $derived(new Map(lexicon.cards.map((c) => [c.id, c])));

  interface StageRun {
    text: string;
    cardId: string | null;
    lexAdj?: boolean;
  }

  function stageRuns(entry: CaptionLineEntry): StageRun[] {
    if (entry.role !== 'source' || !lexiconMatcher) {
      return [{ text: entry.text, cardId: null }];
    }
    const spans = matchLexiconSpans(entry.text, lexiconMatcher);
    if (!spans.length) {
      return [{ text: entry.text, cardId: null }];
    }
    const runs: StageRun[] = [];
    let cursor = 0;
    let prevSpanEnd = -1;
    for (const span of spans) {
      if (span.start > cursor) {
        runs.push({ text: entry.text.slice(cursor, span.start), cardId: null });
      }
      runs.push({
        text: entry.text.slice(span.start, span.end),
        cardId: span.cardId,
        ...(span.start === prevSpanEnd ? { lexAdj: true } : {}),
      });
      prevSpanEnd = span.end;
      cursor = span.end;
    }
    if (cursor < entry.text.length) {
      runs.push({ text: entry.text.slice(cursor), cardId: null });
    }
    return runs;
  }

  $effect(() => {
    void captionSignature;
    untrack(() => {
      if (lexiconHover.scope === 'stage') clearLexiconHover();
    });
  });

  $effect(() => {
    if (videoEl) onvideo?.(videoEl);
  });

  // 换封面图 / 换片都要重新给 <img> 一次机会。
  $effect(() => {
    void poster;
    posterBroken = false;
  });

  // 换片自动打开：上一部片关掉的画面不该把下一部片也藏起来；同时退出全屏。
  $effect(() => {
    const id = app.media?.id ?? '';
    if (id !== lastMediaId) {
      lastMediaId = id;
      closed = false;
      if (stageFullscreen.active) void exitStageFullscreen();
    }
  });

  // 进入全屏时自动解除「关闭画面」态，避免面对死黑屏且无 HUD。
  $effect(() => {
    if (stageFullscreen.active) closed = false;
  });

  // 同步原生 fullscreenchange，并在组件卸载时退出全屏。
  $effect(() => {
    const unbind = bindFullscreenSync(frameEl);
    return () => {
      unbind();
      if (stageFullscreen.active) void exitStageFullscreen();
    };
  });

  // 切离核对台时自动退出全屏，避免剧场全屏态泄漏并吞掉其他页面的 Esc。
  $effect(() => {
    if (app.view !== 'review' && stageFullscreen.active) {
      void exitStageFullscreen();
    }
  });

  const CLICK_PLAY_DELAY_MS = 220;
  let singleClickTimer: ReturnType<typeof setTimeout> | null = null;
  let pointerDownOnBlank = false;

  function clearSingleClickTimer() {
    if (singleClickTimer !== null) {
      clearTimeout(singleClickTimer);
      singleClickTimer = null;
    }
  }

  // 全屏态双通道全局指针监听：window pointermove + 主进程 OS 级光标桥接 IPC。
  $effect(() => {
    if (!stageFullscreen.active) {
      clearSingleClickTimer();
      pointerDownOnBlank = false;
      return;
    }
    const onWindowPointerMove = (e: PointerEvent) => {
      notifyFullscreenPointerMove(e.clientX, e.clientY, play.playing);
    };
    window.addEventListener('pointermove', onWindowPointerMove, { passive: true });
    const unsubCursor = window.kikusub?.onFullscreenCursorMove?.((pt) => {
      notifyFullscreenPointerMove(pt.x, pt.y, play.playing);
    });
    return () => {
      window.removeEventListener('pointermove', onWindowPointerMove);
      unsubCursor?.();
      clearSingleClickTimer();
      pointerDownOnBlank = false;
    };
  });

  function closeStage() {
    if (stageFullscreen.active) void exitStageFullscreen();
    videoEl?.pause();
    closed = true;
  }

  function onFrameWheel(e: WheelEvent) {
    if (!src || closed || !onwheelscrub) return;
    if ((e.target as HTMLElement | null)?.closest('button, .fs-hud, .cap-pop, .proxy-gate')) return;
    onwheelscrub(e);
  }

  function onFramePointerDown(e: PointerEvent) {
    if (!stageFullscreen.active || !src || e.button !== 0) {
      pointerDownOnBlank = false;
      return;
    }
    const target = e.target as HTMLElement | null;
    pointerDownOnBlank = !target?.closest('button, .fs-hud, .proxy-gate, .audio-hold');
  }

  function onFrameClick(e: MouseEvent) {
    if (!stageFullscreen.active || !src || e.button !== 0) return;
    const fromBlank = pointerDownOnBlank;
    pointerDownOnBlank = false;
    if (!fromBlank) return;
    if (e.detail >= 2) {
      clearSingleClickTimer();
      return;
    }
    const target = e.target as HTMLElement | null;
    if (target?.closest('button, .fs-hud, .proxy-gate, .audio-hold')) return;
    clearSingleClickTimer();
    singleClickTimer = setTimeout(() => {
      singleClickTimer = null;
      if (stageFullscreen.active) {
        togglePlayback();
      }
    }, CLICK_PLAY_DELAY_MS);
  }

  function onFrameDblClick(e: MouseEvent) {
    clearSingleClickTimer();
    pointerDownOnBlank = false;
    if (!src) return;
    const target = e.target as HTMLElement | null;
    if (target?.closest('button, .fs-hud, .proxy-gate')) return;
    void toggleStageFullscreen(frameEl);
  }
</script>

<div class="stage">
  {#if closed}
    <div class="stage-closed">
      <span class="sc-label"><Icon name="film" size={12} />监看画面已关闭</span>
      <span class="sc-hint">声音、字幕与时间轴仍然可用</span>
      <MacButton variant="secondary" size="sm" class="sc-open" onclick={() => (closed = false)}>
        打开画面
      </MacButton>
    </div>
  {/if}
  <!-- `.player` 只负责「这一屏给监看区多高」：默认按 16:9 自然高度，
       拖过分隔条之后由内联 height 决定（见下方 :style）。
       `.frame` 才是那个 16:9 的画面本体（1px 细边 + 极轻投影）。 -->
  <div
    class="player"
    class:off={closed}
    style={stageHeight ? `--stage-h:${stageHeight}px` : ''}
  >
    <div
      class="frame"
      class:is-fullscreen={stageFullscreen.active}
      class:cursor-hidden={stageFullscreen.active && !stageFullscreen.hudVisible}
      bind:this={frameEl}
      onwheel={onFrameWheel}
      onpointerdown={onFramePointerDown}
      onclick={onFrameClick}
      ondblclick={onFrameDblClick}
    >
  {#if src}
    <!-- 有封面图或关画面时 <video> 仍留在 DOM（声音要靠它），data-video-visible 供看门狗避让。 -->
    <video
      class:hidden-by-poster={showPoster}
      data-video-visible={!closed && !showPoster && hasVideo ? '1' : '0'}
      {@attach attach}
      bind:this={videoEl}
      {src}
      preload="auto"
      playsinline
      onerror={(e) => videoEl && onerror(videoEl, e)}
      onloadedmetadata={(e) => videoEl && onloadedmetadata(videoEl, e)}
      onloadeddata={(e) => videoEl && onloadeddata(videoEl, e)}
    ></video>
  {:else}
    <div class="empty">还没有导入媒体</div>
  {/if}

  <!-- 封面图层：严格在 .caption(2) 与 .frame-close(3) 之下，不遮字幕与关闭按钮。 -->
  {#if showPoster}
    <img
      class="poster"
      src={poster}
      alt=""
      style="object-fit:{posterFit}"
      onerror={() => (posterBroken = true)}
    />
  {:else if src && !hasVideo}
    <!-- 纯音频：不给用户一块黑屏，直接说明「这是什么 + 怎么换画面」。 -->
    <div class="audio-hold">
      <span class="ah-icon"><Icon name="wave" size={18} /></span>
      <span class="ah-name">{mediaName || '纯音频'}</span>
      <span class="ah-hint">{posterBroken ? '封面图已不可读，请重新选择' : '纯音频，没有画面'}</span>
      {#if onpickcover}
        <MacButton variant="secondary" size="sm" class="ah-pick" onclick={onpickcover}>
          选择封面图
        </MacButton>
      {/if}
    </div>
  {/if}

  {#if captionEntries.length}
    <div
      class="caption"
      class:preset-bilingual={captionPrefs.preset === 'bilingual'}
      class:preset-outline={captionPrefs.preset === 'outline'}
      class:wrap={captionPrefs.wrap}
    >
      {#each captionEntries as entry, i (i)}
        <span
          class="cap-line"
          class:source={entry.role === 'source'}
          class:target={entry.role === 'target'}
        >
          {#each stageRuns(entry) as run}
            {#if run.cardId}
              {@const cid = run.cardId}
              <button
                type="button"
                tabindex="-1"
                class="lex-hit"
                class:lex-adj={run.lexAdj}
                onpointerdown={(e) => {
                  e.stopPropagation();
                  e.preventDefault();
                }}
                ondblclick={(e) => e.stopPropagation()}
                onclick={(e) => {
                  e.stopPropagation();
                  void jumpToLexiconCard(cid);
                }}
                onmouseenter={(e) => {
                  const card = cardById.get(cid);
                  if (card) {
                    scheduleLexiconHover('stage', card, e.currentTarget, cueIndexAtTimeExclusive(app.cues, play.time));
                  }
                }}
                onmouseleave={scheduleLexiconHoverClose}
              >{run.text}</button>
            {:else}
              {run.text}
            {/if}
          {/each}
        </span>
      {/each}
    </div>
  {/if}

    <!-- 代理闸门只负责「压下画面」的提示层；状态机在 lib/videoFallback.ts -->
    <ProxyGate
      state={gate as never}
      reason={proxyReason}
      onstart={onstartproxy}
      onimport={onimportproxy}
    />
    {#if src}
      <button
        class="frame-close"
        onclick={closeStage}
        title="关闭监看画面（声音与字幕继续可用）"
        aria-label="关闭监看画面"
      >
        <Icon name="close" size={11} />
      </button>
      <div class="frame-style-wrap" class:open={stylePopOpen}>
        <PopoverControl bind:open={stylePopOpen} align="right" width={260} ariaLabel="画面字幕样式">
          {#snippet trigger({ open, toggle })}
            <button
              type="button"
              class="frame-style-btn"
              class:active={open}
              onpointerdown={(e) => e.stopPropagation()}
              ondblclick={(e) => e.stopPropagation()}
              onclick={(e) => {
                e.stopPropagation();
                toggle();
                (e.currentTarget as HTMLButtonElement).blur();
              }}
              title="画面字幕样式"
              aria-label="画面字幕样式"
            >
              <Icon name="sliders" size={12} />
            </button>
          {/snippet}
          {#snippet children()}
            <div class="cap-pop" onpointerdown={(e) => e.stopPropagation()}>
              <div class="cap-pop-title">字幕样式</div>
              <SegmentedControl
                size="sm"
                block
                value={captionPrefs.preset}
                options={[
                  { value: 'classic', label: '经典' },
                  { value: 'bilingual', label: '双语层级' },
                  { value: 'outline', label: '无底框' },
                ]}
                onchange={(v) => setCaptionPreset(v as CaptionStylePreset)}
              />
              <div class="cap-pop-row">
                <span>长句自动换行</span>
                <ToggleSwitch
                  size="sm"
                  checked={captionPrefs.wrap}
                  label="长句自动换行"
                  onclick={() => setCaptionWrap(!captionPrefs.wrap)}
                />
              </div>
              <div class="cap-pop-row">
                <span>个人词库高亮</span>
                <ToggleSwitch
                  size="sm"
                  checked={captionPrefs.lexiconHighlight}
                  label="个人词库高亮"
                  onclick={toggleLexiconHighlight}
                />
              </div>
            </div>
          {/snippet}
        </PopoverControl>
      </div>
      <button
        class="frame-fullscreen"
        onclick={() => void toggleStageFullscreen(frameEl)}
        title="全屏观看（双击画面）"
        aria-label="全屏观看"
      >
        <Icon name={stageFullscreen.active ? 'compress' : 'expand'} size={12} />
      </button>
    {/if}
    {#if scrubHud}
      <div class="scrub-hud" aria-live="off">
        <span class="sh-time">{scrubHud.timeText}</span>
        {#if scrubHud.deltaText}
          <span class="sh-delta">{scrubHud.deltaText}</span>
        {/if}
      </div>
    {/if}
    <ReviewFullscreenHud />
    </div>
  </div>

  <!-- 可拖的高度分隔条：向下拉 = 画面变高、时间轴与表格让位。
       双击回到默认（16:9 自然高度）。 -->
  <button
    class="splitter"
    class:off={closed}
    aria-label="调整监看区高度（双击还原）"
    title="拖动调整监看区高度 · 双击还原"
    onpointerdown={(e) => {
      e.preventDefault();
      const startY = e.clientY;
      const startH = e.currentTarget.parentElement?.querySelector('.player')?.clientHeight ?? 0;
      const el = e.currentTarget as HTMLElement;
      el.setPointerCapture(e.pointerId);
      const move = (ev: PointerEvent) => {
        const next = startH + (ev.clientY - startY);
        ondragbar?.(Math.max(160, Math.min(maxStageHeight || 720, next)));
      };
      const up = () => {
        el.removeEventListener('pointermove', move);
        el.removeEventListener('pointerup', up);
        el.removeEventListener('pointercancel', up);
      };
      el.addEventListener('pointermove', move);
      el.addEventListener('pointerup', up);
      el.addEventListener('pointercancel', up);
    }}
    ondblclick={() => ondragbar?.(0)}
  ></button>
</div>
<LexiconHoverCard scope="stage" />

<style>
  /* 监看舞台：通栏画布（2026-11-24 Phase 2；同日二改）。
     原来是「通栏深黑 + 黑画面」，浅色主题下 16:9 画面四周（左右 + 底部）
     会露出两条生硬的黑边。现在舞台底色是主题令牌 `--stage-bg`：
     浅色 = 柔和浅灰画布、深色 = 近纯黑（与旧行为一致）。
     画面本体（`.frame`）才是唯一「暗」的东西，1px 细边 + 极轻投影让它
     读成浮在画布上的一块屏幕，而不是被裁掉一半的黑底。 */
  .stage {
    display: flex;
    flex-direction: column;
    background: var(--stage-bg);
  }
  /* 关闭画面后的细条：收起画面但不丢声音 / 时间轴；换片时自动恢复。 */
  .stage-closed {
    display: flex;
    align-items: center;
    gap: 10px;
    height: 36px;
    padding: 0 var(--sp-4);
    background: var(--paper);
    border-bottom: 1px solid var(--line);
    color: var(--ink-2);
    font-size: 12px;
  }
  .sc-label {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    white-space: nowrap;
  }
  .sc-hint {
    color: var(--ink-3);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .stage-closed :global(.sc-open) {
    margin-left: auto;
  }
  .player.off,
  .splitter.off {
    display: none;
  }
  /* `.player` = 这一屏分给监看区的高度（默认 = 16:9 自然高度；拖高后 = 内联高度）。
     它不再有底色、圆角或外边距 —— 视觉边界全部交给里面的 `.frame`。 */
  .player {
    position: relative;
    width: 100%;
    margin: 0 auto;
    display: flex;
    align-items: center;
    justify-content: center;
  }
  /* 用户拖过高度：`.player` 就是这个高度，`.frame` 在它里面按 16:9 收敛。
     宽度上限同时问两件事 —— 容器多宽、以及「拖出来的高度按 16:9 反推能有多宽」；
     取较小值，高度由 aspect-ratio 自己长出来。
     只写 `height:100%; width:auto` 时，宽度被 max-width 夹住而高度不缩，
     比例就破了（实测 856×486 = 1.76，画面被拉扁）。
     用 `--stage-h` 是否被内联设置来判定，比 `[style*='height']` 稳。 */
  .player[style*='--stage-h'] {
    height: var(--stage-h);
    max-height: none;
  }
  .player[style*='--stage-h'] .frame {
    width: min(100%, calc(var(--stage-h) * 16 / 9));
    /* 拖高就是要「变大」：默认那 640px 上限在这一态必须让开，
       否则拖到 486 高仍然只有 640 宽，留出一圈没用的画布。 */
    max-width: none;
    height: auto;
  }
  /* 画面本体：严格 16:9，高度自适应（宽由容器定、高由 aspect-ratio 定）。
     `width` 同时受三条上限约束 —— 容器宽、「高度上限按 16:9 反推出来的宽」、
     以及默认的 640px 设计宽。只写 `width:100%` + `max-height` 时，高度被夹住
     而宽度不跟着缩，比例就破了（实测 856×407 = 2.10）。
     写成 min() 之后宽度自己让位，画面永远是准确 16:9。 */
  .frame {
    position: relative;
    width: min(100%, calc(var(--stage-cap, 36vh) * 16 / 9));
    max-width: 560px;
    aspect-ratio: 16 / 9;
    margin: 0 auto;
    background: var(--surface-stage);
    /* 画面周围的暗色外边距全部去掉：不再有 margin / padding / 圆角，
       只留 1px 细边（--stage-frame）+ 极轻投影（--shadow-video）。
       细边用 inset box-shadow 而不是 border：border 会吃掉 1px 内容高度，
       16:9 的换算就会差一个像素，截图回归会把它读成「拉伸了」。 */
    box-shadow:
      inset 0 0 0 1px var(--stage-frame),
      var(--shadow-video);
    display: flex;
    align-items: center;
    justify-content: center;
  }
  .frame-close {
    position: absolute;
    top: var(--sp-2);
    right: var(--sp-2);
    z-index: 3;
    width: 24px;
    height: 24px;
    padding: 0;
    border: 1px solid var(--hud-border);
    border-radius: var(--rad-pill);
    background: var(--hud-bg);
    color: var(--hud-ink);
    display: grid;
    place-items: center;
    cursor: default;
    opacity: 0;
    pointer-events: none;
    backdrop-filter: var(--hud-blur);
    -webkit-backdrop-filter: var(--hud-blur);
    transition: opacity var(--dur-fast) var(--ease), transform var(--dur-fast) var(--ease);
  }
  .stage:hover .frame-close,
  .frame:hover .frame-close,
  .frame-close:focus-visible {
    opacity: 0.92;
    pointer-events: auto;
  }
  .frame-close:hover {
    opacity: 1;
    transform: scale(1.04);
  }
  .frame-fullscreen {
    position: absolute;
    bottom: var(--sp-2);
    right: var(--sp-2);
    z-index: 3;
    width: 24px;
    height: 24px;
    padding: 0;
    border: 1px solid var(--hud-border);
    border-radius: var(--rad-pill);
    background: var(--hud-bg);
    color: var(--hud-ink);
    display: grid;
    place-items: center;
    cursor: default;
    opacity: 0;
    pointer-events: none;
    backdrop-filter: var(--hud-blur);
    -webkit-backdrop-filter: var(--hud-blur);
    transition: opacity var(--dur-fast) var(--ease), transform var(--dur-fast) var(--ease);
  }
  .stage:hover .frame-fullscreen,
  .frame:hover .frame-fullscreen,
  .frame-fullscreen:focus-visible {
    opacity: 0.92;
    pointer-events: auto;
  }
  .frame-fullscreen:hover {
    opacity: 1;
    transform: scale(1.04);
  }
  .frame-style-wrap {
    position: absolute;
    right: 38px;
    bottom: var(--sp-2);
    z-index: 3;
    opacity: 0;
    pointer-events: none;
    transition: opacity var(--dur-fast) var(--ease);
  }
  .stage:hover .frame-style-wrap,
  .frame:hover .frame-style-wrap,
  .frame-style-wrap.open,
  .frame-style-wrap:focus-within {
    opacity: 0.92;
    pointer-events: auto;
  }
  .frame-style-btn {
    width: 24px;
    height: 24px;
    padding: 0;
    border: 1px solid var(--hud-border);
    border-radius: var(--rad-pill);
    background: var(--hud-bg);
    color: var(--hud-ink);
    display: grid;
    place-items: center;
    cursor: default;
    backdrop-filter: var(--hud-blur);
    -webkit-backdrop-filter: var(--hud-blur);
    transition: opacity var(--dur-fast) var(--ease), transform var(--dur-fast) var(--ease);
  }
  .frame-style-btn:hover,
  .frame-style-btn.active {
    opacity: 1;
    transform: scale(1.04);
  }
  .cap-pop {
    display: flex;
    flex-direction: column;
    gap: var(--sp-2);
  }
  .cap-pop-title {
    font-size: var(--fs-label, 11px);
    font-weight: 600;
    color: var(--ink-3);
  }
  .cap-pop-row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
    font-size: var(--fs-sm, 12px);
    color: var(--ink);
  }

  /* 全屏 / 剧场全屏容器：高特异性压过 `.player[style*='--stage-h'] .frame` */
  .stage .player .frame:fullscreen,
  .stage .player .frame.is-fullscreen {
    position: fixed;
    inset: 0;
    width: 100vw;
    height: 100vh;
    max-width: none;
    aspect-ratio: auto;
    z-index: 240;
    -webkit-app-region: no-drag;
    background: var(--surface-stage);
    box-shadow: none;
    cursor: default;
  }
  .stage .player .frame::backdrop {
    background: var(--surface-stage);
  }
  .stage .player .frame.is-fullscreen.cursor-hidden,
  .stage .player .frame.is-fullscreen.cursor-hidden * {
    cursor: none !important;
  }
  .stage .player .frame:fullscreen .frame-close,
  .stage .player .frame.is-fullscreen .frame-close,
  .stage .player .frame:fullscreen .frame-style-wrap,
  .stage .player .frame.is-fullscreen .frame-style-wrap,
  .stage .player .frame:fullscreen .frame-fullscreen,
  .stage .player .frame.is-fullscreen .frame-fullscreen {
    display: none;
  }
  video {
    width: 100%;
    height: 100%;
    object-fit: contain;
    background: var(--surface-stage);
    display: block;
  }
  /* 有封面图时视频只负责出声：`opacity:0` 而不是 `display:none`，
     否则 Chromium 会停止解码音轨。 */
  video.hidden-by-poster {
    opacity: 0;
    pointer-events: none;
  }
  /* 封面图层：z-index 1 —— 必须在 .caption(2) 与 .frame-close(3) 之下。 */
  .poster {
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
    pointer-events: none;
    z-index: 1;
  }
  /* 纯音频占位：同一层，含波形图标 + 文件名 + 换封面入口。 */
  .audio-hold {
    position: absolute;
    inset: 0;
    z-index: 1;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: var(--sp-1);
    background: var(--surface-stage);
    color: var(--hud-ink-2);
    font-size: var(--fs-sm);
    text-align: center;
  }
  .ah-icon {
    display: grid;
    place-items: center;
    width: 38px;
    height: 38px;
    margin-bottom: 2px;
    border-radius: var(--rad-pill);
    background: var(--stage-tint-1);
    color: var(--hud-ink-2);
  }
  .ah-name {
    color: var(--ink-on-media);
    max-width: 78%;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .ah-hint {
    color: color-mix(in srgb, var(--ink-on-media) 45%, transparent);
  }
  .audio-hold :global(.ah-pick) {
    margin-top: 6px;
  }
  .empty {
    color: color-mix(in srgb, var(--ink-on-media) 50%, transparent);
    font-size: 12.5px;
  }

  .caption {
    position: absolute;
    /* 必须压在封面图(1)之上、关闭按钮(3)之下 */
    z-index: 2;
    left: 50%;
    bottom: 14px;
    transform: translateX(-50%);
    max-width: 84%;
    background: var(--caption-bg);
    backdrop-filter: blur(6px);
    color: var(--ink-on-media);
    /* 与表格、检查器同一条字幕字体角色：主题换的是「字幕」，不是「界面」 */
    font-family: var(--font-cue);
    font-size: 14px;
    line-height: 1.5;
    padding: 5px 13px;
    border-radius: 4px;
    text-align: center;
    text-shadow: var(--stage-text-shadow);
    pointer-events: none;
    display: flex;
    flex-direction: column;
    gap: 1px;
  }
  .caption > .cap-line {
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .caption > .cap-line.target {
    font-family: var(--font-cue-zh);
  }
  .caption.preset-bilingual {
    gap: 3px;
  }
  .caption.preset-bilingual > .cap-line.source {
    font-weight: 500;
    font-size: 1.04em;
  }
  .caption.preset-bilingual > .cap-line.target {
    font-size: 0.88em;
    opacity: 0.82;
  }
  .caption.preset-outline {
    background: transparent;
    backdrop-filter: none;
    -webkit-backdrop-filter: none;
    padding: 2px 6px;
    text-shadow:
      0 1px 2px rgba(0, 0, 0, 0.92),
      0 0 6px rgba(0, 0, 0, 0.78),
      0 1px 10px rgba(0, 0, 0, 0.55);
  }
  .caption.wrap {
    max-width: 90%;
  }
  .caption.wrap > .cap-line {
    white-space: normal;
    overflow: visible;
    text-overflow: clip;
    text-wrap: balance;
  }
  .caption .lex-hit {
    appearance: none;
    display: inline;
    vertical-align: baseline;
    white-space: inherit;
    text-align: inherit;
    padding: 0;
    margin: 0;
    border: 0;
    font: inherit;
    line-height: inherit;
    color: inherit;
    background: transparent;
    border-bottom: 1.5px solid rgba(255, 214, 102, 0.78);
    cursor: pointer;
    pointer-events: auto;
  }
  .caption .lex-hit.lex-adj {
    margin-inline-start: 0.2em;
  }
  .caption.preset-outline .lex-hit {
    filter: drop-shadow(0 1px 1px rgba(0, 0, 0, 0.85));
  }
  .stage .player .frame:fullscreen .caption,
  .stage .player .frame.is-fullscreen .caption {
    font-size: clamp(18px, 2.6vh, 32px);
    padding: var(--sp-2) var(--sp-5);
    max-width: 86%;
    /* 全屏字幕固定在底部安全区（始终高于抬高后的 .fs-hud），不随控制条显隐上下跳动 */
    bottom: clamp(102px, 12vh, 124px);
  }
  .stage .player .frame:fullscreen .caption > .cap-line,
  .stage .player .frame.is-fullscreen .caption > .cap-line {
    white-space: normal;
    overflow: visible;
    text-overflow: clip;
    overflow-wrap: anywhere;
  }

  /* 高度分隔条：6px 命中区 + 1px 视觉线 + 居中 32×2px 轻圆角把手；hover / 拖动时亮起来 */
  .splitter {
    appearance: none;
    display: block;
    width: 100%;
    height: 6px;
    margin: 0;
    padding: 0;
    border: 0;
    background: transparent;
    cursor: ns-resize;
    position: relative;
    flex: 0 0 6px;
  }
  .splitter::before {
    content: '';
    position: absolute;
    left: 50%;
    top: 2px;
    width: 32px;
    height: 2px;
    transform: translateX(-50%);
    border-radius: var(--rad-pill);
    background: color-mix(in srgb, var(--ink-3) 45%, transparent);
    z-index: 1;
    transition: background var(--dur-fast) var(--ease);
  }
  .splitter::after {
    content: '';
    position: absolute;
    left: 0;
    right: 0;
    top: 2px;
    height: 1px;
    background: var(--stage-tint-2);
  }
  .splitter:hover::before,
  .splitter:focus-visible::before {
    background: var(--accent-ui);
  }
  .splitter:hover::after,
  .splitter:focus-visible::after {
    background: var(--accent-ui);
  }
  .splitter:focus-visible {
    outline: none;
  }
  /* 紧凑模式（≤900px）：保持 592×333 会把播放条推出首屏，所以按
     「视频 + 播放行 + 工具行正好占一屏」来定宽（与 ReviewView 的紧凑规则配套）。
     这条规则原来写在父组件里，scoped 样式到不了这里，等于没生效。 */
  @media (max-width: 900px) {
    .player {
      width: min(640px, 100%, calc((100vh - 170px) * 16 / 9));
    }
  }
  .scrub-hud {
    position: absolute;
    top: var(--sp-3);
    left: 50%;
    transform: translateX(-50%);
    display: inline-flex;
    align-items: center;
    gap: var(--sp-2);
    padding: var(--sp-1) var(--sp-3);
    border-radius: var(--rad-pill);
    background: var(--hud-bg);
    color: var(--hud-ink);
    border: 1px solid var(--hud-border);
    backdrop-filter: var(--hud-blur);
    -webkit-backdrop-filter: var(--hud-blur);
    box-shadow: var(--hud-shadow);
    font-family: var(--font-mono);
    font-size: var(--fs-sm);
    font-variant-numeric: tabular-nums;
    line-height: 1.2;
    pointer-events: none;
    z-index: 5;
  }
  .sh-delta {
    color: var(--hud-ink-2);
  }
</style>
