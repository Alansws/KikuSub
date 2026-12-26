<script lang="ts">
  /**
   * 导出页波形裁切台（2026-12 重做，清单 §4.3 / D4）。
   *
   * 与核对台共用同一套手感，不再自创一套：
   * - 缩放 = `Math.exp(deltaY * 0.0022)`（触控板捏合 `ctrlKey` 用 0.012），以鼠标所在
   *   时间点为锚点；尾部还有对数缩放滑杆 + 适配全片 / 聚焦选区；
   * - 视窗内**动态高清采样**（防抖 120ms 重新拉 peaks），放大到几秒也不糊；
   * - 时间刻度与波形之间一条 20px 章节色条：单击 = 勾选/取消该章（支持跨章跳选）；
   * - 波形本体：位移 ≤ 4px = 移播放头，> 4px = 直接拉出自定义范围；手柄热区 16px、
   *   贴边时内偏移绘制（绝不裁半）；多段选区分别高亮、未选段压暗；
   * - 时间码默认只读（IN → OUT · 裁切长度），双击才临时展开行内微调（Enter 提交 / Esc 取消）。
   */
  import { onDestroy, untrack } from 'svelte';
  import Icon from '../Icon.svelte';
  import { api, type ChapterMark, type Cue } from '../../lib/api';
  import {
    FULL_CLIP,
    MIN_CLIP_S,
    customScope,
    formatClock,
    isFullClip,
    normalizeClip,
    type ClipScope,
    type ClipSegment,
  } from '../../lib/clipRange';
  import { formatDuration, parseTimeInput, tcShort } from '../../lib/time';
  import { chapterStripItems, POINT_HIT_W } from '../../lib/chapterStrip';
  import { paintRuler } from '../../lib/waveformDraw';
  import {
    clampTimelineView,
    fitTimelineView,
    sliderToSpan,
    spanToSlider,
    zoomTimelineView,
  } from '../../lib/timelineView';
  import { edgePanDelta, frameSelectionView } from '../../lib/trimViewport';

  let {
    mediaId = '',
    duration = 0,
    cues = [],
    chapters = [],
    playTime = 0,
    clip = FULL_CLIP,
    disabled = false,
    selectedChapterIds = [],
    onseek,
    onscrub,
    oncommitclip,
    ontogglechapter,
  }: {
    mediaId?: string;
    duration?: number;
    cues?: Cue[];
    chapters?: ChapterMark[];
    playTime?: number;
    clip?: ClipScope;
    disabled?: boolean;
    selectedChapterIds?: string[];
    onseek?: (time: number) => void;
    onscrub?: (time: number) => void;
    oncommitclip?: (scope: ClipScope) => void;
    ontogglechapter?: (chapterId: string) => void;
  } = $props();

  const RULER_H = 18;
  const CUE_H = 10;
  const STRIP_H = 20;
  /** 与核对台一致：位移不超过 4px 视为「单击」，超过才是框选。 */
  const CLICK_SLOP = 4;
  const MIN_SPAN = 0.4;

  let wrapEl = $state<HTMLDivElement | null>(null);
  let canvasEl = $state<HTMLCanvasElement | null>(null);
  let width = $state(0);
  let peaks = $state<number[]>([]);
  let loadingPeaks = $state(false);
  let peaksMediaId = '';
  let peaksFrom = 0;
  let peaksTo = 0;
  let peaksTimer: number | undefined;

  // 视窗（起点 + 跨度），与核对台同一套 clamp / zoom 纯函数。
  let viewStart = $state(0);
  let viewSpan = $state(1);
  let savedView = $state<{ start: number; span: number } | null>(null);

  let dragKind = $state<null | 'playhead' | 'in' | 'out' | 'range'>(null);
  let draftIn = $state(0);
  let draftOut = $state(0);
  let dragStartTime = $state(0);
  let dragMoved = $state(false);

  let editing = $state<null | 'in' | 'out'>(null);
  let inDraft = $state('');
  let outDraft = $state('');
  let hoverChapter = $state<string>('');

  const segments = $derived<ClipSegment[]>(clip.segments ?? []);
  const scoped = $derived(!isFullClip(clip) || segments.length > 0);
  const effIn = $derived(
    dragKind === 'in' || dragKind === 'out' || dragKind === 'range'
      ? draftIn
      : scoped
        ? clip.start
        : 0,
  );
  const effOut = $derived(
    dragKind === 'in' || dragKind === 'out' || dragKind === 'range'
      ? draftOut
      : scoped
        ? clip.end
        : Math.max(0, duration),
  );
  const spanLen = $derived(Math.max(0, effOut - effIn));
  const totalSelected = $derived(
    segments.length
      ? segments.reduce((sum, item) => sum + Math.max(0, item.end - item.start), 0)
      : spanLen,
  );
  const selectedSet = $derived(new Set(selectedChapterIds));
  /**
   * 章节色条的展示区间（2026-12-10 修复「色条被时刻点切断」）。
   *
   * 规则与后端 `layout_chapters`、核对台 `ChapterTrack` 同一口径，实现在
   * `lib/chapterStrip.ts`（纯函数 + 单测）。旧实现在这里写 `mark.end ?? duration`，
   * 让每个时刻点都铺一条「从自己到片尾」的灰条盖住真章节，色条因此被切断。
   */
  const stripItems = $derived(chapterStripItems(chapters, duration));
  // 弹层里勾选章节会换掉整组 segments：视窗自动收到「所有选中段 + 一点边距」，
  // 保证跳选的两章都出现在可见范围内（否则第二章可能在视窗外，色条也数不到）。
  let lastSegKey = '';
  $effect(() => {
    const key = segments.map((seg) => `${seg.start}-${seg.end}`).join('|');
    if (!key || key === lastSegKey || !(duration > 0)) return;
    lastSegKey = key;
    const lo = Math.max(0, Math.min(...segments.map((seg) => seg.start)));
    const hi = Math.min(duration, Math.max(...segments.map((seg) => seg.end)));
    if (hi - lo <= 0) return;
    const pad = Math.max(0.4, (hi - lo) * 0.04);
    // `savedView` 要存「改之前的视窗」：读取与 `setView` 的写入都放进 untrack，
    // 否则「读 viewStart → 写 viewStart」会让本 effect 自己触发自己。
    untrack(() => {
      savedView = { start: viewStart, span: viewSpan };
      setView({ start: Math.max(0, lo - pad), span: Math.min(duration, hi + pad) - Math.max(0, lo - pad) });
    });
  });
  const zoomSlider = $derived(
    duration > 0 ? spanToSlider(viewSpan, duration, MIN_SPAN) : 0,
  );

  // 外部重置（弹层「重置全片」/ 快捷键 X / 换片）同步到波形：`scoped` 从真变假时
  // 清掉 `lastSegKey`（否则重选同一章节不会自动聚焦）并把视窗还原全片。
  let wasScoped = false;
  $effect(() => {
    const now = scoped;
    const prev = wasScoped;
    wasScoped = now;
    if (prev && !now) {
      untrack(() => {
        lastSegKey = '';
        savedView = null;
        editing = null;
        if (duration > 0) fitAll();
      });
    }
  });

  // 换片 / 片长变化：重置视窗并拉全片概览波形当底图。
  $effect(() => {
    // 依赖只有 mediaId / duration：其余状态一律 untrack 读、untrack 写。
    // 原先 `if (id !== peaksMediaId)` 读的就是本 effect 自己写的字段，缩放时
    // 每改一次视窗都会把这条 effect 再叫醒一轮（靠后续守卫才收敛）。
    const id = mediaId;
    const total = Math.max(0.01, duration || 0);
    untrack(() => {
      if (!id) {
        peaks = [];
        peaksMediaId = '';
        viewStart = 0;
        viewSpan = 1;
        return;
      }
      if (id !== peaksMediaId) {
        peaksMediaId = id;
        viewStart = 0;
        viewSpan = total;
        savedView = null;
        void fetchPeaks(id, 0, total, 1800);
      } else if (viewSpan <= 0 || viewSpan > total) {
        viewSpan = total;
        viewStart = 0;
      }
    });
  });

  // 视窗变化 → 防抖重采样（放大后波形保持高清）。
  $effect(() => {
    const id = peaksMediaId;
    const from = viewStart;
    const to = viewStart + viewSpan;
    if (!id || !(viewSpan > 0) || disabled) return;
    const bins = Math.min(2400, Math.max(600, Math.round((width || 600) * 1.5)));
    clearTimeout(peaksTimer);
    peaksTimer = window.setTimeout(() => {
      void fetchPeaks(id, from, to, bins);
    }, 120);
  });

  async function fetchPeaks(id: string, from: number, to: number, bins: number) {
    if (id !== peaksMediaId) return;
    // 概览缓存命中就不用重拉（全片底图）。
    const isOverview = from <= 0.01 && to >= duration - 0.01;
    if (isOverview && peaks.length && peaksFrom === 0 && peaksTo >= duration - 0.01) return;
    loadingPeaks = true;
    try {
      const res = await api.peaks(id, { from, to, bins });
      if (peaksMediaId !== id) return;
      peaks = res.peaks || [];
      peaksFrom = from;
      peaksTo = to;
    } catch {
      if (peaksMediaId === id) peaks = [];
    } finally {
      if (peaksMediaId === id) loadingPeaks = false;
    }
  }

  let ro: ResizeObserver | null = null;
  $effect(() => {
    ro?.disconnect();
    if (!wrapEl) return;
    width = wrapEl.clientWidth;
    ro = new ResizeObserver(() => {
      if (wrapEl) width = wrapEl.clientWidth;
    });
    ro.observe(wrapEl);
  });
  onDestroy(() => {
    ro?.disconnect();
    clearTimeout(peaksTimer);
  });

  function xOf(t: number): number {
    if (!(viewSpan > 0) || !(width > 0)) return 0;
    return ((t - viewStart) / viewSpan) * width;
  }

  function timeOf(clientX: number): number {
    if (!wrapEl || !(width > 0)) return 0;
    const rect = wrapEl.getBoundingClientRect();
    const ratio = Math.max(0, Math.min(1, (clientX - rect.left) / rect.width));
    return Math.max(0, Math.min(duration, viewStart + ratio * viewSpan));
  }

  /** 圆角矩形路径：只负责 path，fill / stroke 交给调用方。 */
  function roundRectPath(
    ctx: CanvasRenderingContext2D,
    x: number,
    y: number,
    w: number,
    h: number,
    r: number,
  ) {
    const rad = Math.max(0, Math.min(r, w / 2, h / 2));
    ctx.beginPath();
    ctx.moveTo(x + rad, y);
    ctx.arcTo(x + w, y, x + w, y + h, rad);
    ctx.arcTo(x + w, y + h, x, y + h, rad);
    ctx.arcTo(x, y + h, x, y, rad);
    ctx.arcTo(x, y, x + w, y, rad);
    ctx.closePath();
  }

  function resolveToken(name: string, fallback: string): string {
    if (!wrapEl) return fallback;
    const raw = getComputedStyle(wrapEl).getPropertyValue(name).trim();
    if (!raw) return fallback;
    if (!/color-mix|var\(/i.test(raw)) return raw;
    const probe = document.createElement('span');
    probe.style.display = 'none';
    probe.style.color = raw;
    wrapEl.appendChild(probe);
    const computed = getComputedStyle(probe).color || fallback;
    probe.remove();
    return computed;
  }

  // 重绘画布：刻度 → 波形 → 章节色条 → 字幕分布
  $effect(() => {
    const canvas = canvasEl;
    const w = width;
    const total = Math.max(0.01, duration);
    const vStart = viewStart;
    const vSpan = Math.max(0.2, viewSpan);
    const data = peaks;
    const cueList = cues;
    const phX = xOf(playTime);
    if (!canvas || w < 20) return;
    const h = canvas.clientHeight || 110;
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(h * dpr);
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);

    const sep = resolveToken('--line', 'rgba(128,128,128,0.22)');
    const sepStrong = resolveToken('--line-strong', 'rgba(128,128,128,0.45)');
    const ink3 = resolveToken('--ink-3', '#888');
    const ink2 = resolveToken('--ink-2', '#666');
    const waveCol = resolveToken('--wave-played', 'rgba(55,106,170,0.55)');
    const cueCol = resolveToken('--accent-soft', 'rgba(59,130,246,0.24)');
    const accentCol = resolveToken('--accent', '#3b82f6');

    paintRuler(ctx, {
      viewStart: vStart,
      viewSpan: vSpan,
      width: w,
      rulerH: RULER_H,
      separator: sep,
      separatorStrong: sepStrong,
      text: ink3,
      xOf,
      avoid: (() => {
        const avoidHalf = playTime >= 3600 ? 44 : 28;
        return [phX - avoidHalf, phX + avoidHalf];
      })(),
    });

    const stripTop = RULER_H + 2;
    const stripBottom = stripTop + STRIP_H;
    /**
     * 章节色条：**先画全部区间，再画全部时刻点**。
     *
     * 顺序不能反：时刻点只有 8px 宽，一旦先画就会被相邻章节的胶囊盖掉；
     * 而「每条标记各画各的、后画的盖先画的」正是旧实现把色条画错的机制。
     * 区间用胶囊（选中 = 强调色，未选 = 中性细条），时刻点用「1px 竖线 + 菱形」，
     * 与核对台 `ChapterTrack` 的时刻点同一套语言——同一个数据在两处长得一样。
     */
    if (stripItems.length) {
      for (const item of stripItems) {
        if (item.isPoint) continue;
        const x0 = Math.max(0, xOf(item.start));
        const x1 = Math.min(w, xOf(item.end));
        if (x1 < -2 || x0 > w + 2) continue;
        const barW = Math.max(3, x1 - x0 - 2);
        // 全片导出时每一章都在范围内：色条必须整条是强调色，否则「全片」胶囊
        // 配一条全灰色条，读起来像「什么都没选」。
        const picked =
          isFullClip(clip) ||
          selectedSet.has(item.mark.id) ||
          clip.chapterId === item.mark.id;
        ctx.fillStyle = picked ? accentCol : sep;
        // 选中要够「实」：0.55 压在浅灰轨道上会洗成淡紫，看起来像禁用态。
        ctx.globalAlpha = picked ? 0.78 : 0.32;
        roundRectPath(ctx, x0, stripTop + 3, barW, STRIP_H - 6, 3);
        ctx.fill();
      }
      ctx.globalAlpha = 1;

      for (const item of stripItems) {
        if (!item.isPoint) continue;
        const px = Math.max(1, Math.min(w - 1, xOf(item.start)));
        const cy = stripTop + STRIP_H / 2;
        ctx.globalAlpha = 0.5;
        ctx.fillStyle = sepStrong;
        ctx.fillRect(px - 0.5, stripTop + 2, 1, STRIP_H - 4);
        ctx.globalAlpha = 1;
        ctx.fillStyle = ink2;
        ctx.beginPath();
        ctx.moveTo(px, cy - 4);
        ctx.lineTo(px + 4, cy);
        ctx.lineTo(px, cy + 4);
        ctx.lineTo(px - 4, cy);
        ctx.closePath();
        ctx.fill();
      }
    }

    // 波形柱
    const waveTop = stripBottom + 3;
    const waveBottom = h;
    const waveH = Math.max(12, waveBottom - waveTop);
    const midY = waveTop + waveH / 2;
    if (data.length > 0) {
      ctx.fillStyle = waveCol;
      const barStep = 2;
      for (let px = 0; px < w; px += barStep) {
        const t0 = vStart + (px / w) * vSpan;
        const t1 = vStart + ((px + barStep) / w) * vSpan;
        const i0 = Math.max(0, Math.floor(((t0 - peaksFrom) / Math.max(0.001, peaksTo - peaksFrom)) * data.length));
        const i1 = Math.min(data.length - 1, Math.ceil(((t1 - peaksFrom) / Math.max(0.001, peaksTo - peaksFrom)) * data.length));
        let peak = 0;
        for (let i = i0; i <= i1; i++) {
          if (data[i] > peak) peak = data[i];
        }
        const barH = Math.max(1.5, peak * (waveH * 0.88));
        ctx.fillRect(px, midY - barH / 2, 1.5, barH);
      }
    } else {
      ctx.fillStyle = sep;
      ctx.fillRect(0, midY, w, 1);
    }

    // 底部字幕分布条
    const cueY = h - CUE_H;
    ctx.fillStyle = cueCol;
    for (const c of cueList) {
      if (c.end < vStart || c.start > vStart + vSpan) continue;
      const x0 = Math.max(0, xOf(c.start));
      const x1 = Math.min(w, xOf(c.end));
      if (x1 - x0 < 0.8) continue;
      ctx.fillRect(x0, cueY, Math.max(1.5, x1 - x0), CUE_H - 2);
    }
    void total;
  });

  function setView(next: { start: number; span: number }) {
    const total = Math.max(0.01, duration || 0);
    const clamped = clampTimelineView(next.start, next.span, total, MIN_SPAN);
    viewStart = clamped.start;
    viewSpan = clamped.span;
  }

  function zoomAt(factor: number, anchor?: number) {
    if (!(duration > 0)) return;
    const at = anchor ?? playTime;
    setView(zoomTimelineView({ start: viewStart, span: viewSpan }, at, factor, duration, MIN_SPAN));
  }

  function onSliderInput(value: number) {
    if (!(duration > 0)) return;
    const span = sliderToSpan(value, duration, MIN_SPAN);
    const center = viewStart + viewSpan / 2;
    setView({ start: center - span / 2, span });
  }

  function fitAll() {
    const next = fitTimelineView(duration, viewSpan, MIN_SPAN);
    savedView = null;
    viewStart = next.start;
    viewSpan = next.span;
  }

  function focusSelection() {
    if (!(duration > 0)) return;
    const from = scoped ? Math.max(0, effIn) : 0;
    const to = scoped ? Math.min(duration, effOut) : duration;
    savedView = { start: viewStart, span: viewSpan };
    // `force: true`：这是用户明确要求「把视野收到选区」，必须重排；
    // 但同样左右留白 ~20%，不再把蓝线/棕褐线贴死在视窗两端（否则无法继续微调）。
    setView(frameSelectionView(from, to, duration, { start: viewStart, span: viewSpan }, {
      force: true,
      minSpan: MIN_SPAN,
    }));
  }

  function onWheel(e: WheelEvent) {
    if (!(duration > 0)) return;
    // 触控板捏合（ctrlKey）缩放更灵敏；普通滚轮柔和缩放；横向滚动 / Shift = 平移。
    if (e.ctrlKey || e.metaKey) {
      e.preventDefault();
      zoomAt(Math.exp(e.deltaY * 0.012), timeOf(e.clientX));
      return;
    }
    if (e.shiftKey || Math.abs(e.deltaX) > Math.abs(e.deltaY)) {
      const delta = Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY;
      if (!delta) return;
      e.preventDefault();
      setView({ start: viewStart + (delta / Math.max(1, width)) * viewSpan, span: viewSpan });
      return;
    }
    if (Math.abs(e.deltaY) < 1) return;
    e.preventDefault();
    zoomAt(Math.exp(e.deltaY * 0.0022), timeOf(e.clientX));
  }

  function localY(clientY: number): number {
    if (!wrapEl) return 0;
    return clientY - wrapEl.getBoundingClientRect().top;
  }

  /**
   * 提交选区。
   *
   * `autoFocus` 只给「框选松手」用：把视窗适度放大到选区 + 左右留白，方便接着微调。
   * **把手微调与行内输入一律 `autoFocus: false`**——每调一下松手就重缩放视窗，
   * 会让用户根本没法对帧（旧实现三处都调同一个 `commitRange`，体验完全不可用）。
   */
  function commitRange(start: number, end: number, opts: { autoFocus?: boolean } = {}) {
    if (disabled) return;
    const lo = Math.max(0, Math.min(start, end));
    const hi = Math.min(duration, Math.max(start, end));
    if (hi - lo < MIN_CLIP_S) return;
    const isNearlyFull = lo <= 0.05 && hi >= duration - 0.05;
    oncommitclip?.(isNearlyFull ? FULL_CLIP : normalizeClip(customScope(lo, hi), duration));
    if (isNearlyFull || opts.autoFocus !== true) return;
    // 选完把视窗收到「这段 + 左右各留微调空隙」：旧实现 0 边距撑满，蓝线贴死 x=0、
    // 棕褐线贴死 x=width，想再往左/往右各拖半帧对帧时把手已经出界。
    savedView = { start: viewStart, span: viewSpan };
    setView(
      frameSelectionView(lo, hi, duration, { start: viewStart, span: viewSpan }, {
        minSpan: MIN_SPAN,
      }),
    );
  }

  /** 清除选区并把波形还原到全片（P4：与右侧「适配」语义彻底分开）。 */
  function resetToFull() {
    if (disabled) return;
    editing = null;
    lastSegKey = '';
    savedView = null;
    oncommitclip?.(FULL_CLIP);
    fitAll();
  }

  function beginDrag(kind: 'playhead' | 'in' | 'out' | 'range', e: PointerEvent) {
    if (!(duration > 0)) return;
    if (disabled && kind !== 'playhead') return;
    e.preventDefault();
    e.stopPropagation();
    const target = e.currentTarget as HTMLElement;
    // 合成事件（无窗口取证脚本）里 pointerId 可能不是活跃指针，捕获会抛 NotFoundError；
    // 拿不到捕获不影响拖动本身（监听器挂在 target 上），别让它中断整个拖拽状态机。
    try {
      target.setPointerCapture(e.pointerId);
    } catch {
      /* 忽略：没有指针捕获也能拖 */
    }
    const y = localY(e.clientY);
    const startTime = timeOf(e.clientX);
    dragKind = kind;
    dragMoved = false;
    dragStartTime = startTime;
    if (kind === 'in' || kind === 'out') {
      // **两头都严格保留原边界**：旧实现这里把另一端写成了 `startTime`（把手自身位置），
      // 于是拖出点时左蓝线瞬间跳到右棕褐线上（等于消失），拖入点时右棕褐线消失。
      draftIn = scoped ? clip.start : 0;
      draftOut = scoped ? clip.end : duration;
    } else {
      draftIn = startTime;
      draftOut = startTime;
    }

    const update = (ev: PointerEvent) => {
      const t = timeOf(ev.clientX);
      const dy = Math.abs(localY(ev.clientY) - y);
      const dx = Math.abs(xOf(t) - xOf(startTime));
      if (kind === 'playhead' || kind === 'range') {
        if (!dragMoved && (dx > CLICK_SLOP || dy > CLICK_SLOP) && kind === 'playhead') {
          // 从单击升级为框选
          dragKind = 'range';
          dragMoved = true;
        }
        if (dragKind === 'range') {
          draftIn = Math.min(startTime, t);
          draftOut = Math.max(startTime, t);
          onscrub?.(t);
          return;
        }
        onscrub?.(t);
        onseek?.(t);
        return;
      }
      dragMoved = true;
      if (kind === 'in') {
        draftIn = Math.max(0, Math.min(draftOut - MIN_CLIP_S, t));
        onscrub?.(draftIn);
      } else {
        draftOut = Math.min(duration, Math.max(draftIn + MIN_CLIP_S, t));
        onscrub?.(draftOut);
      }
    };

    if (kind === 'playhead') {
      onscrub?.(startTime);
      onseek?.(startTime);
    }

    // 触边自动平移（只给 in / out 把手）：按住蓝线往左拖、棕褐线往右拖时，
    // 指针贴住轨道边缘就推开视野，不必「松手 → 缩小 → 再抓」。
    let panTimer: number | undefined;
    let lastPanAt = 0;
    let pointerX = e.clientX;
    const stopPan = () => {
      if (panTimer !== undefined) {
        clearInterval(panTimer);
        panTimer = undefined;
      }
    };
    const startPan = () => {
      if (panTimer !== undefined) return;
      panTimer = window.setInterval(() => {
        const rect = wrapEl?.getBoundingClientRect();
        if (!rect || !(rect.width > 0)) return;
        const speed = edgePanDelta(
          pointerX,
          rect.left,
          rect.width,
          { start: viewStart, span: viewSpan },
          duration,
        );
        if (speed === 0) {
          lastPanAt = 0;
          return;
        }
        const now = performance.now();
        const dt = lastPanAt ? Math.min(0.2, (now - lastPanAt) / 1000) : 0.032;
        lastPanAt = now;
        setView({ start: viewStart + speed * viewSpan * dt, span: viewSpan });
        // 视野动了，把手要跟着时间点重新钳位，否则会「拖出画面」。
        if (kind === 'in') draftIn = Math.max(0, Math.min(draftOut - MIN_CLIP_S, timeOf(pointerX)));
        else draftOut = Math.min(duration, Math.max(draftIn + MIN_CLIP_S, timeOf(pointerX)));
        onscrub?.(kind === 'in' ? draftIn : draftOut);
      }, 32);
    };

    const onMove = (ev: PointerEvent) => {
      pointerX = ev.clientX;
      update(ev);
      if (kind === 'in' || kind === 'out') startPan();
    };

    const finish = () => {
      stopPan();
      target.removeEventListener('pointermove', onMove);
      target.removeEventListener('pointerup', finish);
      target.removeEventListener('pointercancel', finish);
      const finished = dragKind;
      dragKind = null;
      if (finished === 'range') {
        // 框选松手才重排视窗（留白 ~20%，不贴死）
        commitRange(draftIn, draftOut, { autoFocus: true });
      } else if (finished === 'in' || finished === 'out') {
        // 微调松手：**严禁重缩放视窗**，保持稳定视野继续对帧
        commitRange(
          finished === 'in' ? draftIn : effIn,
          finished === 'out' ? draftOut : effOut,
          { autoFocus: false },
        );
        onseek?.(finished === 'in' ? draftIn : draftOut);
      }
    };

    target.addEventListener('pointermove', onMove);
    target.addEventListener('pointerup', finish);
    target.addEventListener('pointercancel', finish);
  }

  function startInlineEdit(which: 'in' | 'out') {
    if (disabled) return;
    editing = which;
    inDraft = tcShort(effIn);
    outDraft = effOut > 0 ? tcShort(effOut) : '';
  }

  function commitInline(which: 'in' | 'out') {
    const parsed = parseTimeInput(which === 'in' ? inDraft : outDraft);
    editing = null;
    if (parsed === null || !(duration > 0)) return;
    const start = which === 'in' ? parsed : effIn;
    const end = which === 'out' ? parsed : effOut || duration;
    if (end - start < MIN_CLIP_S) return;
    commitRange(start, end);
    onseek?.(which === 'in' ? start : end);
  }

  const inX = $derived(xOf(effIn));
  const outX = $derived(xOf(effOut));
  const playX = $derived(xOf(playTime));
  const phShift = $derived.by(() => {
    const edgeMargin = playTime >= 3600 ? 46 : 34;
    return playX < edgeMargin ? '0%' : playX > width - edgeMargin ? '-100%' : '-50%';
  });
  const zoomRatio = $derived(duration > 0 ? Math.max(1, duration / Math.max(0.1, viewSpan)) : 1);
  const multiCount = $derived(segments.length);
  /**
   * 全片态（`isFullClip(clip)` 且无 segments）**不渲染把手**：没有范围可调，
   * 画在 0 与片尾只会被读成「装饰边」。多段选区本来就不渲染，保持。
   */
  const showHandles = $derived(duration > 0 && !multiCount && scoped);
  const stripTopPx = RULER_H + 2;
