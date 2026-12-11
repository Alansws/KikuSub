/**
 * 视图 MRU（最近使用）栈——**纯状态机**，零 runes、零 store 依赖（2026-12-11 · Wave 3）。
 *
 * 为什么单独一个模块：`⌥Q`（在当前页与上一页之间往返）看起来只有一行，
 * 但它的每个边界都是「静默错乱」型 bug：
 *
 * - 同页自指（已在核对台又按 ⌘3）不能把「上一页」覆盖成核对台，否则 ⌥Q 变成原地不动；
 * - 冷启动自动跳转（导入 → 核对台）不该把用户从没见过的导入页塞进历史，
 *   否则第一次按 ⌥Q 会莫名弹回空导入页；
 * - 浮层 / 弹窗里按 ⌥Q 不能改栈（拦截在 App.svelte 的模态守卫里）。
 *
 * 这些判定放在纯函数里，`desktop/test/viewHistory.test.mjs` 就能无窗口直测；
 * 响应式状态与「切页副作用」（提交草稿 / 交还焦点）在 `viewHistory.svelte.ts`。
 *
 * 栈口径：`stack[0]` = 当前页，`stack[1]` = 最近上一个页；去重、最多保留
 * `MRU_LIMIT` 步。**不存时间戳**——往返只需要最近两个，其余步数只为将来
 * 「历史下拉」留位置，排序天然由移动顺序给出。
 *
 * 视图名用 `string` 而不是 `import('./store.svelte').View`：纯 `.ts` 里出现对
 * `.svelte.ts` 的 import（哪怕是 type-only）会被 `layering.test.mjs` 的 T3 记成
 * 新增违规。类型收窄留给调用方（`viewHistory.svelte.ts` 的签名是 `View`）。
 */

/** 最多记多少步。12 足够覆盖「核对 → 风格 → 翻译 → 导出 → 词库」的来回跳。 */
export const MRU_LIMIT = 12;

export type ViewStack = readonly string[];

export interface RecordOptions {
  /**
   * 是否把这次切换记进 MRU。默认 `true`。
   *
   * `false` 用于**程序自动跳转**（冷启动接上次会话、内核重启回导入页）：
   * 栈顶换成目标页，但不把「用户其实没去过」的上一页推进历史。
   */
  recordHistory?: boolean;
}

/** 空栈 → `[initial]`；`initial` 为空串时给空栈（等价于「还没有当前页」）。 */
export function resetHistory(initial: string): string[] {
  return initial ? [initial] : [];
}

/**
 * 记录一次视图切换。
 *
 * - `next` 为空串：原样返回（调用方没给出目标页时不该污染历史）；
 * - `next === stack[0]`：**原样返回**——同页自指绝不覆写「上一页」；
 * - `recordHistory === false`：只替换栈顶，保留其余步（冷启动不制造假历史）；
 * - 其余：去掉旧的 `next`、插到栈顶、截到 `MRU_LIMIT`。
 */
export function recordVisit(
  stack: ViewStack,
  next: string,
  opts: RecordOptions = {},
): string[] {
  const current = [...stack];
  if (!next) return current;

  if (opts.recordHistory === false) {
    if (!current.length) return [next];
    if (current[0] === next) return current;
    return [next, ...current.slice(1)];
  }

  if (current[0] === next) return current;
  return [next, ...current.filter((view) => view !== next)].slice(0, MRU_LIMIT);
}

/** 上一页；没有时返回空串（`⌥Q` 在空栈上安静无操作）。 */
export function previousViewOf(stack: ViewStack): string {
  return stack[1] ?? '';
}

/** 有没有可返回的上一页。 */
export function canToggleLast(stack: ViewStack): boolean {
  return Boolean(stack[0] && stack[1] && stack[0] !== stack[1]);
}

/**
 * 严格互换 `stack[0]` 与 `stack[1]`，返回新栈；没有上一页时返回 `null`。
 *
 * 只交换前两位、其余不动：这样 `A → B → ⌥Q → A → ⌥Q` 稳定在 A/B 之间往返，
 * 而不会把更早的 C 翻上来（那是「历史后退」，不是用户要的「往返」）。
 */
export function toggleLastView(stack: ViewStack): string[] | null {
  if (!canToggleLast(stack)) return null;
  const next = [...stack];
  [next[0], next[1]] = [next[1], next[0]];
  return next;
}

/** 栈顶；空栈返回空串。 */
export function currentViewOf(stack: ViewStack): string {
  return stack[0] ?? '';
}
