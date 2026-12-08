/**
 * 校对断点**按钮动作**的纯计算（2026-12-08 拆分）。
 *
 * 背景：徽章以前只有一枚铅笔，点它就是 `markBookmark()`。断点已经存在时，
 * `markBookmark()` 的语义是「如果已经在当前句 → 推进到下一句，否则改标到当前句」，
 * 于是用户想跳回断点时点铅笔，却被改标到了别处（或原地推进一句），看起来像
 * 「怎么点都回旧点 / 越点越乱」。
 *
 * 现在分工固定为三个可单独点击的动作：
 *
 * - **徽章本体** = 跳回（`goto`）；
 * - **铅笔按钮** = 设置 / 更新 / 推进（`mark`）；
 * - **×** = 清除（`clear`）。
 *
 * 这里只判断「铅笔当前该写什么文案」，动作本身仍在 `lib/reviewBookmark.svelte.ts`
 * （复用 `markBookmark()`，行为不变）。零运行时相对导入，`node --test` 可直接加载。
 */

/** 铅笔将要执行的动作。 */
export type MarkAction = 'set' | 'update' | 'advance';

export interface MarkHint {
  action: MarkAction;
  /** 按钮的无障碍名 / 悬停提示（说清「这一次按下去会发生什么」）。 */
  title: string;
  ariaLabel: string;
}

/**
 * 铅笔按钮的动作与文案。
 *
 * @param hasBookmark 当前有没有断点
 * @param onCurrent   断点是不是就落在当前这一句上（`resolveBookmarkIndex(...) === selected`）
 * @param index       当前句下标（`-1` = 没有字幕，只能标播放头）
 */
export function markActionFor(
  hasBookmark: boolean,
  onCurrent: boolean,
  index: number,
): MarkAction {
  if (!hasBookmark) return 'set';
  if (onCurrent) return 'advance';
  return 'update';
}

export function markHintFor(
  hasBookmark: boolean,
  onCurrent: boolean,
  index: number,
): MarkHint {
  const action = markActionFor(hasBookmark, onCurrent, index);
  if (action === 'advance') {
    return {
      action,
      title: '校对断点就在这一句：再按一次推进到下一句（⌘B，⌘Z 可撤回）',
      ariaLabel: '推进校对断点到下一句',
    };
  }
  if (action === 'update') {
    return {
      action,
      title: '把校对断点更新到当前句（覆盖旧水位线，⌘B，⌘Z 可撤回）',
      ariaLabel: '更新校对断点到当前句',
    };
  }
  return {
    action,
    title:
      index >= 0
        ? '把当前这一句记成全片的校对进度水位线（⌘B）'
        : '还没有字幕：把播放头位置记成校对进度水位线（⌘B）',
    ariaLabel: '标记校对断点',
  };
}

/**
 * 徽章本体的文案：**只**表示「跳回」，绝不在任何状态下偷偷变成「更新」。
 *
 * 这是这一轮最关键的一条：用户对徽章点击的肌肉记忆是「回到我停笔的地方」，
 * 语义一旦漂移，长片校对会直接跳到不想去的位置。
 */
export function gotoHintFor(label: string): { title: string; ariaLabel: string } {
  return {
    title: `跳回校对断点：${label}（⇧⌘B）。旁边的铅笔才是「更新 / 推进」`,
    ariaLabel: `跳回校对断点：${label}`,
  };
}
