/**
 * 触发器与面板**不同组件**时的浮层定位 action（portal 到 body + 视口夹紧 + 跟随重算）。
 *
 * ## 什么时候用它，而不是 `PopoverControl`
 *
 * `PopoverControl` 要求触发器和面板在同一个组件里（它用 snippet 渲染两半）。
 * 但仓库里有些浮层的触发按钮在父组件（例如顶栏「清理标点」按钮在 `Toolbar.svelte`，
 * 面板在 `PunctCleanPanel.svelte`），把按钮搬进面板会割裂父组件的布局语义。
 *
 * 那种情况用这个 action：面板节点 `use:anchorPopover={{ anchor: () => 元素 }}`，
 * 它会
 *   1. 把节点挪到 `document.body`（不受祖先 `overflow` / `backdrop-filter` / `transform` 影响）；
 *   2. 用 `computePopoverPosition()` 做上下翻转 + 视口左右夹紧（`POPOVER_MARGIN = 8`）；
 *   3. 监听 `resize`、捕获阶段 `scroll` 与 `ResizeObserver`，祖先滚动 / 窗口缩放 /
 *      内容变高时重算，不会错位漂浮；
 *   4. 点外部与按 Esc 时回调关闭（替代各组件自己写的透明 backdrop）。
 *
 * 面板自己的 CSS **不要再写 `position` / `top` / `right` / `z-index`**：位置与层级
 * 都由这里给（`position: fixed` + `z`），否则会跟内联样式打架。守卫见
 * `desktop/test/popover-portal-guard.test.cjs`。
 */

import { computePopoverPosition, POPOVER_MARGIN, type PopoverAlign } from './floatingPosition';

export interface AnchorPopoverOptions {
  /** 解析锚点元素（每次重算时调用：触发器可能被重渲染）。 */
  anchor: () => HTMLElement | null | undefined;
  /** 水平对齐方式，默认 `right`（面板右缘贴触发器右缘，向左展开）。 */
  align?: PopoverAlign;
  /** 量不到尺寸时的兜底宽度（首帧 `getBoundingClientRect()` 可能为 0）。 */
  width?: number;
  /** 层级。默认 280：与 `PopoverControl` 同一档，位于 ModalSheet(210) 之上。 */
  z?: number;
  /** 点面板与锚点之外的地方。 */
  onOutside?: () => void;
  /** 按 Esc。 */
  onEscape?: () => void;
  /** 锚点消失（例如行被滚出虚拟列表）时请求关闭。 */
  onDetach?: () => void;
}

export function anchorPopover(node: HTMLElement, opts: AnchorPopoverOptions) {
  const align = opts.align ?? 'right';
  const z = opts.z ?? 280;
  const fallbackW = opts.width ?? 240;

  node.style.position = 'fixed';
  node.style.zIndex = String(z);
  // 首帧先藏起来：定位完成前挂到 body 会闪一下左上角。
  node.style.visibility = 'hidden';
  document.body.appendChild(node);

  function place() {
    const anchorEl = opts.anchor();
    if (!anchorEl) {
      opts.onDetach?.();
      return;
    }
    const a = anchorEl.getBoundingClientRect();
    if (a.width === 0 && a.height === 0) {
      opts.onDetach?.();
      return;
    }
    const r = node.getBoundingClientRect();
    const pos = computePopoverPosition(
      { left: a.left, top: a.top, width: a.width, height: a.height },
      { width: r.width || fallbackW, height: r.height || 200 },
      { width: window.innerWidth, height: window.innerHeight },
      align,
      { margin: POPOVER_MARGIN },
    );
    node.style.left = `${pos.left}px`;
    node.style.top = `${pos.top}px`;
    node.style.visibility = 'visible';
  }

  // 首帧：等一次布局再量，否则拿到的是 0×0。
  const raf = requestAnimationFrame(place);

  const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(place) : null;
  ro?.observe(node);

  function onPointerDown(e: PointerEvent) {
    const target = e.target as Node | null;
    if (!target) return;
    if (node.contains(target)) return;
    const anchorEl = opts.anchor();
    if (anchorEl?.contains(target)) return;
    opts.onOutside?.();
  }

  function onKeydown(e: KeyboardEvent) {
    if (e.key === 'Escape') opts.onEscape?.();
  }

  window.addEventListener('resize', place);
  // 捕获阶段：祖先容器内部滚动不冒泡到 window，只有捕获能收到。
  window.addEventListener('scroll', place, true);
  window.addEventListener('pointerdown', onPointerDown, true);
  window.addEventListener('keydown', onKeydown, true);

  return {
    update(next: AnchorPopoverOptions) {
      opts = next;
      place();
    },
    destroy() {
      cancelAnimationFrame(raf);
      ro?.disconnect();
      window.removeEventListener('resize', place);
      window.removeEventListener('scroll', place, true);
      window.removeEventListener('pointerdown', onPointerDown, true);
      window.removeEventListener('keydown', onKeydown, true);
      node.remove();
    },
  };
}
