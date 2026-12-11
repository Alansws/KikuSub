/**
 * 核对台交互常量：**唯一来源**。
 *
 * 这些数字全都被用户报障史和契约条文同时引用过（`docs/contracts/review-console.md`）：
 * 改一个数字就等于复活一个旧 bug 或者推翻一次用户决定。以前它们散在
 * `views/ReviewView.svelte` 的 `<script>` 顶部，文档另抄一份——两边各说一套，
 * 而且**没有任何测试读过它们**（2026-12-11 阶段 e 审计的 G1）。
 *
 * 现在：源码在这里定义一次，组件从这里 import，`desktop/test/reviewConstants.test.mjs`
 * 断言契约里写的那几条语义（单击容差、轨道高度、聚焦倍率、历史步数）与这里一致；
 * 文档只描述「为什么」，不再抄数值。
 *
 * 改这些值之前先读契约里对应的「为什么」——改了要同步改测试，那一步本身就是提醒。
 */

/**
 * 单击 vs 框选的容差（CSS px）。`pointerdown` 后移动超过它才升级为框选。
 *
 * **禁止调小到 0 / 1**：全局视图下 1px 就是好几秒，用户报障过「单击跳转被识别成框选」。
 */
export const CLICK_SLOP = 4;

/** 顶部刻度条高度（px）：按住拖动 = 擦洗播放头。 */
export const RULER_H = 17;

/**
 * 底部字幕轨道高度（px）。块高 = `LANE_H - 6`。
 *
 * 2026-11-21 曾调到 24 想放大抓取热区，用户当天报「太高、上下太宽」后回到 17；
 * 抓取不靠块高——命中判定用的是整条轨道（`h - RESIZE_H - LANE_H` 往上）。
 */
export const LANE_H = 17;

/** 最底部的波形高度把手（px）。 */
export const RESIZE_H = 6;

/** 播放头两侧的抓取宽度（px）。 */
export const PLAYHEAD_GRAB = 8;

/** 字幕块左右端的抓取宽度（px）。 */
export const CUE_EDGE = 6;

/** 视窗允许的最小跨度（秒）：比这更窄就没有意义了。 */
export const MIN_SPAN = 0.5;

/**
 * 所有「聚焦」按钮的统一倍率：相对全片时长固定 `duration / 69`。
 *
 * **禁止**换成「当前 viewSpan / 6」这类会随已有缩放叠加的公式——用户报过
 * 145× 再点一次变 415×，「聚焦定死 69 倍」是明确要求。
 */
export const FOCUS_ZOOM = 69;

/** 波形画布纵向命中分区，由上面几个高度拼出来（绘制与命中判定共用）。 */
export const HIT_ZONES = {
  rulerH: RULER_H,
  laneH: LANE_H,
  resizeH: RESIZE_H,
  playheadGrab: PLAYHEAD_GRAB,
} as const;
