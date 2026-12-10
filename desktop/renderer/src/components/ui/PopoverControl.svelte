<script lang="ts">
  /**
   * 触发器锚定的浮层原语（portal 到 `body` + 视口夹紧）。
   *
   * ## 为什么所有手写弹层都必须用它
   *
   * 2026-12-10 真机报障：核对台检查器里的 TTS 朗读弹层向左展开，被
   * `aside.inspector` 的 `overflow: hidden` 切掉半个下拉框。当时的代码是
   * `position: absolute; right: 0` 挂在 `.tts-split` 上——只要祖先里有
   * `overflow: hidden/auto`、`backdrop-filter`、`transform` 或窄容器，
   * **弹层再怎么算边距都会被裁**。同一天的全仓排查又找出译文轨菜单同样的处境。
   *
   * 所以口径定死（守卫见 `desktop/test/popover-portal-guard.test.cjs`）：
   * 触发器锚定的浮层一律用这个原语，它负责三件事——
   *   1. `use:portal` 挂到 `document.body`：不受祖先 overflow / 包含块影响；
   *   2. `computePopoverPosition()` 做上下翻转 + 视口左右夹紧（`POPOVER_MARGIN = 8`）；
   *   3. `ResizeObserver` + 捕获阶段的 `scroll` / `resize` 重算，祖先滚动、窗口缩放、
   *      内容变高变矮时都不会错位漂浮。
   *
   * 触发器 0×0 时（例如纯定位锚点被卸载）主动关掉，避免浮层孤零零挂在左上角。
   */
  import { tick, type Snippet } from 'svelte';
  import { portal } from '../../lib/portal';
  import {
    computePopoverPosition,
    POPOVER_MARGIN,
    type PopoverAlign,
  } from '../../lib/floatingPosition';

  let {
    open = $bindable(false),
    align = 'right',
    width = 280,
    ariaLabel = undefined,
    /** 浮层类名钩子：迁移过来的旧弹层靠它保住既有的 `verify_*.mjs` 选择器。 */
    panelClass = '',
    /** `sheet` = 带内边距的面板；`menu` = 4px 内衬、更小圆角的菜单形态。 */
    variant = 'sheet',
    onclose = undefined,
    trigger,
    children,
  }: {
    open?: boolean;
    align?: PopoverAlign;
    width?: number | string;
    ariaLabel?: string;
    panelClass?: string;
    variant?: 'sheet' | 'menu';
    onclose?: () => void;
    trigger: Snippet<[{ open: boolean; toggle: () => void }]>;
    children: Snippet<[{ close: () => void }]>;
  } = $props();

  let wrapEl = $state<HTMLDivElement | null>(null);
  let popEl = $state<HTMLDivElement | null>(null);
  let coords = $state<{ left: number; top: number }>({ left: -9999, top: -9999 });
  let ready = $state(false);

  function close() {
    if (!open) return;
    open = false;
    onclose?.();
  }

  function toggle() {
    if (open) close();
    else open = true;
  }

  const widthCss = $derived(typeof width === 'number' ? `${width}px` : width);

  /** 视口尺寸：单独取一次，`computePopoverPosition` 的纯函数单测用同一份口径。 */
  function viewportSize() {
    return { width: window.innerWidth, height: window.innerHeight };
  }

  function updatePosition() {
    if (!wrapEl || !popEl) return;
    const anchor = wrapEl.getBoundingClientRect();
    if (anchor.width === 0 && anchor.height === 0) {
      close();
      return;
    }
    // 量**渲染后**的尺寸：`width={280}` 只是理想值，`max-width: calc(100vw - 20px)`
    // 与内容换行都会让它更窄更高。夹紧必须按真实尺寸算，否则贴边时仍会溢出。
    const popRect = popEl.getBoundingClientRect();
    const fallbackW = typeof width === 'number' ? width : 280;
    const pos = computePopoverPosition(
      { left: anchor.left, top: anchor.top, width: anchor.width, height: anchor.height },
      { width: popRect.width || fallbackW, height: popRect.height || 180 },
      viewportSize(),
      align,
      { margin: POPOVER_MARGIN },
    );
    coords = { left: pos.left, top: pos.top };
    ready = true;
  }

  $effect(() => {
    if (!open) {
      ready = false;
      return;
    }
    let disposed = false;
    void tick().then(() => {
      if (!disposed) updatePosition();
    });

    const onReflow = () => {
      if (!disposed) updatePosition();
    };
    const ro =
      typeof ResizeObserver !== 'undefined' && popEl ? new ResizeObserver(onReflow) : null;
    if (ro && popEl) ro.observe(popEl);

    const onPointerDown = (e: PointerEvent) => {
      const target = e.target as Node | null;
      if (!target) return;
      if (wrapEl?.contains(target) || popEl?.contains(target)) return;
      if (target instanceof Element && target.closest('.ui-tip, .ui-pop')) return;
      close();
    };
    const onKeydown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.stopPropagation();
        close();
      }
    };

    // `scroll` 用捕获阶段：祖先容器（检查器滚动区、表格虚拟列表）内部滚动
    // 不会冒泡到 window，只有捕获能收到。这是「祖先滚动时浮层错位漂浮」的根治点。
    window.addEventListener('resize', onReflow);
    window.addEventListener('scroll', onReflow, true);
    window.addEventListener('pointerdown', onPointerDown, true);
    window.addEventListener('keydown', onKeydown, true);
    return () => {
      disposed = true;
      ro?.disconnect();
      window.removeEventListener('resize', onReflow);
      window.removeEventListener('scroll', onReflow, true);
      window.removeEventListener('pointerdown', onPointerDown, true);
      window.removeEventListener('keydown', onKeydown, true);
    };
  });
