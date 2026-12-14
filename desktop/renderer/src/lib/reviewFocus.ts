/**
 * 核对台**指针焦点让位**（2026-12-08）。
 *
 * 用户报障：在右侧「当前条目」里改完一句原文，直接用鼠标点波形想接着用空格
 * 播放（暂停）——结果空格又把字打进字幕框里。原因不是空格动作失效：
 * `review.togglePlay` 是**没有** `allowInTyping` 的（见 `lib/shortcutKeys.ts`），
 * 快捷键解析会按设计让位给文本输入；而鼠标点在 `<canvas>` 上并不会让
 * `<textarea>` 失焦，浏览器仍认为用户在打字。
 *
 * 所以正确的修法不是「让空格无视文本框」（那会让打字时误触播放），而是：
 * **指针按在非文本编辑的核对台画布上时，先把未失焦的草稿提交掉、再主动 blur**，
 * 之后原有的 seek / 选句 / 拖动逻辑照常跑。
 *
 * 这里只做两个**纯判定**，动作在 `lib/cueDraftCommit.ts` 的 `flushCueDraft()`
 * 与 `ReviewView.svelte` 的三行接线里：
 *
 * 1. `isTextEntryElement(el)`：元素是不是会吞字符的文本框（textarea、
 *    可编辑区、text/number 之类的 input）。range / checkbox / 按钮不算——
 *    用户刚拖完音量滑杆再点波形，不该被当成「还在打字」。
 * 2. `shouldFlushOnCanvasPointer(el)`：这次指针交互要不要触发「提交 + blur」。
 *    焦点本来就不在文本框上时**什么都不做**，避免无谓的 PATCH 与历史步骤。
 *
 * 为什么不是全局 `window.blur()` 或监听全站 pointerdown：检查器内部的
 * 「换到另一个输入框」必须保留原生 blur 提交语义（一次提交），点按钮也不能
 * 被抢焦点。只有核对台画布（波形 / 刻度 / 字幕轨道）这一处需要这套动作。
 *
 * 零运行时相对导入：`node --test` 直接加载 `.ts` 时 ESM 不给无扩展名路径补
 * `.ts`（见 `lib/reviewBookmark.ts` 顶部的同一约定）。
 */

/** 会吞掉空格的 `<input>` 类型。与 `lib/typing.ts` 的口径相反：那里是「不算输入」的白名单。 */
const TEXT_INPUT_TYPES = new Set([
  'text',
  'search',
  'url',
  'tel',
  'email',
  'password',
  'number',
  'date',
  'datetime-local',
  'month',
  'time',
  'week',
]);

interface EditableLike {
  tagName?: string;
  isContentEditable?: boolean;
  type?: string;
}

/** 这个元素会不会把空格吃进文本里（textarea / 内容可编辑 / 文本类 input）。 */
export function isTextEntryElement(el: EditableLike | null | undefined): boolean {
  if (!el) return false;
  if (el.isContentEditable) return true;
  const tag = String(el.tagName || '').toUpperCase();
  if (tag === 'TEXTAREA') return true;
  if (tag === 'INPUT') {
    // 没写 type 的 input 默认就是 text。
    const type = String(el.type || 'text').toLowerCase();
    return TEXT_INPUT_TYPES.has(type);
  }
  return false;
}

/**
 * 焦点元素是否在右侧检查器里（`.inspector` / `[data-inspector]`）。
 *
 * 检查器里的按钮、滑杆、空白卡片都能接焦点；物理 Backspace / Delete 与
 * `review.deleteCue` 默认 Enter 如果在检查器里触发，用户改完一句顺手按一下就
 * 把当前句删了。左侧波形 / 字幕表的键位不受影响。
 */
export function isInsideInspector(target: EventTarget | null): boolean {
  const el = target as Element | null;
  if (!el || typeof (el as Element).closest !== 'function') return false;
  if (typeof Element !== 'undefined' && !(el instanceof Element)) return false;
  return Boolean((el as Element).closest('.inspector, [data-inspector]'));
}

/**
 * 指针按在核对台画布上时，要不要「先 flush 草稿 + blur」。
 *
 * 只回答「焦点是否还在某个文本框里」；具体提交哪一个草稿由调用方
 * （`flushCueDraft()`）决定。焦点在按钮 / 滑杆 / 空白页面上时返回 false，
 * 让这次交互保持零副作用。
 */
export function shouldFlushOnCanvasPointer(
  active: EditableLike | null | undefined,
): boolean {
  return isTextEntryElement(active);
}

/**
 * 指针按在核对台画布上时的「先提交草稿、再移走焦点」（动作入口，带 DOM 判定）。
 *
 * 抽在这里而不是写在 `ReviewView.svelte`：那个文件有行数预算（红线 11），
 * 而这段判定与视图状态无关。`flush` 是 `flushCueDraftForCanvas` 一类的一次性
 * 动作，由调用方注入，方便单测里换成探针。
 *
 * 点在浮层里的输入框（选区悬浮条、查找框）上时**不抢焦点**：那属于编辑动作本身，
 * 抢走焦点会让用户刚点的输入框立刻失焦。
 */
export function takeCanvasFocus(
  event: { target: EventTarget | null },
  active: (HTMLElement & { blur?: () => void }) | null,
  flush: (el: { blur?: () => void } | null | undefined) => void,
): boolean {
  const target = event.target as { closest?: (sel: string) => Element | null } | null;
  if (target?.closest?.('input, textarea, [contenteditable="true"]')) return false;
  if (!shouldFlushOnCanvasPointer(active as EditableLike | null)) return false;
  flush(active);
  return true;
}
