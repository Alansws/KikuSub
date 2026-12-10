/**
 * 检查器草稿提交桥（2026-11-17）。
 *
 * 复制 / 粘贴字幕既可以从检查器按钮触发，也可以从 App.svelte 的快捷键触发。
 * 两条路径都必须先把「右侧文本框里还没失焦的草稿」提交掉，否则会复制到旧文本，
 * 或者在 PATCH 还没返回时插入新句、造成覆盖冲突。
 *
 * 检查器在自己的生命周期里注册 `commit()`；这里只保留一个回调，不碰 store，
 * 因此不会给 `store.svelte.ts` 增加行数（红线 11）。
 */

type CommitFn = () => Promise<void> | void;

let commitFn: CommitFn | null = null;

/** 检查器挂载时注册；返回注销函数，交给 `onMount` 的 cleanup。 */
export function registerCueDraftCommit(fn: CommitFn): () => void {
  commitFn = fn;
  return () => {
    if (commitFn === fn) commitFn = null;
  };
}

/**
 * 等当前草稿提交完成。
 *
 * 没有注册（检查器未挂载）或提交本身出错时都不抛出：`updateCue` 已经会 toast，
 * 复制 / 粘贴继续按当前已落地的状态执行。
 */
export async function flushCueDraft(): Promise<void> {
  if (!commitFn) return;
  try {
    await commitFn();
  } catch {
    /* 检查器的 commit 自己处理错误；这里只保证调用方不会卡住 */
  }
}

/**
 * 指针从文本框移到核对台画布上时的「提交 + 失焦」（2026-12-08）。
 *
 * 顺序是**先提交、后失焦**：`blur()` 会同步触发 textarea 自己的 `onblur={commit}`，
 * 若先 blur 就会有一次绑定在当前句上的提交在跑；等它跑完再走这里，`commit()`
 * 内部按「文本是否变化」短路，所以只会真的发一次 PATCH（防重复提交由 CuePane
 * 的 commit 自身保证）。
 *
 * **不 await**：等待网络回来的这段时间里，原始指针事件已经被浏览器处理完了，
 * 后面的 click / pointerup 会直接丢掉——用户看到的是「点波形没反应」。所以这里
 * 发起提交后立刻返回，让调用方同步执行原来的 seek / 选句；提交的 Promise 自己
 * 在后台完成（`updateCue` 内部已有 toast 与失败回滚）。
 *
 * 焦点本来就不在文本框里时 `active` 就是 null，调用方不该走到这里；仍然容错。
 */
export function flushCueDraftForCanvas(
  active: { blur?: () => void } | null | undefined,
): void {
  if (!active) return;
  void flushCueDraft();
  try {
    active.blur?.();
  } catch {
    /* 元素已经卸载：失焦动作没有意义，忽略 */
  }
}