</script>

<div class="ui-pop-wrap" bind:this={wrapEl}>
  {@render trigger({ open, toggle })}

  {#if open}
    <div
      bind:this={popEl}
      use:portal
      class="ui-pop {panelClass}"
      class:ready
      class:ui-pop-menu={variant === 'menu'}
      style:width={widthCss}
      style:left="{coords.left}px"
      style:top="{coords.top}px"
      role="dialog"
      aria-label={ariaLabel}
    >
      {@render children({ close })}
    </div>
  {/if}
</div>

<style>
  .ui-pop-wrap {
    position: relative;
    display: inline-flex;
    align-items: center;
  }

  .ui-pop {
    position: fixed;
    /* z 层级口径（全站唯一的浮层阶梯，组件不自己写高 z-index）：
       210 ModalSheet < 280 本原语 < 300 拖放遮罩 < 320 Tooltip / 首启。 */
    z-index: 280;
    /* 夹紧后仍可能比视口高（例如 340px 宽的清理标点面板）。两侧各留 8px
       （= `POPOVER_MARGIN`，与 `computePopoverPosition` 的夹紧区间同一口径），
       多出来的高度交给 overflow-y，绝不越过窗口下缘。 */
    max-width: calc(100vw - var(--sp-4));
    max-height: calc(100vh - var(--sp-4));
    overflow-y: auto;
    background: var(--raise);
    border: 1px solid var(--line);
    border-radius: var(--rad-sheet);
    box-shadow: var(--shadow-pop);
    padding: var(--sp-3) var(--sp-4);
    color: var(--ink);
    -webkit-app-region: no-drag;
    opacity: 0;
    transition: opacity 120ms var(--ease);
  }
  .ui-pop.ready {
    opacity: 1;
  }

  /* 菜单形态：行高更紧、圆角更小、内衬 4px（与 `.menu-item` 的 4px 圆角配套）。
     迁移过来的旧菜单（译文轨 / 顶栏更多 / 历史 / 引擎列表）都吃这一档。 */
  .ui-pop.ui-pop-menu {
    padding: var(--sp-1);
    border-radius: 6px;
  }
</style>
