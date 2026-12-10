/**
 * Portal 浮层（Tooltip / Popover）的视口防溢出与碰撞翻转定位纯函数。
 *
 * 零运行时依赖，供 `node --test` 与 Svelte 组件共用。
 *
 * ## 为什么集中在这里
 *
 * 2026-12-10 真机报障：核对台检查器里的 TTS 朗读弹层向左展开，被 `aside.inspector`
 * 的 `overflow: hidden` 切掉半个下拉框。根因不是「右边距算错了」，而是**弹层挂在
 * 会被裁切的容器里**（`position: absolute` 的祖先一旦有 `overflow: hidden`，
 * 子元素再怎么夹紧也没用）。同一天的全仓排查又找出译文轨菜单同样的处境。
 *
 * 所以口径定死：**触发器锚定的浮层一律 portal 到 body + 在这里做视口夹紧**。
 * 夹紧的目标区间是 `[margin, viewport - size - margin]`，默认 `margin = 8`
 * （`POPOVER_MARGIN`）——比 mac 控件 10px 的呼吸更紧一档，保证「贴着窗口边」
 * 时浮层也不会露出 1px 的缝。
 */

export interface RectBox {
  left: number;
  top: number;
  width: number;
  height: number;
}

export interface SizeBox {
  width: number;
  height: number;
}

export interface PositionResult {
  left: number;
  top: number;
  placement: 'top' | 'bottom' | 'left' | 'right';
}

export type TooltipPlacement = 'top' | 'bottom' | 'left' | 'right';
export type PopoverAlign = 'left' | 'right' | 'center';

/** 浮层与视口边缘的最小间距（`computePopoverPosition` 的默认值）。 */
export const POPOVER_MARGIN = 8;

function clamp(value: number, min: number, max: number): number {
  if (max < min) return min;
  return Math.min(Math.max(value, min), max);
}

/**
 * 把浮层坐标夹进视口安全区。
 *
 * 单独导出是因为**运行期几何断言脚本**要能用同一份公式复核：脚本量到的
 * `getBoundingClientRect()` 若越界，就能指出是「定位没夹紧」还是「祖先裁切」。
 */
export function clampToViewport(
  pos: { left: number; top: number },
  floating: SizeBox,
  viewport: SizeBox,
  margin: number = POPOVER_MARGIN,
): { left: number; top: number } {
  const maxLeft = Math.max(margin, viewport.width - floating.width - margin);
  const maxTop = Math.max(margin, viewport.height - floating.height - margin);
  return {
    left: Math.round(clamp(pos.left, margin, maxLeft)),
    top: Math.round(clamp(pos.top, margin, maxTop)),
  };
}

/**
 * 计算 Tooltip 相对于触发器与视口的 `fixed` 坐标。
 *
 * 1. 先检查首选方向是否有足够空间；若溢出视口且对侧空间更宽裕，则自动翻转。
 * 2. 无论最终落在哪个方向，水平与垂直坐标都会被夹紧在 `[margin, viewport - size - margin]` 内，
 *    确保窄侧栏或右侧检查器边缘绝不截断文字。
 */
export function computeTooltipPosition(
  anchor: RectBox,
  floating: SizeBox,
  viewport: SizeBox,
  preferred: TooltipPlacement = 'top',
  opts: { gap?: number; margin?: number } = {},
): PositionResult {
  const gap = opts.gap ?? 8;
  const margin = opts.margin ?? 10;

  const anchorRight = anchor.left + anchor.width;
  const anchorBottom = anchor.top + anchor.height;
  const anchorCx = anchor.left + anchor.width / 2;
  const anchorCy = anchor.top + anchor.height / 2;

  const spaceTop = anchor.top - margin;
  const spaceBottom = viewport.height - anchorBottom - margin;
  const spaceLeft = anchor.left - margin;
  const spaceRight = viewport.width - anchorRight - margin;

  let placement: TooltipPlacement = preferred;
  if (preferred === 'top' && spaceTop < floating.height + gap && spaceBottom > spaceTop) {
    placement = 'bottom';
  } else if (preferred === 'bottom' && spaceBottom < floating.height + gap && spaceTop > spaceBottom) {
    placement = 'top';
  } else if (preferred === 'left' && spaceLeft < floating.width + gap && spaceRight > spaceLeft) {
    placement = 'right';
  } else if (preferred === 'right' && spaceRight < floating.width + gap && spaceLeft > spaceRight) {
    placement = 'left';
  }

  let rawLeft = anchorCx - floating.width / 2;
  let rawTop = anchor.top - floating.height - gap;

  if (placement === 'bottom') {
    rawTop = anchorBottom + gap;
  } else if (placement === 'left') {
    rawLeft = anchor.left - floating.width - gap;
    rawTop = anchorCy - floating.height / 2;
  } else if (placement === 'right') {
    rawLeft = anchorRight + gap;
    rawTop = anchorCy - floating.height / 2;
  }

  const maxLeft = Math.max(margin, viewport.width - floating.width - margin);
  const maxTop = Math.max(margin, viewport.height - floating.height - margin);

  return {
    left: Math.round(clamp(rawLeft, margin, maxLeft)),
    top: Math.round(clamp(rawTop, margin, maxTop)),
    placement,
  };
}

/**
 * 计算 Popover 相对于触发器与视口的 `fixed` 坐标。
 *
 * 默认向下展开；当下方空间不足且上方空间更充足时自动翻到上方，
 * 水平方向按 `left` / `right` / `center` 对齐并夹紧在视口安全区内。
 *
 * **垂直方向也夹紧**：触发器贴着窗口底边时，向上翻转后若仍溢出（浮层比
 * 上下两侧都高），`top` 会被压回 `margin`，多出来的高度由 `.ui-pop` 的
 * `max-height + overflow-y` 吃掉——不会出现「弹层一半在窗口外」。
 */
export function computePopoverPosition(
  anchor: RectBox,
  floating: SizeBox,
  viewport: SizeBox,
  align: PopoverAlign = 'right',
  opts: { gap?: number; margin?: number } = {},
): PositionResult {
  const gap = opts.gap ?? 6;
  const margin = opts.margin ?? POPOVER_MARGIN;

  const anchorRight = anchor.left + anchor.width;
  const anchorBottom = anchor.top + anchor.height;

  const spaceBelow = viewport.height - anchorBottom - margin;
  const spaceAbove = anchor.top - margin;

  const placement: 'top' | 'bottom' =
    spaceBelow < floating.height + gap && spaceAbove > spaceBelow ? 'top' : 'bottom';

  let rawLeft = anchor.left;
  if (align === 'right') {
    rawLeft = anchorRight - floating.width;
  } else if (align === 'center') {
    rawLeft = anchor.left + anchor.width / 2 - floating.width / 2;
  }

  const rawTop =
    placement === 'bottom' ? anchorBottom + gap : anchor.top - floating.height - gap;

  const clamped = clampToViewport({ left: rawLeft, top: rawTop }, floating, viewport, margin);

  return { left: clamped.left, top: clamped.top, placement };
}
