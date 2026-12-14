/**
 * 删除当前句的**唯一**入口（2026-12-14 / T1）。
 *
 * 为什么需要一座桥：删除字幕有两个入口——核对台的删除键 / 工具条，和右侧检查器
 * 「当前条目」操作行里的垃圾桶按钮（`components/inspector/CuePane.svelte`）。
 * 检查器是核对台的兄弟组件（`Inspector` 里渲染），拿不到 `ReviewView` 的局部状态，
 * 于是它自己写了一份「删完把 `play.selected` 往前挪一格」的实现：
 *
 * - 它没有 `await deleteCue()`，删第 0 句时 `Math.max(0, -1)` 仍留在 0；
 * - 更关键的是它不知道「刚删过一句」这个锚点，于是删完按 `↓` 会从「顶上来的
 *   下一句」再往后跳一句，精准跳过刚顶上来的那句（与主路径同一个 bug）。
 *
 * 所以检查器不再自己删，改为回调这里注册的函数，走 `ReviewView.deleteSelectedNow()`
 * 同一条路径（`deleteTargets()` 的判定、锚点记账、toast 全部一致）。
 *
 * 与 `lib/cueDraftCommit.ts` 同一个模式：只留一个回调，不碰 store，不给
 * `store.svelte.ts` 加行数（红线 11）。
 */

let deleteFn: (() => void) | null = null;

/** `ReviewView` 挂载时注册；返回注销函数，交给 `$effect` 的 cleanup。 */
export function registerCueDelete(fn: (() => void) | null): () => void {
  deleteFn = fn;
  return () => {
    if (deleteFn === fn) deleteFn = null;
  };
}

/** 请求删除当前句（没有注册时静默返回：核对台没打开就没有「当前句」）。 */
export function requestCueDelete(): void {
  deleteFn?.();
}

/**
 * 「刚删掉的那一句在哪」——删除后 `↓` / `↑` 的落点锚点。
 *
 * 为什么放在模块里而不是 `ReviewView` 的 `$state`：没有任何界面依赖它（只有
 * `api_step()` 在按键回调里读一次），而放进去要占掉 `ReviewView` 已到顶的行数
 * 预算（红线 11）。`cuesRevision` 一起存：撤销 / 重做 / 转写把整张表换了之后，
 * 「被删句之后」这个位置已经没有意义。
 */
let anchor: { at: number; rev: number } | null = null;

/** 删除成功后记下被删位置与当时的表版本。 */
export function markCueDeleted(at: number, revision: number): void {
  anchor = { at, rev: revision };
}

/**
 * 锚点还「算数」吗？返回 `null` 表示按普通上下句导航走。
 *
 * 两条失效条件：
 *
 * 1. `selected >= 0`：删除后我们把 `play.selected` 设成 -1（不假装顶上来的下一句
 *    是「当前句」），所以它变回真实下标就说明用户已经显式选过某句 / 播放头进了
 *    一句——此时再按 `↓` 应该从那一句往后走，不该跳回被删位置；
 * 2. `revision` 变了：整表被替换过（撤销 / 重做 / 转写 / 切割），锚点作废。
 */
export function takeDeleteAnchor(revision: number, selected: number): number | null {
  if (!anchor || anchor.rev !== revision || selected >= 0) return null;
  return anchor.at;
}
