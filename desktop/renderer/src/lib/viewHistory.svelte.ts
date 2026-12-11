/**
 * 视图 MRU 的**状态层**与切页副作用（2026-12-11 · Wave 3）。
 *
 * 纯判定在 `viewHistory.ts`（可被 `node --test` 直接加载）；这里只做三件
 * 必须有副作用的事：
 *
 * 1. 持有 `$state` 的栈，并在 `store.setView()` 里被调用来记录切换；
 * 2. **离开某一页时提交草稿**：核对台检查器的 textarea 里可能还有没失焦的
 *    改动，切页前不落盘就等于丢字（`flushCueDraft()` 是既有入口）；
 * 3. **把焦点从即将被隐藏的输入框里交还**：`App.svelte` 用 `.view-hidden`
 *    （`display:none`）隐藏旧视图而不是销毁 DOM，焦点会滞留在隐藏的
 *    `<input>` 上——回到核对台后 `Space / Q / E / W / ↑↓` 全部失灵，
 *    表现就是「快捷键突然坏了」。这是 `⌥Q` 最容易踩的坑（坑 2）。
 *
 * 为什么不把 `setView()` 整个搬进来：它还要写 `app.inspectorOpen` 与质检面板，
 * 那些是 store 自己的状态；反过来这里 import store 会与 store → 本模块成环
 * （`layering.test.mjs` 的 T4）。所以本模块只暴露「记录 / 往返 / 离开」三件事，
 * 由 store 用 4 行接线。
 */

import { flushCueDraft } from './cueDraftCommit';
import {
  canToggleLast,
  previousViewOf,
  recordVisit,
  resetHistory,
  toggleLastView as swapLastView,
} from './viewHistory';

type View = import('./store.svelte').View;

export const viewHistory = $state<{ stack: View[] }>({ stack: [] });

/** 记一次切换（由 `setView()` 调用）。`recordHistory: false` 见 `RecordOptions`。 */
export function recordViewVisit(next: View, opts: { recordHistory?: boolean } = {}): void {
  viewHistory.stack = recordVisit(viewHistory.stack, next, opts) as View[];
}

/** 冷启动 / 换片重置：把栈重置成只有当前页。 */
export function resetViewHistory(initial: View): void {
  viewHistory.stack = resetHistory(initial) as View[];
}

/** 上一页（`⌥Q` 的目标）；没有时返回 `null`。 */
export function lastView(): View | null {
  const prev = previousViewOf(viewHistory.stack);
  return (prev || null) as View | null;
}

export function canGoBack(): boolean {
  return canToggleLast(viewHistory.stack);
}

/**
 * 互换当前页与上一页，返回**新的当前页**；没有上一页时返回 `null`。
 *
 * 只交换栈顶两位（见 `viewHistory.ts` 的 `toggleLastView`），所以连续按
 * `⌥Q` 稳定在两页之间往返，不会像「历史后退」那样一路退到很早以前的页面。
 */
export function toggleLastView(): View | null {
  const next = swapLastView(viewHistory.stack);
  if (!next) return null;
  viewHistory.stack = next as View[];
  return (next[0] ?? null) as View | null;
}

/** 页面主容器（`App.svelte` 的 `<section class="content">`）里正在聚焦的输入控件。 */
function focusedPageControl(): HTMLElement | null {
  if (typeof document === 'undefined') return null;
  const el = document.activeElement as HTMLElement | null;
  if (!el || el === document.body || !el.closest) return null;
  // 只处理页面内容区：设置浮窗、浮层弹窗里的焦点归它们自己管，切页不该去动。
  if (!el.closest('.content')) return null;
  const tag = el.tagName;
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || el.isContentEditable) {
    return el;
  }
  return null;
}

/**
 * 离开某一页之前：先把草稿落盘，再把焦点交还。
 *
 * 顺序是**先提交、后失焦**：`blur()` 会同步触发 textarea 自己的 `onblur={commit}`，
 * 反过来的话会多跑一次绑定在当前句上的提交（`commit()` 内部按文本是否变化短路，
 * 所以不会发两次 PATCH，但没必要制造这一次）。
 *
 * `flushCueDraft()` 不 await：它内部已有 toast 与失败回滚，切页不该等网络；
 * 等待期间用户已经在新页面上了，卡住反而像「⌥Q 没反应」。
 */
export function leaveView(leaving: View): void {
  if (leaving === 'review') void flushCueDraft();
  focusedPageControl()?.blur();
}