</script>

<div class="trim-panel" aria-label="波形入点与出点裁切时间轴">
  <div class="trim-head">
    <div class="io-readout">
      {#if editing === 'in'}
        <input
          class="inline-input mono"
          type="text"
          bind:value={inDraft}
          onkeydown={(e) => {
            if (e.key === 'Enter') commitInline('in');
            else if (e.key === 'Escape') editing = null;
          }}
          onblur={() => commitInline('in')}
          aria-label="入点时间微调"
        />
      {:else}
        <button
          type="button"
          class="io-chip mono"
          disabled={disabled}
          ondblclick={() => startInlineEdit('in')}
          title="双击微调入点；平时直接拖波形或在播放时按 I 打点"
        >
          <span class="tag in">IN</span>{tcShort(effIn)}
        </button>
      {/if}
      <span class="arrow">→</span>
      {#if editing === 'out'}
        <input
          class="inline-input mono"
          type="text"
          bind:value={outDraft}
          onkeydown={(e) => {
            if (e.key === 'Enter') commitInline('out');
            else if (e.key === 'Escape') editing = null;
          }}
          onblur={() => commitInline('out')}
          aria-label="出点时间微调"
        />
      {:else}
        <button
          type="button"
          class="io-chip mono"
          disabled={disabled}
          ondblclick={() => startInlineEdit('out')}
          title="双击微调出点；平时直接拖波形或在播放时按 O 打点"
        >
          <span class="tag out">OUT</span>{effOut > 0 ? tcShort(effOut) : '片尾'}
        </button>
      {/if}
      <span class="trim-len mono">
        {multiCount > 1
          ? `已选 ${multiCount} 段 · 共 ${formatDuration(totalSelected)}`
          : scoped
            ? `裁切 ${formatDuration(spanLen)}`
            : `全片 ${formatDuration(duration)}`}
      </span>
      {#if scoped}
        <button
          type="button"
          class="clear-btn"
          onclick={resetToFull}
          {disabled}
          title="取消当前选区并还原全片波形视图（快捷键 X），方便重新框选"
        >
          <Icon name="close" size={10} />
          清除选区
        </button>
      {/if}
    </div>

    <div class="zoom-tools">
      <button
        type="button"
        class="z-btn"
        onclick={() => zoomAt(1.5)}
        disabled={zoomRatio <= 1.01}
        title="缩小波形"
        aria-label="缩小波形"
      >
        <Icon name="minus" size={11} />
      </button>
      <input
        class="zoom-slider"
        type="range"
        min="0"
        max="100"
        step="0.5"
        value={zoomSlider}
        {disabled}
        oninput={(e) => onSliderInput(Number(e.currentTarget.value))}
        title="缩放波形（左 = 全片，右 = 逐帧级）"
        aria-label="波形缩放"
      />
      <button
        type="button"
        class="z-btn"
        onclick={() => zoomAt(0.65)}
        disabled={!(duration > 2)}
        title="放大波形（精细微调入/出点）"
        aria-label="放大波形"
      >
        <Icon name="plus" size={11} />
      </button>
      <button
        type="button"
        class="z-btn text mono"
        class:on={zoomRatio <= 1.05}
        onclick={fitAll}
        disabled={!(duration > 0)}
        title="将波形视野缩放到整片（不改变当前选区）"
      >
        适配
      </button>
      <button
        type="button"
        class="z-btn text mono"
        onclick={focusSelection}
        disabled={!(duration > 0) || !scoped}
        title="把视窗收到当前选区"
      >
        聚焦选区
      </button>
    </div>
  </div>

  <div
    class="wave-track"
    bind:this={wrapEl}
    role="slider"
    tabindex="0"
    aria-label="点击定位播放头、拖动框选范围、点击章节条勾选章节"
    aria-valuemin={0}
    aria-valuemax={Math.round(duration)}
    aria-valuenow={Math.round(playTime)}
    onpointerdown={(e) => beginDrag('playhead', e)}
    onwheel={onWheel}
  >
    <canvas bind:this={canvasEl}></canvas>

    <!-- 章节色条：区间单击 = 勾选/取消该章；时刻点单击 = 跳转（它无法成为导出区间） -->
    <div class="chapter-strip" style={`top:${stripTopPx}px;height:${STRIP_H}px`}>
      {#each stripItems as item (item.mark.id)}
        {@const x0 = xOf(item.start)}
        {@const x1 = xOf(item.end)}
        {#if item.isPoint}
          <!--
            时刻点的热区是**固定 14px 的竖条**，只覆盖自己。
            旧实现给它 `width: x1 - x0` 且 x1 取自 `end ?? duration`，
            于是每个时刻点都在真章节上面盖了一条铺到片尾的透明按钮，
            点「章节三」实际切换的是「后射精点」。
          -->
          <button
            type="button"
            class="chapter-point"
            style={`left:${Math.max(0, Math.min(width - POINT_HIT_W, x0 - POINT_HIT_W / 2))}px`}
            disabled={disabled}
            onclick={(e) => {
              e.stopPropagation();
              onseek?.(item.start);
            }}
            onpointerdown={(e) => e.stopPropagation()}
            onpointerenter={() => (hoverChapter = item.mark.id)}
            onpointerleave={() => (hoverChapter = '')}
            title={`${item.mark.title} · 时刻点 ${formatClock(item.start)} · 单击跳到该时刻`}
            aria-label={`跳到时刻点 ${item.mark.title}（${formatClock(item.start)}）`}
          >
            {#if hoverChapter === item.mark.id}
              <span class="chapter-tip">{item.mark.title} · 时刻点 {formatClock(item.start)}</span>
            {/if}
          </button>
        {:else if x1 > 0 && x0 < width && x1 - x0 > 2}
          <button
            type="button"
            class="chapter-hit"
            class:selected={isFullClip(clip) || selectedSet.has(item.mark.id)}
            style={`left:${Math.max(0, x0)}px;width:${Math.max(4, x1 - x0 - 2)}px`}
            disabled={disabled}
            onclick={(e) => {
              e.stopPropagation();
              ontogglechapter?.(item.mark.id);
            }}
            onpointerdown={(e) => e.stopPropagation()}
            onpointerenter={() => (hoverChapter = item.mark.id)}
            onpointerleave={() => (hoverChapter = '')}
            title={`${item.mark.title} · ${formatClock(item.start)}–${formatClock(item.end)}${item.mark.coverage ? ` · ${item.mark.coverage.cue_count ?? 0} 条` : ''}`}
            aria-pressed={selectedSet.has(item.mark.id)}
            aria-label={`选择章节 ${item.mark.title}`}
          >
            <span class="chapter-name">{item.mark.title}</span>
            {#if hoverChapter === item.mark.id}
              <span class="chapter-tip">
                {item.mark.title} · {formatClock(item.start)}–{formatClock(item.end)}
                {#if item.mark.coverage}· {item.mark.coverage.cue_count ?? 0} 条{/if}
              </span>
            {/if}
          </button>
        {/if}
      {/each}
    </div>

    <!-- 多段选区 / 单选区的高亮与压暗 -->
    {#if multiCount > 1}
      {#each segments as seg, index (index)}
        {@const a = Math.max(0, xOf(seg.start))}
        {@const b = Math.min(width, xOf(seg.end))}
        {#if b > 0 && a < width}
          <div class="seg-box" style={`left:${a}px;width:${Math.max(2, b - a)}px`}></div>
        {/if}
      {/each}
    {:else if duration > 0}
      {#if inX > 0}
        <div class="shade left" style={`width:${Math.min(width, Math.max(0, inX))}px`}></div>
      {/if}
      {#if outX < width}
        <div
          class="shade right"
          style={`left:${Math.max(0, Math.min(width, outX))}px;right:0`}
        ></div>
      {/if}
      {#if outX > 0 && inX < width}
        <div
          class="trim-box"
          class:active={scoped || dragKind !== null}
          style={`left:${Math.max(0, inX)}px;width:${Math.max(2, Math.min(width, outX) - Math.max(0, inX))}px`}
        ></div>
      {/if}
    {/if}

    <!-- 拖动中的框选预览 -->
    {#if dragKind === 'range'}
      {@const a = Math.max(0, Math.min(xOf(draftIn), width))}
      {@const b = Math.max(0, Math.min(xOf(draftOut), width))}
      <div class="range-preview" style={`left:${a}px;width:${Math.max(2, b - a)}px`}></div>
    {/if}

    <!-- 入 / 出点把手：热区 16px，贴边内偏移，绝不裁半。
         全片态没有范围可调：把手画在 0 与片尾只会被读成「给波形镶了两条边」。
         定位一律 `时间点 − 8px`：按钮内部是居中的 2px 竖线，左缘贴时间点会让
         视觉线整体偏 8px（旧实现入点偏右、出点偏左，对帧时永远差半个把手）。 -->
    {#if showHandles}
      {#if inX >= -10 && inX <= width + 10}
        <button
          type="button"
          class="trim-handle in"
          class:dragging={dragKind === 'in'}
          style={`left:${Math.min(width - 16, Math.max(0, inX - 8))}px`}
          onpointerdown={(e) => beginDrag('in', e)}
          {disabled}
          title={`拖动调整入点（${formatClock(effIn)}）`}
          aria-label="拖动入点把手"
        >
          <span></span>
        </button>
      {/if}
      {#if outX >= -10 && outX <= width + 10}
        <button
          type="button"
          class="trim-handle out"
          class:dragging={dragKind === 'out'}
          style={`left:${Math.min(width - 16, Math.max(0, outX - 8))}px`}
          onpointerdown={(e) => beginDrag('out', e)}
          {disabled}
          title={`拖动调整出点（${formatClock(effOut)}）`}
          aria-label="拖动出点把手"
        >
          <span></span>
        </button>
      {/if}
    {/if}

    <!-- 播放头 -->
    {#if playX >= 0 && playX <= width}
      <div class="playhead" style={`left:${playX}px`}>
        <div class="ph-pill mono" style={`transform:translateX(${phShift})`}>{tcShort(playTime)}</div>
      </div>
    {/if}

    {#if loadingPeaks && !peaks.length}
      <div class="wave-hint">正在加载波形…</div>
    {/if}
  </div>
</div>

<style>
  .trim-panel {
    display: flex;
    flex-direction: column;
    gap: var(--sp-1);
    padding: var(--sp-2) 10px 10px;
    border-radius: var(--rad-card);
    background: var(--surface);
    box-shadow: var(--shadow-card);
    flex: 0 0 auto;
  }
  .trim-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
    flex-wrap: wrap;
  }
  .io-readout {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    flex-wrap: wrap;
    min-width: 0;
  }
  .io-chip,
  .inline-input {
    height: 22px;
    padding: 0 7px;
    border: 0.5px solid var(--line);
    border-radius: var(--rad-control);
    background: var(--canvas);
    color: var(--ink);
    font-size: 11.5px;
    font-variant-numeric: tabular-nums;
    display: inline-flex;
    align-items: center;
    gap: 5px;
    cursor: default;
  }
  .io-chip:hover:not(:disabled) {
    border-color: var(--btn-line-hover);
  }
  .inline-input {
    width: 96px;
    outline: none;
    border-color: var(--accent);
  }
  .tag {
    font-family: var(--font-mono);
    font-size: var(--fs-label);
    font-weight: 700;
    padding: 1px var(--sp-1);
    border-radius: 3px;
    letter-spacing: 0.03em;
  }
  .tag.in {
    background: var(--accent-soft);
    color: var(--accent-text);
  }
  .tag.out {
    background: var(--warn-soft);
    color: var(--warn);
  }
  .arrow {
    color: var(--ink-3);
    font-size: 11px;
  }
  .trim-len {
    font-size: 11.5px;
    color: var(--ink-2);
    font-variant-numeric: tabular-nums;
  }
  /* 「清除选区」：带描边的明确按钮，不再是 11px 无边框文字（旧版 cursor: default
     且无悬停样式，既点不准也看不出能点；还和右侧缩放栏的「全片」重名）。 */
  .clear-btn {
    appearance: none;
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
    height: 24px;
    padding: 0 var(--sp-2);
    border: 1px solid var(--btn-line);
    border-radius: var(--rad-control);
    background: var(--raise);
    color: var(--ink-2);
    font: inherit;
    font-size: var(--fs-sm);
    cursor: pointer;
    transition: color 120ms ease, border-color 120ms ease, background 120ms ease;
  }
  .clear-btn:hover:not(:disabled) {
    color: var(--ink);
    border-color: var(--accent);
    background: color-mix(in srgb, var(--accent) 12%, transparent);
  }
  .clear-btn:disabled {
    opacity: 0.4;
    cursor: default;
  }

  .zoom-tools {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-1);
  }
  .z-btn {
    appearance: none;
    height: 24px;
    min-width: 24px;
    padding: 0 6px;
    border: 1px solid var(--btn-line);
    border-radius: var(--rad-control);
    background: var(--raise);
    color: var(--ink-2);
    font: inherit;
    font-size: var(--fs-sm);
    display: inline-flex;
    align-items: center;
    justify-content: center;
    cursor: default;
  }
  .z-btn:hover:not(:disabled) {
    color: var(--ink);
    border-color: var(--btn-line-hover);
  }
  .z-btn.on {
    border-color: var(--accent);
    color: var(--accent-text);
    background: var(--accent-soft);
  }
  .z-btn:disabled {
    opacity: 0.4;
  }
  .zoom-slider {
    -webkit-appearance: none;
    appearance: none;
    width: 96px;
    height: 16px;
    background: transparent;
    cursor: default;
  }
  .zoom-slider::-webkit-slider-runnable-track {
    height: 3px;
    border-radius: 2px;
    background: var(--well-hover);
  }
  .zoom-slider::-webkit-slider-thumb {
    -webkit-appearance: none;
    width: 14px;
    height: 14px;
    margin-top: -5.5px;
    border-radius: 50%;
    background: var(--raise);
    border: 0.5px solid var(--btn-line-hover);
    box-shadow: 0 1px 2.5px rgba(0, 0, 0, 0.22);
  }
  .zoom-slider:focus-visible::-webkit-slider-thumb {
    border-color: var(--accent-ui);
    box-shadow: 0 0 0 2px var(--accent-ring);
  }

  .wave-track {
    position: relative;
    height: 110px;
    border-radius: var(--rad-control);
    background: var(--canvas);
    border: 0.5px solid var(--line-2);
    overflow: hidden;
    user-select: none;
    -webkit-user-select: none;
    touch-action: none;
    cursor: crosshair;
  }
  canvas {
    display: block;
    width: 100%;
    height: 100%;
  }

  .chapter-strip {
    position: absolute;
    left: 0;
    right: 0;
    pointer-events: none;
  }
  .chapter-hit {
    position: absolute;
    top: 0;
    bottom: 0;
    pointer-events: auto;
    appearance: none;
    border: 0;
    padding: 0 5px;
    border-radius: 4px;
    background: transparent;
    color: var(--ink-3);
    font: inherit;
    font-size: var(--fs-label);
    text-align: left;
    overflow: hidden;
    cursor: default;
    display: flex;
    align-items: center;
  }
  .chapter-hit.selected {
    color: var(--accent-text);
  }
  /* 时刻点：热区固定 14px，菱形由 canvas 画（DOM 只管可点与悬停反馈）。 */
  .chapter-point {
    position: absolute;
    top: 0;
    bottom: 0;
    width: 14px;    padding: 0;
    border: 0;
    background: transparent;
    pointer-events: auto;
    appearance: none;
    cursor: pointer;
  }
  .chapter-point:hover:not(:disabled) {
    background: color-mix(in srgb, var(--ink) 8%, transparent);
    border-radius: 4px;
  }
  .chapter-point:disabled {
    cursor: default;
  }
  .chapter-point .chapter-tip {
    left: 50%;
    transform: translateX(-50%);
  }
  .chapter-hit:disabled {
    opacity: 0.5;
  }
  .chapter-name {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    pointer-events: none;
  }
  .chapter-tip {
    position: absolute;
    top: calc(100% + 4px);
    left: 0;
    z-index: 8;
    padding: 3px var(--sp-1);
    border-radius: 4px;
    background: var(--ink);
    color: var(--canvas);
    font-size: var(--fs-label);
    white-space: nowrap;
    pointer-events: none;
  }

  .shade {
    position: absolute;
    top: 0;
    bottom: 0;
    background: rgba(0, 0, 0, 0.34);
    pointer-events: none;
  }
  .shade.left {
    left: 0;
  }

  .trim-box {
    position: absolute;
    top: 0;
    bottom: 0;
    border-top: 2px solid transparent;
    border-bottom: 2px solid transparent;
    pointer-events: none;
  }
  .trim-box.active {
    border-top-color: var(--accent);
    border-bottom-color: var(--accent);
    background: color-mix(in srgb, var(--accent) 7%, transparent);
  }

  .seg-box,
  .range-preview {
    position: absolute;
    top: 0;
    bottom: 0;
    pointer-events: none;
    border-radius: 2px;
    border-left: 2px solid var(--accent);
    border-right: 2px solid var(--accent);
    background: color-mix(in srgb, var(--accent) 12%, transparent);
  }
  .range-preview {
    background: color-mix(in srgb, var(--accent) 18%, transparent);
    border-color: var(--accent);
  }

  .trim-handle {
    appearance: none;
    position: absolute;
    top: 0;
    bottom: 0;
    width: 16px;
    padding: 0;
    border: 0;
    background: transparent;
    cursor: ew-resize;
    z-index: 5;
    display: flex;
    align-items: center;
    justify-content: center;
  }
  /* 视觉减重：4px 粗条 + 上下两个「耳朵」→ 2px 细线 + 顶部一个 5px 圆点。
     热区仍是 16px（手感不变），只是不再像给波形镶了边框。 */
  .trim-handle span {
    width: 2px;
    height: 100%;
    border-radius: 1px;
    background: var(--accent);
    box-shadow: none;
    transition: width 120ms ease;
  }
  /* 选区短于 16px 时两个把手会互相遮挡：正在拖的那个必须置顶。 */
  .trim-handle.dragging {
    z-index: 7;
  }
  .trim-handle.out span {
    background: var(--warn);
  }
  .trim-handle:hover span,
  .trim-handle.dragging span {
    width: 3px;
  }
  /* 顶部圆点：告诉人「这里可以抓」，但只有一个点，不是两条耳朵 */
  .trim-handle::before {
    content: '';
    position: absolute;
    top: 3px;
    width: 5px;
    height: 5px;
    border-radius: 50%;
    background: var(--accent);
  }
  .trim-handle.out::before {
    background: var(--warn);
  }

  .playhead {
    position: absolute;
    top: 0;
    bottom: 0;
    width: 1.5px;
    background: var(--accent-ui);
    pointer-events: none;
    z-index: 6;
  }
  .ph-pill {
    position: absolute;
    top: 1px;
    left: 50%;
    transform: translateX(-50%);
    background: var(--accent);
    color: var(--on-accent);
    font-size: var(--fs-label);
    line-height: 14px;
    height: 14px;
    padding: 0 var(--sp-1);
    border-radius: 3px;
    white-space: nowrap;
    font-variant-numeric: tabular-nums;
  }
  .wave-hint {
    position: absolute;
    inset: 0;
    display: grid;
    place-items: center;
    font-size: 11.5px;
    color: var(--ink-3);
    pointer-events: none;
  }
  .mono {
    font-family: var(--font-mono);
  }
</style>
